// std.fs owns its C paths independently of the GC. A Writer keeps both names
// until a successful, same-directory rename or an attempted unlink on failure.
#ifdef _WIN32
#include <bcrypt.h>
#include <share.h>
#include <sys/stat.h>
typedef wchar_t sk_fs_char;
#define sk_fs_unlink _wunlink
#else
#include <fcntl.h>
#include <unistd.h>
#include <sys/stat.h>
#ifdef __wasi__
#include <wasi/api.h>
#endif
typedef char sk_fs_char;
#define sk_fs_unlink unlink
#endif

#ifndef SK_FS_WRITE_BYTES
#define SK_FS_WRITE_BYTES 65536
#endif

#ifdef SK_JSON_STREAM
// Private to one open file and one worker. A page can enter these slots
// only after the collector has unlinked it and found no surviving views.
#define SK_JSON_PREFIX_RESERVE ((size_t)1024)
#define SK_JSON_PREFIX_MAX ((size_t)16384)
#if !defined(SK_JSON_STREAM_NO_CACHE) && !defined(SK_JSON_RECORD_NO_PAGES)
#define SK_JSON_PAGE_CACHE 1
#define SK_JSON_SPARES 6
#endif
typedef struct {
#ifdef SK_JSON_PAGE_CACHE
    sk_header *pages[SK_JSON_SPARES];
    size_t count;
#endif
    size_t capacity;
    char prefix[];
} sk_json_scratch;
#endif

typedef struct sk_fs_entry {
    int64_t id;
    sk_stream stream;
#ifdef SK_JSON_STREAM
    sk_json_scratch *json;
#endif
    bool failed, started;
    char *write_buffer;
    sk_fs_char *target, *scratch;
    struct sk_fs_entry *next;
} sk_fs_entry;

// Readers never cross threads. The owning task closes any remaining files
// before publishing its result. Only the main thread registers an exit hook.
static SK_LOCAL sk_fs_entry *sk_fs_all;
static SK_LOCAL int64_t sk_fs_serial;

static sk_fs_Status sk_fs_status(sk_string error) {
    sk_fs_Status result = {error.length == 0, error};
    return result;
}

static sk_fs_entry **sk_fs_find(int64_t id, bool writer) {
    sk_fs_entry **p = &sk_fs_all;
    while (*p && ((*p)->id != id || ((*p)->target != NULL) != writer)) p = &(*p)->next;
    return p;
}

SK_INLINE sk_fs_entry *sk_fs_reader(sk_fs_Reader reader) {
    int64_t id = reader.sk_f_token.sk_f_id;
    sk_fs_entry *e = sk_fs_all;
    if (e && e->id == id && !e->target) return e;
    // The most recently used reader gets first choice of released blocks.
    // Promotion reuses its own scratch space even with another file open.
    sk_fs_entry **slot = sk_fs_find(id, false);
    e = *slot;
    if (e) {
        *slot = e->next;
        e->next = sk_fs_all;
        sk_fs_all = e;
    }
    return e;
}

static void sk_fs_free(sk_fs_entry *e) {
#ifdef SK_JSON_STREAM
    if (e->json) {
#ifdef SK_JSON_PAGE_CACHE
        while (e->json->count) free(e->json->pages[--e->json->count]);
#endif
        free(e->json);
    }
#endif
    free(e->stream.spare);
    free(e->write_buffer);
    free(e->target);
    free(e->scratch);
    free(e);
}

