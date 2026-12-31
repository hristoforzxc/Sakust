// Literals, arguments and temporary formatting buffers have no managed owner.
// A slice keeps the original allocation alive, even at an interior address.
typedef struct sk_string {
    const char *data;
    size_t length;
    union {
        sk_header *owner;
        struct sk_string *view_next;
    };
} sk_string;

static sk_string sk_view(const char *data, size_t length) {
    if (length > (size_t)INT64_MAX) sk_runtime_error("String is too long for Int length");
    sk_string result = {data, length, {NULL}};
    return result;
}

#define SK_LITERAL(s) sk_view((s), sizeof(s) - 1)

#ifdef SK_TRIM_VIEWS
// Only references inside the initialized storage of live, managed arrays
// may be retargeted. Trace all stack, task, file and host roots first. A
// single direct reference pins its buffer, including borrowed parameters.
typedef struct { sk_header header; size_t used; char data[]; } sk_view_page;
static SK_LOCAL bool sk_saving;

// Compact a regular read when at least 1/16 can be returned. For large
// allocations bound the transient copy to an eighth of the source.
SK_INLINE size_t sk_view_limit(const sk_header *h) {
    if (h->kind == SK_STRING_PAGE || h->kind == SK_TCP_RUN) return h->bytes / 8;
    return h->bytes <= 512 * 1024 ? h->bytes - h->bytes / 16 : h->bytes / 8;
}

// Each live array is visited once, each active field in it exactly once.
// While the mutator is stopped, borrow the owner slot as an intrusive link.
// The list head on the original buffer identifies the owner for all slots.
// Before resuming, either restore every owner or move every view together.
static void sk_pin_views(sk_header *h) {
    while (h->views) {
        sk_string *s = h->views;
        h->views = s->view_next;
        s->owner = h;
    }
}
#endif

static void sk_trace_string(const void *slot) {
    const sk_string *s = slot;
    sk_header *h = s->owner;
#ifdef SK_TRIM_VIEWS
    // Keep the current string page appendable while any value on it
    // survives. Only older pages can be compacted. This is a weak cursor:
    // a page without live strings still dies in the same collection.
    if (sk_saving && h && h != sk_gc.string_page && sk_can_trim(h)) {
#ifdef SK_PARALLEL
        // A worker has no authority over the submitting thread's storage.
        if (h->worker_owned != sk_in_worker) return;
#endif
        if (h->marked && !h->views) return;
        if (s->length > sk_view_limit(h)) {
            if (h->marked) sk_pin_views(h);
            h->views = NULL;
        } else {
            sk_string *entry = (sk_string *)slot;
            entry->view_next = h->marked ? h->views : NULL;
            h->views = entry;
        }
        h->marked = true;
        return;
    }
#endif
    sk_mark(h);
}

SK_INLINE sk_string sk_subview(sk_string text, size_t start, size_t length) {
    if (!length) return SK_LITERAL("");
    sk_string result = {text.data + start, length, {text.owner}};
    return result;
}

// A growing buffer is private to the reader until it publishes a valid string.
typedef struct { sk_header header; char data[]; } sk_buffer;

static sk_buffer *sk_resize_buffer(sk_buffer *buffer, size_t capacity) {
    if (capacity >= SIZE_MAX - sizeof(sk_buffer)) return NULL;
    size_t bytes = sizeof(sk_buffer) + capacity + 1;
    return buffer ? realloc(buffer, bytes) : malloc(bytes);
}

static sk_string sk_publish(sk_buffer *buffer, size_t length, size_t capacity) {
    buffer->data[length] = '\0';
    sk_track(&buffer->header, SK_TEXT, sizeof(*buffer) + capacity + 1);
    sk_string result = sk_view(buffer->data, length);
    result.owner = &buffer->header;
    return result;
}

SK_INLINE int64_t sk_len(sk_string value) {
    return (int64_t)value.length;
}

SK_INLINE int64_t sk_byte_at(sk_string value, int64_t index) {
    if (index < 0 || (uint64_t)index >= value.length) {
        sk_runtime_error("String byte index out of bounds");
    }
    return (unsigned char)value.data[index];
}

static bool sk_equal(sk_string a, sk_string b) {
    return a.length == b.length && (a.data == b.data || memcmp(a.data, b.data, a.length) == 0);
}

