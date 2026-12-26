// Input strings are valid UTF-8. Delimiters and escapes are all ASCII, so
// slicing at their positions never splits a UTF-8 scalar. The structural
// grammar, document traversal and pointer rules live in std/json.sak.
#if (defined(__SSE2__) || defined(_M_X64)) && !defined(SK_JSON_SCALAR)
#include <emmintrin.h>
#define SK_JSON_VECTOR 1
#endif

// First quote, backslash, unescaped control or end of input.
SK_INLINE size_t sk_json_run(sk_string s, size_t i) {
#ifdef SK_JSON_VECTOR
    const __m128i quote = _mm_set1_epi8('"'), slash = _mm_set1_epi8('\\');
    const __m128i last_control = _mm_set1_epi8(31);
    while (s.length - i >= 16) {
        __m128i v = _mm_loadu_si128((const __m128i *)(s.data + i));
        __m128i punctuation = _mm_or_si128(_mm_cmpeq_epi8(v, quote), _mm_cmpeq_epi8(v, slash));
        __m128i control = _mm_cmpeq_epi8(v, _mm_min_epu8(v, last_control));
        unsigned mask = (unsigned)_mm_movemask_epi8(_mm_or_si128(punctuation, control));
        if (mask) {
#ifdef _MSC_VER
            unsigned long bit;
            _BitScanForward(&bit, mask);
            return i + bit;
#else
            return i + (unsigned)__builtin_ctz(mask);
#endif
        }
        i += 16;
    }
#endif
    while (i < s.length) {
        unsigned c = (unsigned char)s.data[i];
        if (c == '"' || c == '\\' || c < 32) break;
        ++i;
    }
    return i;
}

static int sk_json_hex4(sk_string s, size_t at) {
    if (s.length - at < 4) return -1;
    int n = 0;
    for (size_t i = 0; i < 4; ++i) {
        unsigned c = (unsigned char)s.data[at + i];
        if (c - '0' <= 9) n = 16 * n + (int)(c - '0');
        else if ((c | 32u) - 'a' <= 5) n = 16 * n + (int)((c | 32u) - 'a') + 10;
        else return -1;
    }
    return n;
}

static sk_json_Token sk_json_bad(size_t at, sk_string error) {
    sk_json_Token token = {SK_LITERAL(""), (int64_t)at, error};
    return token;
}

// Only strings with escapes need storage. Find the closing delimiter first,
// bounding the allocation by the raw token rather than the rest of the file.
static sk_json_Token sk_json_unescape(sk_string s, size_t begin, size_t first) {
    size_t end = first;
    while (end < s.length && s.data[end] == '\\' && s.length - end >= 2)
        end = sk_json_run(s, end + 2);
    size_t capacity = end - begin;
    sk_buffer *b = sk_text_buffer(capacity);
    size_t n = first - begin;
    if (n) memcpy(b->data, s.data + begin, n);
#define SK_JSON_FAIL(at, message) do { free(b); return sk_json_bad(at, SK_LITERAL(message)); } while (0)
    size_t i = first;
    while (i < s.length && s.data[i] == '\\') {
        size_t slash = i++;
        if (i == s.length) SK_JSON_FAIL(slash, "invalid escape sequence");
        char c = s.data[i++];
        switch (c) {
        case '"': case '\\': case '/': b->data[n++] = c; break;
        case 'b': b->data[n++] = '\b'; break;
        case 'f': b->data[n++] = '\f'; break;
        case 'n': b->data[n++] = '\n'; break;
        case 'r': b->data[n++] = '\r'; break;
        case 't': b->data[n++] = '\t'; break;
        case 'u': {
            int high = sk_json_hex4(s, i);
            if (high < 0) SK_JSON_FAIL(slash, "invalid Unicode escape");
            if (!high) SK_JSON_FAIL(slash, "NUL cannot be represented in a Sakust string");
            i += 4;
            uint32_t cp = (uint32_t)high;
            if (high >= 0xd800 && high <= 0xdfff) {
                if (high >= 0xdc00 || s.length - i < 2 || s.data[i] != '\\' || s.data[i+1] != 'u')
                    SK_JSON_FAIL(slash, "unpaired UTF-16 surrogate");
                int low = sk_json_hex4(s, i + 2);
                if (low < 0xdc00 || low > 0xdfff) SK_JSON_FAIL(i, "expected low UTF-16 surrogate");
                cp = 0x10000u + ((uint32_t)(high - 0xd800) << 10) + (uint32_t)(low - 0xdc00);
                i += 6;
            }
            n += sk_encode_scalar(b->data + n, cp);
            break;
        }
        default: SK_JSON_FAIL(slash, "invalid escape sequence");
        }
        size_t next = sk_json_run(s, i);
        if (next > i) memcpy(b->data + n, s.data + i, next - i);
        n += next - i;
        i = next;
    }
    if (i == s.length) SK_JSON_FAIL(i, "unterminated string");
    if (s.data[i] != '"') SK_JSON_FAIL(i, "unescaped control character");
#undef SK_JSON_FAIL
    sk_json_Token token = {sk_publish(b, n, capacity), (int64_t)(i + 1), SK_LITERAL("")};
    return token;
}

SK_INLINE sk_json_Token sk_json_quoted(sk_string s, int64_t start) {
    if (start < 0 || (uint64_t)start >= s.length || s.data[start] != '"')
        return sk_json_bad(0, SK_LITERAL("expected a quoted string"));
    size_t begin = (size_t)start + 1, i = sk_json_run(s, begin);
    if (i == s.length) return sk_json_bad(i, SK_LITERAL("unterminated string"));
    if (s.data[i] == '\\') return sk_json_unescape(s, begin, i);
    if (s.data[i] != '"') return sk_json_bad(i, SK_LITERAL("unescaped control character"));
    sk_json_Token token = {sk_subview(s, begin, i - begin), (int64_t)(i + 1), SK_LITERAL("")};
    return token;
}

static char sk_json_escape(char c) {
    switch (c) {
    case '"': case '\\': return c;
    case '\n': return 'n';
    case '\r': return 'r';
    case '\t': return 't';
    case '\b': return 'b';
    case '\f': return 'f';
    default: return 0;
    }
}

static sk_string sk_json_quote(sk_string s) {
    static const char hex[] = "0123456789abcdef";
    size_t first = sk_json_run(s, 0);
    size_t length = sk_concat_length(s.length, 2);
    for (size_t i = first; i < s.length; i = sk_json_run(s, i + 1))
        length = sk_concat_length(length, sk_json_escape(s.data[i]) ? 1 : 5);
    sk_buffer *b = sk_text_buffer(length);
    char *dst = b->data;
    *dst++ = '"';
    if (first) memcpy(dst, s.data, first);
    dst += first;
    for (size_t i = first; i < s.length;) {
        char code = sk_json_escape(s.data[i]);
        *dst++ = '\\';
        if (code) *dst++ = code;
        else {
            unsigned c = (unsigned char)s.data[i];
            *dst++ = 'u'; *dst++ = '0'; *dst++ = '0';
            *dst++ = hex[c >> 4]; *dst++ = hex[c & 15];
        }
        size_t next = sk_json_run(s, ++i);
        if (next > i) memcpy(dst, s.data + i, next - i);
        dst += next - i;
        i = next;
    }
    *dst = '"';
    return sk_publish(b, length, length);
}