// Neither retrying a failed commit nor using a stale copy can publish data.
typedef enum { SK_FS_DISCARD, SK_FS_REPLACE, SK_FS_CREATE } sk_fs_action;
static sk_fs_Status sk_fs_finish(sk_fs_entry **slot, sk_fs_action action) {
    sk_fs_entry *e = *slot;
    if (!e) return sk_fs_status(SK_LITERAL("closed file handle"));
    *slot = e->next;
    sk_string error = SK_LITERAL("");
    if (e->target && (e->failed || fflush(e->stream.file) || ferror(e->stream.file)))
        error = SK_LITERAL("could not write temporary file");
    if (fclose(e->stream.file) && !error.length) error = SK_LITERAL("could not close file");
    if (e->target) {
        bool remove_scratch = true;
        if (action == SK_FS_CREATE && !error.length) {
            // No check-then-rename race: a concurrent creator wins or loses
            // at this single filesystem operation. Hard links require support
            // from the destination filesystem and the host's WASI rights.
#ifdef _WIN32
            if (MoveFileExW(e->scratch, e->target, 0)) remove_scratch = false;
            else error = SK_LITERAL("could not create new destination file");
#else
            if (link(e->scratch, e->target)) error = SK_LITERAL("could not create new destination file");
#endif
        } else if (action == SK_FS_REPLACE && !error.length) {
#ifdef _WIN32
            if (!MoveFileExW(e->scratch, e->target, MOVEFILE_REPLACE_EXISTING))
#else
            if (rename(e->scratch, e->target))
#endif
                error = SK_LITERAL("could not replace destination file");
            else remove_scratch = false;
        }
        if (remove_scratch && sk_fs_unlink(e->scratch))
            error = action == SK_FS_CREATE && !error.length
                ? SK_LITERAL("destination published but temporary link remains")
                : SK_LITERAL("could not remove temporary file");
    }
    sk_fs_free(e);
    return sk_fs_status(error);
}

static void sk_fs_shutdown(void) {
    while (sk_fs_all) sk_fs_finish(&sk_fs_all, SK_FS_DISCARD);
}

static sk_fs_entry *sk_fs_new(void) {
    bool register_shutdown = !sk_fs_serial;
#ifdef SK_LIBRARY
    // A library call owns its handles and closes them before returning.
    register_shutdown = false;
#endif
#ifdef SK_PARALLEL
    if (sk_in_worker) register_shutdown = false;
#endif
    if (sk_fs_serial == INT64_MAX || (register_shutdown && atexit(sk_fs_shutdown))) return NULL;
    ++sk_fs_serial;
    sk_fs_entry *e = calloc(1, sizeof(*e));
    if (e) e->id = sk_fs_serial;
    return e;
}

static int64_t sk_fs_register(sk_fs_entry *e) {
    e->next = sk_fs_all;
    sk_fs_all = e;
    return e->id;
}

#ifdef SK_JSON_PAGE_CACHE
static sk_header *sk_fs_json_page(size_t bytes) {
    sk_json_scratch *cache = sk_fs_all ? sk_fs_all->json : NULL;
    // The most recent page may be too small for a longer string. Keep
    // smaller pages for subsequent records and take any page that fits.
    if (cache) for (size_t i = cache->count; i; --i) {
        sk_header *page = cache->pages[i - 1];
        if (page->bytes >= bytes) {
            cache->pages[i - 1] = cache->pages[--cache->count];
            return page;
        }
    }
    return NULL;
}
#endif

// Keep at most one previously collected allocation on the active reader.
// It is private until sk_publish registers the next immutable view. A close
// or worker shutdown frees the spare along with the reader, even on errors.
static bool sk_fs_recycle(sk_header *h) {
    sk_fs_entry *e = sk_fs_all;
#ifdef SK_JSON_PAGE_CACHE
    if (h->kind == SK_STRING_PAGE) {
        sk_json_scratch *cache = e ? e->json : NULL;
        if (!cache || cache->count >= SK_JSON_SPARES ||
                h->bytes < sizeof(sk_record_page) + 1024 ||
                h->bytes > sizeof(sk_record_page) + SK_RECORD_PAGE_MAX) return false;
        cache->pages[cache->count++] = h;
        return true;
    }
#endif
    if (!e || !e->stream.regular || e->stream.spare || !e->stream.preferred ||
            h->bytes != sizeof(sk_buffer) + e->stream.preferred + 1) return false;
    e->stream.spare = (sk_buffer *)h;
    return true;
}