// Unsigned lexicographic order of validated UTF-8 is Unicode scalar order.
static int sk_compare_text(sk_string a, sk_string b) {
    size_t prefix = a.length < b.length ? a.length : b.length;
    int diff = memcmp(a.data, b.data, prefix);
    return diff ? diff : (a.length > b.length) - (a.length < b.length);
}

static void sk_write_stdout(sk_string value) {
    if (!sk_drain_output() || fwrite(value.data, 1, value.length, stdout) != value.length)
        sk_runtime_error("could not write standard output");
}

static void sk_flush_stdout(void) {
#ifdef SK_FILE_OUTPUT
    if (sk_output_regular) {
        if (!sk_sync_output()) sk_runtime_error("could not flush standard output");
        return;
    }
#endif
    if (fflush(stdout) || ferror(stdout)) sk_runtime_error("could not flush standard output");
}

static void sk_eprint(sk_string value) {
    if (!sk_sync_output()) sk_runtime_error("could not flush standard output");
    fwrite(value.data, 1, value.length, stderr);
    fputc('\n', stderr);
}

static void sk_assert(bool condition, sk_string message, const char *location) {
    if (condition) return;
#ifdef SK_LIBRARY
    sk_lib_assertion(location, message.data, message.length);
#else
    (void)sk_sync_output();
    fprintf(stderr, "%s: assertion failed: ", location);
    sk_eprint(message);
    sk_runtime_exit();
#endif
}

// Reserve exactly one record, including its LF. A null result selects
// the stdio path without exposing a partially constructed record.
SK_INLINE char *sk_buffer_line(size_t length) {
#ifdef SK_OUTPUT_BLOCK
    if (sk_output_regular && length < sizeof(sk_output_block)) {
        if (length >= sizeof(sk_output_block) - sk_output_used && !sk_drain_output())
            sk_runtime_error("could not write standard output");
        char *line = sk_output_block + sk_output_used;
        sk_output_used += length + 1;
        return line;
    }
#else
    (void)length;
#endif
    return NULL;
}

static void sk_print_string(sk_string value) {
    char *line = sk_buffer_line(value.length);
    if (line) {
        if (value.length) memcpy(line, value.data, value.length);
        line[value.length] = '\n';
        return;
    }
    sk_write_stdout(value);
    if (putchar('\n') == EOF) sk_runtime_error("could not write standard output");
}

// Concatenation checks run at the original expression boundaries, before any output.
static size_t sk_concat_length(size_t a, size_t b) {
    uint64_t length = (uint64_t)a + b;
    if (length >= SIZE_MAX || length > INT64_MAX) sk_runtime_error("String is too long");
    return (size_t)length;
}

// Compare only the common prefix, even when the pieces end at different
// byte offsets. Empty pieces are skipped on both sides before testing EOF.
static int sk_compare_parts(const sk_string *a, size_t an, const sk_string *b, size_t bn) {
    size_t i = 0, j = 0, x = 0, y = 0;
    for (;;) {
        while (i < an && x == a[i].length) { ++i; x = 0; }
        while (j < bn && y == b[j].length) { ++j; y = 0; }
        if (i == an || j == bn) return (i < an) - (j < bn);
        size_t left = a[i].length - x, right = b[j].length - y;
        size_t n = left < right ? left : right;
        int diff = memcmp(a[i].data + x, b[j].data + y, n);
        if (diff) return diff;
        x += n;
        y += n;
    }
}

// The same bounds check as byte_at on the joined value. The index and
// all contributing expressions have already run exactly once.
static int64_t sk_parts_byte_at(const sk_string *parts, size_t count, size_t length, int64_t index) {
    if ((uint64_t)index >= length) sk_runtime_error("String byte index out of bounds");
    size_t offset = (size_t)index;
    for (size_t i = 0; i < count; ++i) {
        if (offset < parts[i].length) return (unsigned char)parts[i].data[offset];
        offset -= parts[i].length;
    }
    sk_runtime_error("inconsistent string length");
    return 0;
}

static void sk_print_parts(const sk_string *parts, size_t count, size_t length) {
    char row[512];
    char *line = sk_buffer_line(length);
    if (line || length < sizeof(row)) {
        char *out = line ? line : row;
        for (size_t i = 0; i < count; ++i) {
            memcpy(out, parts[i].data, parts[i].length);
            out += parts[i].length;
        }
        *out = '\n';
        if (!line) sk_write_stdout(sk_view(row, length + 1));
    } else {
        for (size_t i = 0; i < count; ++i) sk_write_stdout(parts[i]);
        if (putchar('\n') == EOF) sk_runtime_error("could not write standard output");
    }
}

