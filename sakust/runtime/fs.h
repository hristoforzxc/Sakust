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

typedef struct sk_fs_entry {
    int64_t id;
    FILE *file;
    sk_fs_char *target, *scratch;
    sk_string window;
    sk_buffer *spare;
    size_t preferred;
    bool after_cr, failed, regular;
    // All delimited lines remaining in window are valid, starting at a scalar boundary.
    bool checked_lines;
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
    return *sk_fs_find(id, false);
}

static void sk_fs_free(sk_fs_entry *e) {
    free(e->spare);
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
    if (e->target && (e->failed || fflush(e->file) || ferror(e->file)))
        error = SK_LITERAL("could not write temporary file");
    if (fclose(e->file) && !error.length) error = SK_LITERAL("could not close file");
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

// A regular file can fill a block without waiting for an unrelated writer.
// Pipes, terminals and other streams retain the one-record stdio path.
#ifndef SK_FS_BLOCK
#define SK_FS_BLOCK ((size_t)32768)
#endif
#define SK_FS_PREFIX ((size_t)2048)
// Keep at most one previously collected allocation on the active reader.
// It is private until sk_publish registers the next immutable view. A close
// or worker shutdown frees the spare along with the reader, even on errors.
static bool sk_fs_recycle(sk_header *h) {
    sk_fs_entry *e = sk_fs_all;
    if (!e || !e->regular || e->spare || !e->preferred ||
            h->bytes != sizeof(sk_buffer) + e->preferred + 1) return false;
    e->spare = (sk_buffer *)h;
    return true;
}

static sk_buffer *sk_fs_buffer(sk_fs_entry *e, size_t capacity) {
    // Never use a previous line window for a different-sized raw read, or
    // keep a large one-off request resident for the lifetime of the file.
    e->preferred = capacity >= 16384 && capacity <= 1048576 ? capacity : 0;
    sk_buffer *block = e->spare;
    e->spare = NULL;
    if (block && block->header.bytes == sizeof(*block) + capacity + 1) return block;
    free(block);
    return sk_resize_buffer(NULL, capacity);
}

static sk_buffer *sk_fs_block(sk_fs_entry *e) {
    return sk_fs_buffer(e, SK_FS_BLOCK + SK_FS_PREFIX);
}

// Make an exhausted read buffer available at the next safe point on small
// streaming heaps. Once the program saves several blocks, the collector's
// usual geometric threshold bounds the cost of tracing retained views.
SK_INLINE void sk_fs_stream_budget(size_t capacity) {
    if (capacity >= 16384 && sk_gc.live - sk_gc.untraced < 5 * capacity && sk_gc.limit > capacity)
        sk_gc.limit = capacity;
}

static bool sk_fs_regular(FILE *stream) {
#ifdef _WIN32
    return GetFileType((HANDLE)_get_osfhandle(_fileno(stream))) == FILE_TYPE_DISK;
#else
    struct stat info;
    return !fstat(fileno(stream), &info) && S_ISREG(info.st_mode);
#endif
}

// Only the unread tail is an additional root. Once a block is exhausted or
// closed, ordinary String/Bytes roots keep any escaped views alive. The reader
// never mutates a published block, even when called from a background task.
static void sk_fs_mark_windows(const void *unused) {
    (void)unused;
    for (sk_fs_entry *e = sk_fs_all; e; e = e->next)
        if (e->window.length) sk_mark(e->window.owner);
}
static const sk_root sk_fs_roots = {NULL, NULL, sk_fs_mark_windows};

SK_INLINE void sk_fs_advance(sk_fs_entry *e, size_t n) {
    if (n == e->window.length) e->window = SK_LITERAL("");
    else {
        e->window.data += n;
        e->window.length -= n;
    }
}

SK_INLINE void sk_fs_finish_cr(sk_fs_entry *e) {
    if (!e->after_cr) return;
    if (e->window.length) {
        if (e->window.data[0] == '\n') sk_fs_advance(e, 1);
        e->after_cr = false;
    } else sk_finish_cr(e->file, &e->after_cr);
}

// Locate a line ending within a single immutable block.
#if (defined(__SSE2__) || defined(_M_X64)) && !defined(SK_FS_SCALAR)
#include <emmintrin.h>
#define SK_FS_VECTOR 1
SK_INLINE unsigned sk_fs_first_bit(unsigned mask) {
#ifdef _MSC_VER
    unsigned long bit;
    _BitScanForward(&bit, mask);
    return (unsigned)bit;
#else
    return (unsigned)__builtin_ctz(mask);
#endif
}
#endif
SK_INLINE size_t sk_fs_eol(const char *s, size_t n) {
    size_t i = 0;
#ifdef SK_FS_VECTOR
    const __m128i lf = _mm_set1_epi8('\n'), cr = _mm_set1_epi8('\r');
    // Check both halves together on short lines. Keep the wide skip loop
    // for long runs where computing an exact mask every time costs more.
    for (; i < 64 && n - i >= 32; i += 32) {
        __m128i a = _mm_loadu_si128((const __m128i *)(s + i));
        __m128i b = _mm_loadu_si128((const __m128i *)(s + i + 16));
        unsigned x = (unsigned)_mm_movemask_epi8(_mm_or_si128(_mm_cmpeq_epi8(a, lf), _mm_cmpeq_epi8(a, cr)));
        unsigned y = (unsigned)_mm_movemask_epi8(_mm_or_si128(_mm_cmpeq_epi8(b, lf), _mm_cmpeq_epi8(b, cr)));
        if (x | y) return i + sk_fs_first_bit(x | (y << 16));
    }
    // A minimum above CR also excludes LF. Other control bytes only
    // cause an early transition to the exact delimiter test below.
    for (; n - i >= 64; i += 64) {
        __m128i a = _mm_loadu_si128((const __m128i *)(s + i));
        __m128i b = _mm_loadu_si128((const __m128i *)(s + i + 16));
        __m128i c = _mm_loadu_si128((const __m128i *)(s + i + 32));
        __m128i d = _mm_loadu_si128((const __m128i *)(s + i + 48));
        __m128i lo = _mm_min_epu8(_mm_min_epu8(a, b), _mm_min_epu8(c, d));
        if (_mm_movemask_epi8(_mm_cmpeq_epi8(lo, _mm_min_epu8(lo, cr)))) break;
    }
    for (; n - i >= 16; i += 16) {
        __m128i v = _mm_loadu_si128((const __m128i *)(s + i));
        unsigned mask = (unsigned)_mm_movemask_epi8(_mm_or_si128(
            _mm_cmpeq_epi8(v, lf), _mm_cmpeq_epi8(v, cr)));
        if (mask) return i + sk_fs_first_bit(mask);
    }
#endif
    while (i < n && s[i] != '\n' && s[i] != '\r') ++i;
    return i;
}

// A block may end in the middle of a scalar. Only certify complete records,
// never the trailing fragment. Invalid blocks fall back to exact diagnostics
// on the offending line, so a later bad line cannot poison an earlier one.
static bool sk_fs_check_lines(sk_string window) {
    const char *s = window.data;
    size_t n = window.length;
#ifdef SK_FS_VECTOR
    while (n >= 16) {
        __m128i v = _mm_loadu_si128((const __m128i *)(s + (n - 16)));
        if (_mm_movemask_epi8(_mm_or_si128(_mm_cmpeq_epi8(v, _mm_set1_epi8('\r')),
                                           _mm_cmpeq_epi8(v, _mm_set1_epi8('\n'))))) break;
        n -= 16;
    }
#endif
    while (n && s[n - 1] != '\r' && s[n - 1] != '\n') --n;
    size_t i = 0;
#ifdef SK_FS_VECTOR
    // Skip a run of nonzero ASCII. No pending scalar crosses this prefix.
    while (n - i >= 64) {
        __m128i a = _mm_loadu_si128((const __m128i *)(s + i));
        __m128i b = _mm_loadu_si128((const __m128i *)(s + i + 16));
        __m128i c = _mm_loadu_si128((const __m128i *)(s + i + 32));
        __m128i d = _mm_loadu_si128((const __m128i *)(s + i + 48));
        __m128i lo = _mm_min_epu8(_mm_min_epu8(a, b), _mm_min_epu8(c, d));
        __m128i hi = _mm_or_si128(_mm_or_si128(a, b), _mm_or_si128(c, d));
        if (_mm_movemask_epi8(_mm_or_si128(hi, _mm_cmpeq_epi8(lo, _mm_setzero_si128())))) break;
        i += 64;
    }
    unsigned carry = 0;
    while (n - i >= 16) {
        __m128i v = _mm_loadu_si128((const __m128i *)(s + i));
        unsigned multi = (unsigned)_mm_movemask_epi8(v);
        if (_mm_movemask_epi8(_mm_cmpeq_epi8(v, _mm_setzero_si128()))) return false;
        if (multi || carry) {
            // Signed comparisons on bytes with the high bit set. Every lead
            // requests one, two or three continuation bytes, including those
            // due at the beginning of the next vector.
            unsigned cont = (unsigned)_mm_movemask_epi8(_mm_cmpgt_epi8(_mm_set1_epi8(-64), v));
            unsigned lead = multi ^ cont;
            unsigned three = multi & (unsigned)_mm_movemask_epi8(_mm_cmpgt_epi8(v, _mm_set1_epi8(-33)));
            unsigned four = multi & (unsigned)_mm_movemask_epi8(_mm_cmpgt_epi8(v, _mm_set1_epi8(-17)));
            unsigned want = carry | (lead << 1) | (three << 2) | (four << 3);
            if ((want & 65535) != cont) return false;
            carry = want >> 16;
            // Legal leads are C2..F4. E0, ED, F0 and F4 also restrict the
            // second byte to exclude overlong forms, surrogates and > U+10FFFF.
            __m128i bad = _mm_or_si128(_mm_cmpgt_epi8(_mm_set1_epi8(-62), v),
                                       _mm_cmpgt_epi8(v, _mm_set1_epi8(-12)));
            if (lead & (unsigned)_mm_movemask_epi8(bad)) return false;
            __m128i special = _mm_or_si128(
                _mm_or_si128(_mm_cmpeq_epi8(v, _mm_set1_epi8(-32)), _mm_cmpeq_epi8(v, _mm_set1_epi8(-19))),
                _mm_or_si128(_mm_cmpeq_epi8(v, _mm_set1_epi8(-16)), _mm_cmpeq_epi8(v, _mm_set1_epi8(-12))));
            unsigned constrained = (unsigned)_mm_movemask_epi8(special);
            while (constrained) {
                size_t at = i + sk_fs_first_bit(constrained);
                if (at + 1 == n) return false;
                unsigned first = (unsigned char)s[at], next = (unsigned char)s[at + 1];
                if ((first == 0xe0 && next < 0xa0) || (first == 0xed && next >= 0xa0) ||
                    (first == 0xf0 && next < 0x90) || (first == 0xf4 && next >= 0x90)) return false;
                constrained &= constrained - 1;
            }
        }
        i += 16;
    }
    while (carry) {
        if (i == n || (s[i] & 0xc0) != 0x80) return false;
        ++i;
        carry >>= 1;
    }
#endif
    return i == n || (!memchr(s + i, 0, n - i) && sk_valid_utf8(s + i, n - i));
}

static sk_line_result sk_fs_block_line(sk_fs_entry *e, size_t limit, size_t first_end) {
    sk_line_result result = {false, SK_LITERAL(""), SK_LITERAL(""), false};
    // Keep both allocations private while crossing blocks. In particular,
    // discarding an arbitrarily large bad record reuses one scratch block.
    sk_buffer *block = NULL, *copy = NULL;
    size_t length = 0, capacity = 0;
    bool too_long = false;
    // Move a small, incomplete tail directly to the next private block. Never
    // extend the old block in place: a previous line can still be reachable.
    // A fixed allocation size lets the allocator reuse released blocks,
    // including when consecutive partial records have different lengths.
    size_t prefix = 0, held = SK_FS_BLOCK + SK_FS_PREFIX;
    if (first_end && first_end == e->window.length && first_end <= limit && first_end <= SK_FS_PREFIX) {
        prefix = first_end;
        block = sk_fs_block(e);
        if (!block) goto oom;
        memcpy(block->data, e->window.data, prefix);
        e->window = SK_LITERAL("");
    }
    for (;;) {
        sk_string data = e->window;
        if (!data.length) {
            if (!block && !(block = sk_fs_block(e))) goto oom;
            size_t bytes = prefix + fread(block->data + prefix, 1, SK_FS_BLOCK, e->file);
            // A record spanning more than two blocks reuses this same private
            // allocation. Clear only the prefix, retaining its real capacity.
            prefix = 0;
            if (ferror(e->file)) {
                result.sk_f_error = SK_LITERAL("could not read input line");
                break;
            }
            data = sk_view(block->data, bytes);
        }
        size_t n = block ? sk_fs_eol(data.data, data.length) : first_end;
        bool ended = n < data.length;
        bool complete = ended || feof(e->file);
        if (n > limit - length) too_long = true;
        if (!too_long && n && (copy || !complete)) {
            if (length + n > capacity) {
                if (!capacity) capacity = 128;
                while (capacity < length + n) capacity *= 2;
                if (capacity > limit) capacity = limit;
                sk_buffer *grown = sk_resize_buffer(copy, capacity);
                if (!grown) goto oom;
                copy = grown;
            }
            memcpy(copy->data + length, data.data, n);
            length += n;
        }
        if (!complete) {
            e->window = SK_LITERAL("");
            continue;
        }
        bool refill = block && data.length;
        if (refill) {
            if (data.length < SK_FS_BLOCK / 4) {
                // A saved line from a tiny file should not pin a full block.
                sk_buffer *compact = sk_resize_buffer(block, data.length);
                if (compact) { block = compact; held = data.length; }
            }
            data = sk_publish(block, data.length, held);
            block = NULL;
            sk_fs_stream_budget(SK_FS_BLOCK);
        }
        e->after_cr = ended && data.data[n] == '\r';
        e->window = sk_subview(data, n + ended, data.length - n - ended);
        // A continuation in a separate copy may start inside a scalar in
        // this block. Certify only the following complete lines in that case.
        bool validated = refill && ended && !copy && !too_long;
        if (refill) e->checked_lines = sk_fs_check_lines(validated ? data : e->window);
        validated = validated && e->checked_lines;
        if (too_long) {
            result.sk_f_error = SK_LITERAL("line exceeds byte limit");
            break;
        }
        const char *bytes = copy ? copy->data : data.data;
        if (!copy) length = n;
        if (!validated && length && memchr(bytes, 0, length)) {
            result.sk_f_error = SK_LITERAL("input line contains a NUL byte");
        } else if (!validated && !sk_valid_utf8(bytes, length)) {
            result.sk_f_error = SK_LITERAL("input line is not valid UTF-8");
        } else {
            result.sk_f_ok = true;
            result.sk_f_done = !ended && !length;
            result.sk_f_value = copy ? sk_publish(copy, length, capacity) : sk_subview(data, 0, n);
            copy = NULL;
        }
        break;
    }
    free(block);
    free(copy);
    return result;
oom:
    free(block);
    free(copy);
    result.sk_f_error = SK_LITERAL("out of memory");
    return result;
}

static sk_fs_OpenResult sk_fs_open(sk_string path) {
    sk_fs_OpenResult result = {0};
    sk_fs_entry *e = sk_fs_new();
    if (!e || !path.length || !(e->file = sk_open(path, false))) {
        free(e);
        result.sk_f_error = SK_LITERAL("could not open file for reading");
        return result;
    }
    e->regular = sk_fs_regular(e->file);
    result.sk_f_value.sk_f_token.sk_f_id = sk_fs_register(e);
    result.sk_f_ok = true;
    result.sk_f_error = SK_LITERAL("");
    return result;
}

SK_INLINE sk_line_result sk_fs_line(sk_fs_Reader reader, int64_t limit) {
    sk_fs_entry *e = sk_fs_reader(reader);
    if (e && limit <= 16777216) {
        if (limit < 0 || !e->regular) return sk_read_line_from(e->file, &e->after_cr, limit);
        sk_fs_finish_cr(e);
        // The common path has neither a private allocation nor a refill.
        sk_string data = e->window;
        size_t n = sk_fs_eol(data.data, data.length);
        if (n < data.length && n <= (size_t)limit &&
                (e->checked_lines || (!memchr(data.data, 0, n) && sk_valid_utf8(data.data, n)))) {
            // Consume a buffered CRLF at once. A trailing CR still needs a
            // deferred check when the next call crosses the block boundary.
            bool cr = data.data[n] == '\r';
            size_t step = n + 1;
            if (cr && step < data.length && data.data[step] == '\n') {
                cr = false;
                ++step;
            }
            e->after_cr = cr;
            sk_fs_advance(e, step);
            sk_line_result ready = {true, sk_subview(data, 0, n), SK_LITERAL(""), false};
            return ready;
        }
        return sk_fs_block_line(e, (size_t)limit, n);
    }
    sk_line_result result = {false, SK_LITERAL(""), SK_LITERAL("closed file handle"), false};
    if (e) result.sk_f_error = SK_LITERAL("line limit exceeds 16777216 bytes");
    return result;
}

static sk_fs_Chunk sk_fs_read(sk_fs_Reader reader, int64_t size) {
    sk_fs_Chunk result = {false, SK_LITERAL(""), SK_LITERAL(""), false};
    sk_fs_entry *e = sk_fs_reader(reader);
    if (!e) result.sk_f_error = SK_LITERAL("closed file handle");
    else if (size < 1 || size > 16777216) result.sk_f_error = SK_LITERAL("expected 1..16777216 bytes");
    else {
        sk_fs_finish_cr(e);
        // A raw read can leave the cursor in the middle of a UTF-8 scalar.
        e->checked_lines = false;
        if ((size_t)size <= e->window.length) {
            result.sk_f_value = sk_subview(e->window, 0, (size_t)size);
            result.sk_f_ok = true;
            sk_fs_advance(e, (size_t)size);
            return result;
        }
        sk_buffer *buf = sk_fs_buffer(e, (size_t)size);
        if (!buf) {
            result.sk_f_error = SK_LITERAL("out of memory");
            return result;
        }
        size_t n = e->window.length;
        if (n) {
            memcpy(buf->data, e->window.data, n);
            sk_fs_advance(e, n);
        }
        n += fread(buf->data + n, 1, (size_t)size - n, e->file);
        if (ferror(e->file)) result.sk_f_error = SK_LITERAL("could not read file");
        else {
            result.sk_f_ok = true;
            result.sk_f_done = n == 0;
            if (n) {
                size_t capacity = (size_t)size;
                if (n < capacity / 4 && capacity >= 16384) {
                    sk_buffer *compact = sk_resize_buffer(buf, n);
                    if (compact) { buf = compact; capacity = n; }
                }
                result.sk_f_value = sk_publish(buf, n, capacity);
                sk_fs_stream_budget(capacity);
                return result;
            }
        }
        free(buf);
    }
    return result;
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
    return sk_fs_finish(sk_fs_find(writer.sk_f_token.sk_f_id, true), SK_FS_REPLACE);
}

static sk_fs_Status sk_fs_commit_new(sk_fs_Writer writer) {
    return sk_fs_finish(sk_fs_find(writer.sk_f_token.sk_f_id, true), SK_FS_CREATE);
}

static sk_fs_Status sk_fs_discard(sk_fs_Writer writer) {
    return sk_fs_finish(sk_fs_find(writer.sk_f_token.sk_f_id, true), SK_FS_DISCARD);
}