// Only the unread tail is an additional root. Once a block is exhausted or
// closed, ordinary String/Bytes roots keep any escaped views alive. The reader
// never mutates a published block, even when called from a background task.
static void sk_fs_mark_windows(const void *unused) {
    (void)unused;
    for (sk_fs_entry *e = sk_fs_all; e; e = e->next)
        if (e->stream.window.length) sk_mark(e->stream.window.owner);
}
static const sk_root sk_fs_roots = {NULL, NULL, sk_fs_mark_windows};

static sk_fs_OpenResult sk_fs_open(sk_string path) {
    sk_fs_OpenResult result = {0};
    sk_fs_entry *e = sk_fs_new();
    if (!e || !path.length || !(e->stream.file = sk_open(path, false))) {
        free(e);
        result.sk_f_error = SK_LITERAL("could not open file for reading");
        return result;
    }
    e->stream.regular = sk_fs_regular(e->stream.file);
    result.sk_f_value.sk_f_token.sk_f_id = sk_fs_register(e);
    result.sk_f_ok = true;
    result.sk_f_error = SK_LITERAL("");
    return result;
}

SK_INLINE sk_line_result sk_fs_line(sk_fs_Reader reader, int64_t limit) {
    sk_fs_entry *e = sk_fs_reader(reader);
    if (e && limit <= 16777216) {
        return sk_stream_line(&e->stream, limit);
    }
    sk_line_result result = {false, SK_LITERAL(""), SK_LITERAL("closed file handle"), false};
    if (e) result.sk_f_error = SK_LITERAL("line limit exceeds 16777216 bytes");
    return result;
}

static sk_fs_Chunk sk_fs_read_chunk(sk_fs_Reader reader, int64_t size, bool poll_after) {
    sk_fs_Chunk result = {false, SK_LITERAL(""), SK_LITERAL(""), false};
    sk_fs_entry *entry = sk_fs_reader(reader);
    result.sk_f_error = entry ? sk_stream_read(&entry->stream, size, &result.sk_f_value, poll_after)
                              : SK_LITERAL("closed file handle");
    result.sk_f_ok = result.sk_f_error.length == 0;
    result.sk_f_done = result.sk_f_ok && !result.sk_f_value.length;
    return result;
}

static sk_fs_Chunk sk_fs_read(sk_fs_Reader reader, int64_t size) {
    return sk_fs_read_chunk(reader, size, true);
}

// No managed allocation or safe point while borrowing the array. Validate
// the entire request before changing the destination or the shared cursor.
static sk_fs_ReadResult sk_fs_read_into(sk_fs_Reader reader, sk_array *dest, int64_t offset, int64_t limit) {
    sk_fs_ReadResult result = {false, 0, false, SK_LITERAL("closed file handle")};
    sk_fs_entry *entry = sk_fs_reader(reader);
    if (!entry) return result;
    if (limit < 1 || limit > 16777216) {
        result.sk_f_error = SK_LITERAL("expected 1..16777216 bytes");
        return result;
    }
    if (!sk_array_range(dest, offset, limit)) {
        result.sk_f_error = SK_LITERAL("read range outside array");
        return result;
    }
    sk_stream *input = &entry->stream;
    sk_fs_finish_cr(input);
    input->checked_lines = false;
    result.sk_f_count = (int64_t)sk_stream_copy(input, (char *)dest->data + (size_t)offset, (size_t)limit);
    result.sk_f_ok = !ferror(input->file);
    result.sk_f_done = result.sk_f_ok && !result.sk_f_count;
    result.sk_f_error = result.sk_f_ok ? SK_LITERAL("") : SK_LITERAL("could not read file");
    return result;
}

// The logical offset excludes read-ahead. Resolve a deferred LF after a CR
// only on regular files. A pipe must not block on a position query.
static sk_fs_OffsetResult sk_fs_tell(sk_fs_Reader reader) {
    sk_fs_OffsetResult result = {false, 0, SK_LITERAL("closed file handle")};
    sk_fs_entry *entry = sk_fs_reader(reader);
    if (!entry) return result;
    sk_stream *input = &entry->stream;
    result.sk_f_error = SK_LITERAL("file is not seekable");
    if (!input->regular) return result;
    sk_fs_finish_cr(input);
    result.sk_f_error = SK_LITERAL("could not get file position");
    if (ferror(input->file)) return result;
#ifdef _WIN32
    int64_t pos = _ftelli64(input->file);
#elif defined(SK_POSIX_FILE_HINT) || defined(__wasi__)
    int64_t pos = ftello(input->file);
#else
    int64_t pos = ftell(input->file);
#endif
    if (pos < 0 || (uint64_t)pos < input->window.length) return result;
    result.sk_f_ok = true;
    result.sk_f_value = pos - (int64_t)input->window.length;
    result.sk_f_error = SK_LITERAL("");
    return result;
}