SK_INLINE sk_string sk_slice(sk_string text, int64_t start, int64_t end) {
    if (start < 0 || end < start || end > sk_len(text)) {
        sk_runtime_error("String slice out of bounds");
    }
    // Every input string is valid UTF-8; continuation bytes cannot start a slice.
    if ((start < sk_len(text) && (text.data[start] & 0xc0) == 0x80) ||
        (end < sk_len(text) && (text.data[end] & 0xc0) == 0x80)) {
        sk_runtime_error("String slice must end and start at a UTF-8 boundary");
    }
    return sk_subview(text, (size_t)start, (size_t)(end - start));
}

static bool sk_space(char byte) {
    return byte == ' ' || (byte >= '\t' && byte <= '\r');
}

static sk_string sk_trim(sk_string text) {
    size_t start = 0, end = text.length;
    while (start < end && sk_space(text.data[start])) ++start;
    while (end > start && sk_space(text.data[end - 1])) --end;
    return sk_subview(text, start, end - start);
}

#if !defined(SK_FS_SCALAR) && !defined(SK_UTF8_SCALAR)
#if defined(__SSE2__) || defined(_M_X64)
#include <emmintrin.h>
#define SK_TEXT_SSE2 1
#elif defined(__aarch64__) && defined(__ARM_NEON)
#include <arm_neon.h>
#define SK_TEXT_NEON 1
#endif
#endif

#if defined(SK_TEXT_SSE2) || defined(SK_TEXT_NEON)
#define SK_TEXT_VECTOR 1
SK_INLINE unsigned sk_text_first_bit(unsigned mask) {
#ifdef _MSC_VER
    unsigned long bit;
    _BitScanForward(&bit, mask);
    return (unsigned)bit;
#else
    return (unsigned)__builtin_ctz(mask);
#endif
}

#ifdef SK_TEXT_NEON
// Reduce sixteen 00/ff comparison lanes to a bit set in address order.
// The sums of the low and high halves fit separately in one byte.
SK_INLINE unsigned sk_text_bits(uint8x16_t matches) {
    static const uint8_t bits[] = {1, 2, 4, 8, 16, 32, 64, 128, 1, 2, 4, 8, 16, 32, 64, 128};
    uint8x16_t weighted = vandq_u8(matches, vld1q_u8(bits));
    return (unsigned)vaddv_u8(vget_low_u8(weighted)) | ((unsigned)vaddv_u8(vget_high_u8(weighted)) << 8);
}

SK_INLINE uint8x16_t sk_text_space_lanes(uint8x16_t v) {
    return vorrq_u8(vceqq_u8(v, vdupq_n_u8(32)), vcleq_u8(vsubq_u8(v, vdupq_n_u8(9)), vdupq_n_u8(4)));
}
#endif

SK_INLINE unsigned sk_break_bits(const char *s) {
#ifdef SK_TEXT_SSE2
    __m128i v = _mm_loadu_si128((const __m128i *)s);
    return (unsigned)_mm_movemask_epi8(_mm_or_si128(_mm_cmpeq_epi8(v, _mm_set1_epi8('\n')),
                                                    _mm_cmpeq_epi8(v, _mm_set1_epi8('\r'))));
#else
    uint8x16_t v = vld1q_u8((const uint8_t *)s);
    return sk_text_bits(vorrq_u8(vceqq_u8(v, vdupq_n_u8('\r')), vceqq_u8(v, vdupq_n_u8('\n'))));
#endif
}

SK_INLINE unsigned sk_line_bits(const char *s) {
    return sk_break_bits(s) | (sk_break_bits(s + 16) << 16);
}
#endif

