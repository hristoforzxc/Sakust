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
#ifdef __wasi__
#include <wasi/api.h>
#endif
typedef char sk_fs_char;
#define sk_fs_unlink unlink
#endif

typedef struct sk_fs_entry {
    int64_t id;
    FILE *file;
    sk_fs_char *target, *scratch;
    bool after_cr, failed;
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

static void sk_fs_free(sk_fs_entry *e) {
    free(e->target);
    free(e->scratch);
    free(e);
}

// Neither retrying a failed commit nor using a stale copy can publish data.
static sk_fs_Status sk_fs_finish(sk_fs_entry **slot, bool publish) {
    sk_fs_entry *e = *slot;
    if (!e) return sk_fs_status(SK_LITERAL("closed file handle"));
    *slot = e->next;
    sk_string error = SK_LITERAL("");
    if (e->target && (e->failed || fflush(e->file) || ferror(e->file)))
        error = SK_LITERAL("could not write temporary file");
    if (fclose(e->file) && !error.length) error = SK_LITERAL("could not close file");
    if (e->target) {
        if (publish && !error.length) {
#ifdef _WIN32
            if (!MoveFileExW(e->scratch, e->target, MOVEFILE_REPLACE_EXISTING))
#else
            if (rename(e->scratch, e->target))
#endif
                error = SK_LITERAL("could not replace destination file");
        }
        if ((!publish || error.length) && sk_fs_unlink(e->scratch))
            error = SK_LITERAL("could not remove temporary file");
    }
    sk_fs_free(e);
    return sk_fs_status(error);
}

static void sk_fs_shutdown(void) {
    while (sk_fs_all) sk_fs_finish(&sk_fs_all, false);
}

static sk_fs_entry *sk_fs_new(void) {
    bool register_shutdown = !sk_fs_serial;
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

static sk_fs_OpenResult sk_fs_open(sk_string path) {
    sk_fs_OpenResult result = {0};
    sk_fs_entry *e = sk_fs_new();
    if (!e || !path.length || !(e->file = sk_open(path, false))) {
        free(e);
        result.sk_f_error = SK_LITERAL("could not open file for reading");
        return result;
    }
    result.sk_f_value.sk_f_token.sk_f_id = sk_fs_register(e);
    result.sk_f_ok = true;
    result.sk_f_error = SK_LITERAL("");
    return result;
}

static sk_line_result sk_fs_line(sk_fs_Reader reader, int64_t limit) {
    sk_fs_entry *e = *sk_fs_find(reader.sk_f_token.sk_f_id, false);
    if (e && limit <= 16777216) return sk_read_line_from(e->file, &e->after_cr, limit);
    sk_line_result result = {false, SK_LITERAL(""), SK_LITERAL("closed file handle"), false};
    if (e) result.sk_f_error = SK_LITERAL("line limit exceeds 16777216 bytes");
    return result;
}

static sk_fs_Chunk sk_fs_read(sk_fs_Reader reader, int64_t size) {
    sk_fs_Chunk result = {false, SK_LITERAL(""), SK_LITERAL(""), false};
    sk_fs_entry *e = *sk_fs_find(reader.sk_f_token.sk_f_id, false);
    if (!e) result.sk_f_error = SK_LITERAL("closed file handle");
    else if (size < 1 || size > 16777216) result.sk_f_error = SK_LITERAL("expected 1..16777216 bytes");
    else {
        sk_buffer *buf = sk_resize_buffer(NULL, (size_t)size);
        if (!buf) {
            result.sk_f_error = SK_LITERAL("out of memory");
            return result;
        }
        sk_finish_cr(e->file, &e->after_cr);
        size_t n = fread(buf->data, 1, (size_t)size, e->file);
        if (ferror(e->file)) result.sk_f_error = SK_LITERAL("could not read file");
        else {
            result.sk_f_ok = true;
            result.sk_f_done = n == 0;
            if (n) {
                result.sk_f_value = sk_publish(buf, n, (size_t)size);
                return result;
            }
        }
        free(buf);
    }
    return result;
}

static sk_fs_Status sk_fs_close(sk_fs_Reader reader) {
    return sk_fs_finish(sk_fs_find(reader.sk_f_token.sk_f_id, false), false);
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
    if (!e || !(e->file = sk_fs_create(e, path))) {
        if (e) sk_fs_free(e);
        result.sk_f_error = SK_LITERAL("could not create temporary file beside destination");
        return result;
    }
    result.sk_f_ok = true;
    result.sk_f_error = SK_LITERAL("");
    result.sk_f_value.sk_f_token.sk_f_id = sk_fs_register(e);
    return result;
}

static sk_fs_Status sk_fs_write(sk_fs_Writer writer, sk_string data) {
    sk_fs_entry *e = *sk_fs_find(writer.sk_f_token.sk_f_id, true);
    if (!e) return sk_fs_status(SK_LITERAL("closed file handle"));
    if (e->failed || fwrite(data.data, 1, data.length, e->file) != data.length || ferror(e->file)) {
        e->failed = true;
        return sk_fs_status(SK_LITERAL("could not write temporary file"));
    }
    return sk_fs_status(SK_LITERAL(""));
}

static sk_fs_Status sk_fs_commit(sk_fs_Writer writer) {
    return sk_fs_finish(sk_fs_find(writer.sk_f_token.sk_f_id, true), true);
}

static sk_fs_Status sk_fs_discard(sk_fs_Writer writer) {
    return sk_fs_finish(sk_fs_find(writer.sk_f_token.sk_f_id, true), false);
}