// Seeking discards the reader's view, never the underlying immutable bytes.
// Previously returned Strings and Bytes keep their ordinary managed owners.
static sk_fs_Status sk_fs_seek(sk_fs_Reader reader, int64_t offset) {
    sk_fs_entry *entry = sk_fs_reader(reader);
    if (!entry) return sk_fs_status(SK_LITERAL("closed file handle"));
    if (offset < 0) return sk_fs_status(SK_LITERAL("negative file offset"));
    sk_stream *input = &entry->stream;
    if (!input->regular) return sk_fs_status(SK_LITERAL("file is not seekable"));
#ifdef _WIN32
    int failed = _fseeki64(input->file, offset, SEEK_SET);
#elif defined(SK_POSIX_FILE_HINT) || defined(__wasi__)
    int failed = (int64_t)(off_t)offset != offset || fseeko(input->file, (off_t)offset, SEEK_SET);
#else
    int failed = offset > LONG_MAX || fseek(input->file, (long)offset, SEEK_SET);
#endif
    if (failed) return sk_fs_status(SK_LITERAL("could not seek file"));
    clearerr(input->file);
    input->window = SK_LITERAL("");
    input->checked_lines = false;
    input->after_cr = false;
    return sk_fs_status(SK_LITERAL(""));
}

static sk_fs_Status sk_fs_close(sk_fs_Reader reader) {
    return sk_fs_finish(sk_fs_find(reader.sk_f_token.sk_f_id, false), SK_FS_DISCARD);
}

// Appending a suffix makes the staging name different even for an absent
// target. Exclusive creation, not the random suffix, prevents truncation.
static FILE *sk_fs_create(sk_fs_entry *e, sk_string path) {
    if (!path.length || path.length > SIZE_MAX / sizeof(sk_fs_char) - 32) return NULL;
#ifdef _WIN32
    e->target = sk_wide_from_utf8(path);
    if (!e->target) return NULL;
    size_t n = wcslen(e->target);
    // Named streams are not separate directory entries.
    for (size_t i = 0; i < n; ++i)
        if (e->target[i] == L':' && i != 1) return NULL;
#else
    size_t n = path.length;
    e->target = malloc(n + 1);
    if (!e->target) return NULL;
    memcpy(e->target, path.data, n);
    e->target[n] = '\0';
#endif
    e->scratch = malloc((n + 32) * sizeof(sk_fs_char));
    if (!e->scratch) return NULL;
    memcpy(e->scratch, e->target, n * sizeof(sk_fs_char));
#if defined(_WIN32) || defined(__wasi__)
    // WASI has no mkstemp. Use the host RNG and create inside the preopen.
    uint8_t random[12];
#ifdef _WIN32
    if (BCryptGenRandom(NULL, random, sizeof(random), BCRYPT_USE_SYSTEM_PREFERRED_RNG) != 0) return NULL;
#else
    if (__wasi_random_get(random, sizeof(random))) return NULL;
#endif
    const char hex[] = "0123456789abcdef";
    e->scratch[n++] = '.';
    for (size_t i = 0; i < sizeof(random); ++i) {
        e->scratch[n++] = hex[random[i] >> 4];
        e->scratch[n++] = hex[random[i] & 15];
    }
    e->scratch[n] = 0;
#ifdef _WIN32
    int fd;
    if (_wsopen_s(&fd, e->scratch, _O_CREAT | _O_EXCL | _O_WRONLY | _O_BINARY | _O_NOINHERIT,
                  _SH_DENYRW, _S_IREAD | _S_IWRITE)) return NULL;
#else
    int fd = open(e->scratch, O_CREAT | O_EXCL | O_WRONLY, 0600);
#endif
#else
    memcpy(e->scratch + n, ".sakust-XXXXXX", sizeof(".sakust-XXXXXX"));
    int fd = mkstemp(e->scratch);
#endif
    if (fd < 0) return NULL;
#ifdef _WIN32
    FILE *stream = _fdopen(fd, "wb");
    if (!stream) _close(fd);
#else
    FILE *stream = fdopen(fd, "wb");
    if (!stream) close(fd);
#endif
    if (!stream) sk_fs_unlink(e->scratch);
    return stream;
}