// Locate a line ending within a single immutable block.
SK_INLINE size_t sk_text_eol(const char *s, size_t n) {
    size_t i = 0;
#ifdef SK_TEXT_VECTOR
    // Exact masks on short lines, then skip wide blocks whose minimum
    // excludes both CR and LF. Fall back to exact tests at any control.
    for (; i < 64 && n - i >= 32; i += 32) {
        unsigned mask = sk_line_bits(s + i);
        if (mask) return i + sk_text_first_bit(mask);
    }
    for (; n - i >= 64; i += 64) {
#ifdef SK_TEXT_SSE2
        const __m128i cr = _mm_set1_epi8('\r');
        __m128i a = _mm_loadu_si128((const __m128i *)(s + i));
        __m128i b = _mm_loadu_si128((const __m128i *)(s + i + 16));
        __m128i c = _mm_loadu_si128((const __m128i *)(s + i + 32));
        __m128i d = _mm_loadu_si128((const __m128i *)(s + i + 48));
        __m128i lo = _mm_min_epu8(_mm_min_epu8(a, b), _mm_min_epu8(c, d));
        if (_mm_movemask_epi8(_mm_cmpeq_epi8(lo, _mm_min_epu8(lo, cr)))) break;
#else
        const uint8_t *p = (const uint8_t *)s + i;
        uint8x16_t a = vminq_u8(vld1q_u8(p), vld1q_u8(p + 16));
        uint8x16_t b = vminq_u8(vld1q_u8(p + 32), vld1q_u8(p + 48));
        if (vminvq_u8(vminq_u8(a, b)) <= '\r') break;
#endif
    }
    for (; n - i >= 16; i += 16) {
        unsigned mask = sk_break_bits(s + i);
        if (mask) return i + sk_text_first_bit(mask);
    }
#endif
    while (i < n && s[i] != '\n' && s[i] != '\r') ++i;
    return i;
}

SK_INLINE size_t sk_word_end(const char *s, size_t n) {
    size_t i = 0;
#ifdef SK_TEXT_SSE2
    // All bytes in [9, 13] and ASCII space, never a UTF-8 continuation.
    const __m128i space = _mm_set1_epi8(32), tab = _mm_set1_epi8(9), four = _mm_set1_epi8(4);
    for (; n - i >= 16; i += 16) {
        __m128i v = _mm_loadu_si128((const __m128i *)(s + i));
        __m128i d = _mm_sub_epi8(v, tab);
        unsigned mask = (unsigned)_mm_movemask_epi8(_mm_or_si128(
            _mm_cmpeq_epi8(v, space), _mm_cmpeq_epi8(d, _mm_min_epu8(d, four))));
        if (mask) return i + sk_text_first_bit(mask);
    }
#elif defined(SK_TEXT_NEON)
    for (; n - i >= 16; i += 16) {
        unsigned mask = sk_text_bits(sk_text_space_lanes(vld1q_u8((const uint8_t *)s + i)));
        if (mask) return i + sk_text_first_bit(mask);
    }
#endif
    while (i < n && !sk_space(s[i])) ++i;
    return i;
}

static bool sk_next_word(sk_string text, size_t *cursor, sk_string *word) {
    size_t i = *cursor;
    while (i < text.length && sk_space(text.data[i])) ++i;
    if (i == text.length) return false;
    size_t start = i;
    i += sk_word_end(text.data + i, text.length - i);
    *word = sk_subview(text, start, i - start);
    *cursor = i;
    return true;
}

static bool sk_next_line(sk_string text, size_t *cursor, sk_string *line) {
    size_t start = *cursor, i = start;
    if (start == text.length) return false;
    i += sk_text_eol(text.data + i, text.length - i);
    *line = sk_subview(text, start, i - start);
    if (i < text.length && text.data[i++] == '\r' && i < text.length && text.data[i] == '\n') ++i;
    *cursor = i;
    return true;
}

// Critical factorization for Crochemore and Perrin's Two-Way algorithm.
// 'cut' is the start of the maximal suffix, avoiding a -1 size_t sentinel.
static size_t sk_search_suffix(const unsigned char *p, size_t n, bool reverse, size_t *period) {
    size_t cut = 0, next = 1, equal = 0, step = 1;
    while (equal < n - next) {
        unsigned a = p[cut + equal], b = p[next + equal];
        if (a == b) {
            if (++equal == step) {
                next += step;
                equal = 0;
            }
        } else if ((b > a) != reverse) {
            cut = next++;
            step = 1;
            equal = 0;
        } else {
            next += equal + 1;
            step = next - cut;
            equal = 0;
        }
    }
    *period = step;
    return cut;
}

