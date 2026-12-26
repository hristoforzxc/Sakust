// One immutable read window for each open input. Stdin borrows its FILE
// from the host and participates in the main program's roots only.
#ifdef __wasi__
#include <wasi/api.h>
#elif !defined(_WIN32)
#include <sys/stat.h>
#include <unistd.h>
#endif

typedef struct {
    FILE *file;
    sk_string window;
    sk_buffer *spare;
    size_t preferred;
    bool after_cr, regular;
    // All delimited lines remaining in window are valid, starting at a scalar boundary.
    bool checked_lines;
} sk_stream;

// A regular file can fill a block without waiting for an unrelated writer.
// Pipes, terminals and other streams retain the one-record stdio path.
#ifndef SK_FS_BLOCK
#define SK_FS_BLOCK ((size_t)65536)
#endif
#define SK_FS_PREFIX ((size_t)2048)

static sk_buffer *sk_fs_buffer(sk_stream *e, size_t capacity) {
    // Never use a previous line window for a different-sized raw read, or
    // keep a large one-off request resident for the lifetime of the file.
    e->preferred = capacity >= 16384 && capacity <= 1048576 ? capacity : 0;
    sk_buffer *block = e->spare;
    e->spare = NULL;
    if (block && block->header.bytes == sizeof(*block) + capacity + 1) return block;
    free(block);
    return sk_resize_buffer(NULL, capacity);
}

static sk_buffer *sk_fs_block(sk_stream *e) {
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
#elif defined(__wasi__)
    // The browser exposes only character streams. Inspect the descriptor
    // type without requiring file metadata rights or fd_filestat_get.
    __wasi_fdstat_t info;
    return !__wasi_fd_fdstat_get(fileno(stream), &info) && info.fs_filetype == __WASI_FILETYPE_REGULAR_FILE;
#else
    struct stat info;
    return !fstat(fileno(stream), &info) && S_ISREG(info.st_mode);
#endif
}

SK_INLINE void sk_fs_advance(sk_stream *e, size_t n) {
    if (n == e->window.length) e->window = SK_LITERAL("");
    else {
        e->window.data += n;
        e->window.length -= n;
    }
}

SK_INLINE void sk_fs_finish_cr(sk_stream *e) {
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

static sk_line_result sk_fs_block_line(sk_stream *e, size_t limit, size_t first_end) {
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
                while (capacity < length + n) {
                    if (capacity > SIZE_MAX / 2) { capacity = length + n; break; }
                    capacity *= 2;
                }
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

SK_INLINE sk_line_result sk_stream_line(sk_stream *e, int64_t limit) {
    if (limit < 0 || !e->regular) return sk_read_line_from(e->file, &e->after_cr, limit);
    if ((uint64_t)limit > SIZE_MAX) limit = (int64_t)SIZE_MAX;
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

// Fill a bounded binary request, stopping early only on EOF or an error.
// A line read can already have buffered the beginning of this chunk.
static sk_string sk_stream_read(sk_stream *e, int64_t size, sk_string *out) {
    if (size < 1 || size > 16777216) return SK_LITERAL("expected 1..16777216 bytes");
    sk_fs_finish_cr(e);
    // A raw read can leave the cursor in the middle of a UTF-8 scalar.
    e->checked_lines = false;
    size_t capacity = (size_t)size;
    if (capacity <= e->window.length) {
        *out = sk_subview(e->window, 0, capacity);
        sk_fs_advance(e, capacity);
        return SK_LITERAL("");
    }
    // A short read may already have observed EOF, including a final line
    // window. Its unread tail is immutable and can be returned directly.
    if (feof(e->file) && !ferror(e->file)) {
        if (e->window.length) {
            *out = e->window;
            e->window = SK_LITERAL("");
        }
        free(e->spare);
        e->spare = NULL;
        e->preferred = 0;
        return SK_LITERAL("");
    }
    sk_buffer *buf = sk_fs_buffer(e, capacity);
    if (!buf) return SK_LITERAL("out of memory");
    size_t n = e->window.length;
    if (n) {
        memcpy(buf->data, e->window.data, n);
        sk_fs_advance(e, n);
    }
    n += fread(buf->data + n, 1, capacity - n, e->file);
    if (ferror(e->file)) {
        free(buf);
        return SK_LITERAL("could not read file");
    }
    if (n) {
        if (n < capacity / 4 && capacity >= 16384) {
            sk_buffer *compact = sk_resize_buffer(buf, n);
            if (compact) { buf = compact; capacity = n; }
        }
        *out = sk_publish(buf, n, capacity);
        sk_fs_stream_budget(capacity);
    } else free(buf);
    return SK_LITERAL("");
}