static sk_fs_StageResult sk_fs_stage(sk_string path) {
    sk_fs_StageResult result = {0};
    sk_fs_entry *e = sk_fs_new();
    if (!e || !(e->stream.file = sk_fs_create(e, path))) {
        if (e) sk_fs_free(e);
        result.sk_f_error = SK_LITERAL("could not create temporary file beside destination");
        return result;
    }
    result.sk_f_ok = true;
    result.sk_f_error = SK_LITERAL("");
    result.sk_f_value.sk_f_token.sk_f_id = sk_fs_register(e);
    return result;
}

static sk_fs_Status sk_fs_append(sk_fs_entry *e, sk_string data, size_t block_size) {
    if (!e) return sk_fs_status(SK_LITERAL("closed file handle"));
    if (!data.length && !e->failed) return sk_fs_status(SK_LITERAL(""));
#if !defined(__wasi__) && !defined(SK_FS_DEFAULT_WRITER)
    // Choose buffering before the first write. A reusable array can have
    // a tiny final block, even on the very first call. Use the full array
    // length so that short files do not allocate a second large buffer.
    // Keep any selected buffer alive through fclose on all exit paths.
    if (!e->started) {
        e->started = true;
        if (block_size < 4096) {
            e->write_buffer = malloc(SK_FS_WRITE_BYTES);
            if (e->write_buffer && setvbuf(e->stream.file, e->write_buffer, _IOFBF, SK_FS_WRITE_BYTES)) {
                free(e->write_buffer);
                e->write_buffer = NULL;
            }
        }
    }
#else
    (void)block_size;
#endif
    if (e->failed || fwrite(data.data, 1, data.length, e->stream.file) != data.length || ferror(e->stream.file)) {
        e->failed = true;
        return sk_fs_status(SK_LITERAL("could not write temporary file"));
    }
    return sk_fs_status(SK_LITERAL(""));
}

static sk_fs_Status sk_fs_write(sk_fs_Writer writer, sk_string data) {
    return sk_fs_append(*sk_fs_find(writer.sk_f_token.sk_f_id, true), data, data.length);
}

static sk_fs_Status sk_fs_write_from(sk_fs_Writer writer, const sk_array *src, int64_t offset, int64_t count) {
    sk_fs_entry *e = *sk_fs_find(writer.sk_f_token.sk_f_id, true);
    if (!e) return sk_fs_status(SK_LITERAL("closed file handle"));
    if (!sk_array_range(src, offset, count)) {
        e->failed = true;
        return sk_fs_status(SK_LITERAL("write range outside array"));
    }
    sk_string view = count ? sk_view((const char *)src->data + (size_t)offset, (size_t)count) : SK_LITERAL("");
    return sk_fs_append(e, view, src->length);
}

static sk_fs_Status sk_fs_commit(sk_fs_Writer writer) {
    return sk_fs_finish(sk_fs_find(writer.sk_f_token.sk_f_id, true), SK_FS_REPLACE);
}

static sk_fs_Status sk_fs_commit_new(sk_fs_Writer writer) {
    return sk_fs_finish(sk_fs_find(writer.sk_f_token.sk_f_id, true), SK_FS_CREATE);
}

static sk_fs_Status sk_fs_discard(sk_fs_Writer writer) {
    return sk_fs_finish(sk_fs_find(writer.sk_f_token.sk_f_id, true), SK_FS_DISCARD);
}