static size_t sk_search_long(const char *data, size_t count, const char *needle, size_t size) {
    size_t period, other_period;
    const unsigned char *p = (const unsigned char *)needle;
    size_t cut = sk_search_suffix(p, size, false, &period);
    size_t other = sk_search_suffix(p, size, true, &other_period);
    if (other > cut) {
        cut = other;
        period = other_period;
    }
    size_t overlap = 0;
    if (period <= size - cut && !memcmp(needle, needle + period, cut)) {
        overlap = size - period;
    } else {
        period = cut > size - cut ? cut : size - cut;
    }
    size_t pos = 0, known = 0;
    while (pos < count) {
        size_t j = cut > known ? cut : known;
        while (j < size && data[pos + j] == needle[j]) ++j;
        if (j < size) {
            pos += j - cut + 1;
            known = 0;
            continue;
        }
        j = cut;
        while (j > known && data[pos + j - 1] == needle[j - 1]) --j;
        if (j <= known) return pos;
        pos += period;
        known = overlap;
    }
    return count;
}

#ifdef SK_TEXT_VECTOR
SK_INLINE unsigned sk_match_bits(const char *s, char c) {
#ifdef SK_TEXT_SSE2
    __m128i v = _mm_loadu_si128((const __m128i *)s);
    return (unsigned)_mm_movemask_epi8(_mm_cmpeq_epi8(v, _mm_set1_epi8(c)));
#else
    return sk_text_bits(vceqq_u8(vld1q_u8((const uint8_t *)s), vdupq_n_u8((uint8_t)c)));
#endif
}
#endif

// Count single-byte delimiters in batches without expanding the match set.
static size_t sk_count_delimiters(const char *s, size_t n, char c) {
    size_t i = 0, count = 0;
#ifdef SK_TEXT_VECTOR
#ifdef SK_TEXT_SSE2
    const __m128i marker = _mm_set1_epi8(c), zero = _mm_setzero_si128();
    __m128i sums = zero;
#else
    const uint8x16_t marker = vdupq_n_u8((uint8_t)c);
#endif
    while (n - i >= 16) {
        size_t blocks = (n - i) / 16;
        if (blocks > 128) blocks = 128;
#ifdef SK_TEXT_SSE2
        __m128i lanes = zero;
        for (size_t j = 0; j < blocks; ++j, i += 16) {
            __m128i v = _mm_loadu_si128((const __m128i *)(s + i));
            lanes = _mm_sub_epi8(lanes, _mm_cmpeq_epi8(v, marker));
        }
        sums = _mm_add_epi64(sums, _mm_sad_epu8(lanes, zero));
#else
        uint8x16_t lanes = vdupq_n_u8(0);
        for (size_t j = 0; j < blocks; ++j, i += 16) {
            uint8x16_t v = vld1q_u8((const uint8_t *)s + i);
            lanes = vsubq_u8(lanes, vceqq_u8(v, marker));
        }
        count += vaddlvq_u8(lanes);
#endif
    }
#ifdef SK_TEXT_SSE2
    uint64_t totals[2];
    _mm_storeu_si128((__m128i *)totals, sums);
    count = (size_t)(totals[0] + totals[1]);
#endif
#endif
    for (; i < n; ++i) count += s[i] == c;
    return count;
}

// sep must be nonempty. text.length denotes no match. Each successful
// split consumes the entire separator, paying for its factorization once.
SK_INLINE size_t sk_find(sk_string text, sk_string sep, size_t cursor) {
    size_t available = text.length - cursor;
    if (sep.length > available) return text.length;
    if (sep.length > 32) {
        size_t candidates = available - sep.length + 1;
        size_t offset = sk_search_long(text.data + cursor, candidates, sep.data, sep.length);
        return offset == candidates ? text.length : cursor + offset;
    }
#ifdef SK_TEXT_VECTOR
    if (sep.length == 1 && available >= 16) {
        unsigned mask = sk_match_bits(text.data + cursor, sep.data[0]);
        if (mask) return cursor + sk_text_first_bit(mask);
        cursor += 16;
    }
#endif
    while (sep.length <= text.length - cursor) {
        const char *p = memchr(text.data + cursor, (unsigned char)sep.data[0],
                               text.length - cursor - sep.length + 1);
        if (!p) break;
        cursor = (size_t)(p - text.data);
        if (sep.length == 1 || (p[sep.length - 1] == sep.data[sep.length - 1] && !memcmp(p, sep.data, sep.length)))
            return cursor;
        ++cursor;
    }
    return text.length;
}

