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
    // Allow one early sweep after a burst of transient data. If that data
    // survives, later reads use the ordinary geometric threshold again.
    if (capacity >= 16384 && sk_gc.limit > capacity &&
        (sk_gc.live - sk_gc.untraced < 5 * capacity || sk_gc.retained < 4 * capacity))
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

// A block may end in the middle of a scalar. Only certify complete records,
// never the trailing fragment. Invalid blocks fall back to exact diagnostics
// on the offending line, so a later bad line cannot poison an earlier one.
static bool sk_fs_check_lines(sk_string window) {
    const char *s = window.data;
    size_t n = window.length;
#ifdef SK_TEXT_VECTOR
    while (n >= 16) {
        if (sk_break_bits(s + n - 16)) break;
        n -= 16;
    }
#endif
    while (n && s[n - 1] != '\r' && s[n - 1] != '\n') --n;
    return sk_valid_text(s, n);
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
        size_t n = block ? sk_text_eol(data.data, data.length) : first_end;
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
    size_t n = sk_text_eol(data.data, data.length);
    if (n < data.length && n <= (size_t)limit &&
            (e->checked_lines || sk_valid_text(data.data, n))) {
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

// After resolving a pending CR, consume the same read-ahead tail for
// both immutable chunks and caller-owned arrays. Only the requested
// bytes may change. The caller checks ferror even after a partial read.
SK_INLINE size_t sk_stream_copy(sk_stream *e, char *dest, size_t wanted) {
    size_t n = e->window.length < wanted ? e->window.length : wanted;
    if (n) {
        memcpy(dest, e->window.data, n);
        sk_fs_advance(e, n);
    }
    if (n < wanted) n += fread(dest + n, 1, wanted - n, e->file);
    return n;
}

// A pending token can be prepended to the next read. Reserve a fixed
// prefix budget so that successive buffers have the same allocation size.
// Only fresh bytes count towards the requested read size and file offset.
static sk_string sk_stream_fill(sk_stream *e, int64_t size, sk_string *out, bool poll_after,
                                sk_string prefix, size_t reserve) {
    if (size < 1 || size > 16777216) return SK_LITERAL("expected 1..16777216 bytes");
    if (prefix.length > reserve || reserve > 16777216) sk_runtime_error("invalid read prefix");
    sk_fs_finish_cr(e);
    // A raw read can leave the cursor in the middle of a UTF-8 scalar.
    e->checked_lines = false;
    size_t wanted = (size_t)size;
    if (!prefix.length && wanted <= e->window.length) {
        *out = sk_subview(e->window, 0, wanted);
        sk_fs_advance(e, wanted);
        return SK_LITERAL("");
    }
    // A short read may already have observed EOF, including a final line
    // window. Its unread tail is immutable and can be returned directly.
    if (!prefix.length && feof(e->file) && !ferror(e->file)) {
        if (e->window.length) {
            *out = e->window;
            e->window = SK_LITERAL("");
        }
        free(e->spare);
        e->spare = NULL;
        e->preferred = 0;
        return SK_LITERAL("");
    }
    size_t capacity = wanted + reserve;
    sk_buffer *buf = sk_fs_buffer(e, capacity);
    if (!buf) return SK_LITERAL("out of memory");
    if (prefix.length) memcpy(buf->data, prefix.data, prefix.length);
    size_t n = sk_stream_copy(e, buf->data + prefix.length, wanted);
    if (ferror(e->file)) {
        free(buf);
        return SK_LITERAL("could not read file");
    }
    n += prefix.length;
    if (n) {
        if (n < capacity / 4 && capacity >= 16384) {
            sk_buffer *compact = sk_resize_buffer(buf, n);
            if (compact) { buf = compact; capacity = n; }
        }
        *out = sk_publish(buf, n, capacity);
        if (poll_after) sk_fs_stream_budget(capacity);
    } else free(buf);
    return SK_LITERAL("");
}

static sk_string sk_stream_read(sk_stream *e, int64_t size, sk_string *out, bool poll_after) {
    return sk_stream_fill(e, size, out, poll_after, SK_LITERAL(""), 0);
}