SK_INLINE void sk_check_text_size(uint64_t length) {
    if (length >= SIZE_MAX - sizeof(sk_buffer) || length > INT64_MAX) sk_runtime_error("String is too long");
}

static sk_buffer *sk_text_buffer(uint64_t length) {
    sk_check_text_size(length);
    sk_buffer *buffer = sk_resize_buffer(NULL, (size_t)length);
    if (!buffer) sk_runtime_error("out of memory");
    return buffer;
}

// Caller has already rejected non-scalars and reserved the destination.
SK_INLINE size_t sk_scalar_width(uint32_t cp) {
    return cp < 0x80 ? 1 : cp < 0x800 ? 2 : cp < 0x10000 ? 3 : 4;
}

SK_INLINE size_t sk_encode_scalar(char *dest, uint32_t cp) {
    size_t n = sk_scalar_width(cp);
    static const unsigned char prefix[] = {0, 0, 0xc0, 0xe0, 0xf0};
    for (size_t i = n - 1; i; --i) {
        dest[i] = (char)(0x80 | (cp & 63));
        cp >>= 6;
    }
    dest[0] = (char)(prefix[n] | cp);
    return n;
}

static sk_string sk_utf8_char(int64_t value) {
    if (value <= 0 || value > 0x10ffff || (value >= 0xd800 && value <= 0xdfff))
        sk_runtime_error("utf8_char requires a non-NUL Unicode scalar");
    uint32_t cp = (uint32_t)value;
    size_t n = sk_scalar_width(cp);
    sk_buffer *buffer = sk_text_buffer(n);
    sk_encode_scalar(buffer->data, cp);
    return sk_publish(buffer, n, n);
}

// A one-byte pattern in validated text is ASCII. An equal-width replacement
// can be written directly to the destination, including in a UTF-8 string.
static sk_string sk_replace_byte(sk_string text, char from, char to) {
    sk_buffer *buffer = sk_text_buffer(text.length);
    size_t i = 0;
#ifdef SK_TEXT_SSE2
    const __m128i marker = _mm_set1_epi8(from), change = _mm_set1_epi8((char)(from ^ to));
    for (; text.length - i >= 16; i += 16) {
        __m128i v = _mm_loadu_si128((const __m128i *)(text.data + i));
        __m128i delta = _mm_and_si128(_mm_cmpeq_epi8(v, marker), change);
        _mm_storeu_si128((__m128i *)(buffer->data + i), _mm_xor_si128(v, delta));
    }
#elif defined(SK_TEXT_NEON)
    const uint8x16_t marker = vdupq_n_u8((uint8_t)from), replacement = vdupq_n_u8((uint8_t)to);
    for (; text.length - i >= 16; i += 16) {
        uint8x16_t v = vld1q_u8((const uint8_t *)text.data + i);
        vst1q_u8((uint8_t *)buffer->data + i, vbslq_u8(vceqq_u8(v, marker), replacement, v));
    }
#endif
    for (; i < text.length; ++i) {
        char c = text.data[i];
        buffer->data[i] = c == from ? to : c;
    }
    return sk_publish(buffer, text.length, text.length);
}

SK_INLINE char *sk_copy_fragment(char *out, const char *s, size_t n) {
    if (n == 1) *out = *s;
    else if (n) memcpy(out, s, n);
    return out + n;
}

// Extract all matches before advancing the input vector. The original
// bytes between delimiters are contiguous even across multiple vectors.
static sk_string sk_expand_byte(sk_string text, char from, sk_string to, size_t first) {
    size_t count = 1 + sk_count_delimiters(text.data + first + 1, text.length - first - 1, from);
    size_t keep = text.length - count;
    if (to.length > (SIZE_MAX - keep) / count) sk_runtime_error("String is too long");
    size_t length = keep + count * to.length;
    sk_buffer *buffer = sk_text_buffer(length);
    char *out = buffer->data;
    size_t cursor = 0, i = first;
#ifdef SK_TEXT_VECTOR
    for (; text.length - i >= 16; i += 16) {
        unsigned mask = sk_match_bits(text.data + i, from);
        while (mask) {
            size_t at = i + sk_text_first_bit(mask);
            out = sk_copy_fragment(out, text.data + cursor, at - cursor);
            out = sk_copy_fragment(out, to.data, to.length);
            cursor = at + 1;
            mask &= mask - 1;
        }
    }
#endif
    for (; i < text.length; ++i) {
        if (text.data[i] != from) continue;
        out = sk_copy_fragment(out, text.data + cursor, i - cursor);
        out = sk_copy_fragment(out, to.data, to.length);
        cursor = i + 1;
    }
    sk_copy_fragment(out, text.data + cursor, text.length - cursor);
    return sk_publish(buffer, length, length);
}

static sk_string sk_replace(sk_string text, sk_string old, sk_string replacement) {
    if (!old.length) sk_runtime_error("replace: empty pattern");
    if (sk_equal(old, replacement)) return text;
    size_t first = sk_find(text, old, 0);
    if (first == text.length) return text;
    if (old.length == 1) {
        if (replacement.length == 1) return sk_replace_byte(text, old.data[0], replacement.data[0]);
        return sk_expand_byte(text, old.data[0], replacement, first);
    }
    size_t length = text.length;
    for (size_t m = first; m != text.length; m = sk_find(text, old, m + old.length)) {
        length = sk_concat_length(length - old.length, replacement.length);
    }
    sk_buffer *buffer = sk_text_buffer(length);
    char *dest = buffer->data;
    size_t cursor = 0;
    for (size_t m = first; m != text.length; m = sk_find(text, old, cursor)) {
        memcpy(dest, text.data + cursor, m - cursor);
        dest += m - cursor;
        memcpy(dest, replacement.data, replacement.length);
        dest += replacement.length;
        cursor = m + old.length;
    }
    memcpy(dest, text.data + cursor, text.length - cursor);
    return sk_publish(buffer, length, length);
}

#if defined(SK_TEXT_GROWTH) && !defined(SK_NO_TEXT_GROWTH)
// Published bytes can be read concurrently. Only the owner may inspect or
// advance either cursor, and only the complete current view may grow. Slices
// and branches made from older snapshots keep their original bytes.
static sk_text_run *sk_claim_run(sk_string old, size_t left, size_t right, bool *divided) {
    if (!old.owner || old.owner->kind != SK_TEXT_RUN) return NULL;
#ifdef SK_PARALLEL
    if (old.owner->worker_owned != sk_in_worker) return NULL;
#endif
    sk_text_run *p = (sk_text_run *)old.owner;
    if (old.data != p->data + p->begin || old.length != p->end - p->begin) return NULL;
    size_t tail = p->header.bytes - sizeof(*p) - p->end;
    if (left > p->begin || right > tail) {
        if (divided && ((left && tail) || (right && p->begin))) *divided = true;
        return NULL;
    }
    p->begin -= left;
    p->end += right;
    return p;
}

// Values and lengths were evaluated before the claim. Even views into the
// same allocation can only name bytes outside the new destination spans.
static sk_string sk_fill_run(sk_text_run *p, const sk_string *parts, size_t count, size_t keep) {
    char *out = p->data + p->begin;
    for (size_t i = 0; i < count; ++i) {
        if (i != keep && parts[i].length) memcpy(out, parts[i].data, parts[i].length);
        out += parts[i].length;
    }
    sk_string result = {p->data + p->begin, p->end - p->begin, {&p->header}};
    return result;
}

// A final header, checksum, terminator or short record need not copy a
// large folded result. Try the ends only after all original length checks.
static sk_string sk_reuse_parts(const sk_string *parts, size_t count, size_t length) {
    size_t left = 0;
    for (size_t i = 0; i < count; ++i) {
        size_t next = left + parts[i].length;
        if (parts[i].length >= 4096) {
            sk_text_run *p = sk_claim_run(parts[i], left, length - next, NULL);
            if (p) return sk_fill_run(p, parts, count, i);
        }
        left = next;
    }
    return SK_LITERAL("");
}
#endif

static sk_string sk_concat(sk_string a, sk_string b) {
    if (!a.length) return b;
    if (!b.length) return a;
    size_t length = sk_concat_length(a.length, b.length);
#if defined(SK_TEXT_GROWTH) && !defined(SK_NO_TEXT_GROWTH)
    if (length >= 4096) {
        sk_string parts[2] = {a, b};
        sk_string result = sk_reuse_parts(parts, 2, length);
        if (result.owner) return result;
    }
#endif
    sk_buffer *buffer = sk_text_buffer(length);
    memcpy(buffer->data, a.data, a.length);
    memcpy(buffer->data + a.length, b.data, b.length);
    return sk_publish(buffer, length, length);
}

static int64_t sk_join_length(const sk_array *array, sk_string sep) {
    sk_array_check_element_size(array, sizeof(sk_string));
    if (!array->length) return 0;
    const sk_string *items = (const sk_string *)array->data;
    if (array->length == 1) return sk_len(items[0]);
    int64_t length = sk_mul(sk_array_len(array) - 1, sk_len(sep));
    for (size_t i = 0; i < array->length; ++i) {
        length = sk_add(length, sk_len(items[i]));
    }
    sk_check_text_size((uint64_t)length);
    return length;
}

static sk_string sk_join(const sk_array *array, sk_string sep) {
    int64_t length = sk_join_length(array, sep);
    if (!array->length) return SK_LITERAL("");
    const sk_string *items = (const sk_string *)array->data;
    if (array->length == 1) return items[0];
    sk_buffer *buffer = sk_text_buffer((uint64_t)length);
    char *dest = buffer->data;
    for (size_t i = 0; i < array->length; ++i) {
        if (i && sep.length) {
            memcpy(dest, sep.data, sep.length);
            dest += sep.length;
        }
        memcpy(dest, items[i].data, items[i].length);
        dest += items[i].length;
    }
    return sk_publish(buffer, (size_t)length, (size_t)length);
}

// The caller owns the buffer. Only strings that can escape need a heap copy.
typedef struct { char bytes[64]; } sk_number_buffer;

static sk_string sk_format_int(sk_number_buffer *buffer, int64_t value) {
    char *end = buffer->bytes + sizeof(buffer->bytes), *p = end;
    // Unsigned magnitude also represents abs(INT64_MIN).
    uint64_t n = value < 0 ? UINT64_C(0) - (uint64_t)value : (uint64_t)value;
    do {
        *--p = (char)('0' + n % 10);
        n /= 10;
    } while (n);
    if (value < 0) *--p = '-';
    return sk_view(p, (size_t)(end - p));
}

static sk_string sk_format_float(sk_number_buffer *buffer, double value) {
    int n = snprintf(buffer->bytes, sizeof(buffer->bytes), "%.15g", value);
    if (n < 0 || (size_t)n >= sizeof(buffer->bytes)) sk_runtime_error("number formatting failed");
    return sk_view(buffer->bytes, (size_t)n);
}

static sk_string sk_copy_text(sk_string view) {
    sk_buffer *buffer = sk_text_buffer(view.length);
    memcpy(buffer->data, view.data, view.length);
    return sk_publish(buffer, view.length, view.length);
}

// Short independent immutable values share the current heap's string
// page with the record decoder. Every range has its own trailing zero.
// Published bytes are never touched. The page cursor is a weak reference.
static sk_string sk_small_copy(sk_string view, size_t initial) {
    sk_record_page *page = (sk_record_page *)sk_gc.string_page;
    if (!page || page->header.bytes - sizeof(*page) - page->used <= view.length) {
        size_t capacity = page ? 4096 : initial;
        if (view.length >= capacity) return sk_copy_text(view);
        page = malloc(sizeof(*page) + capacity);
        if (!page) return sk_copy_text(view);
        sk_track(&page->header, SK_STRING_PAGE, sizeof(*page) + capacity);
        page->used = 0;
        sk_gc.string_page = &page->header;
    }
    char *dest = page->data + page->used;
    memcpy(dest, view.data, view.length);
    dest[view.length] = 0;
    page->used += view.length + 1;
    sk_string result = {dest, view.length, {&page->header}};
    return result;
}

static sk_string sk_str_int(int64_t value) {
    sk_number_buffer local;
    return sk_small_copy(sk_format_int(&local, value), 256);
}

static sk_string sk_str_float(double value) {
    sk_number_buffer local;
    return sk_small_copy(sk_format_float(&local, value), 256);
}

static sk_string sk_str_bool(bool value) { return value ? SK_LITERAL("true") : SK_LITERAL("false"); }
static sk_string sk_str_string(sk_string value) { return value; }
