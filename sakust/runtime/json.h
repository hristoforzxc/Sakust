// Input strings are valid UTF-8. Delimiters and escapes are all ASCII, so
// slicing at their positions never splits a UTF-8 scalar. The parser and
// selective reader share scalar tokens and byte-accurate diagnostics.
#if (defined(__SSE2__) || defined(_M_X64)) && !defined(SK_JSON_SCALAR)
#include <emmintrin.h>
#define SK_JSON_VECTOR 1
typedef __m128i sk_json_block;
SK_INLINE sk_json_block sk_json_load16(const char *s) {
    return _mm_loadu_si128((const __m128i *)s);
}
SK_INLINE void sk_json_store16(char *s, sk_json_block v) {
    _mm_storeu_si128((__m128i *)s, v);
}
SK_INLINE unsigned sk_json_stop_mask(sk_json_block v, bool escapes) {
    __m128i stop = _mm_cmpeq_epi8(v, _mm_set1_epi8('"'));
    if (escapes) stop = _mm_or_si128(stop, _mm_cmpeq_epi8(v, _mm_set1_epi8('\\')));
    __m128i control = _mm_cmpeq_epi8(v, _mm_min_epu8(v, _mm_set1_epi8(31)));
    return (unsigned)_mm_movemask_epi8(_mm_or_si128(stop, control));
}
#elif defined(SK_TEXT_NEON) && !defined(SK_JSON_SCALAR)
#define SK_JSON_VECTOR 1
typedef uint8x16_t sk_json_block;
SK_INLINE sk_json_block sk_json_load16(const char *s) {
    return vld1q_u8((const uint8_t *)s);
}
SK_INLINE void sk_json_store16(char *s, sk_json_block v) {
    vst1q_u8((uint8_t *)s, v);
}
SK_INLINE unsigned sk_json_stop_mask(sk_json_block v, bool escapes) {
    uint8x16_t stop = vorrq_u8(vceqq_u8(v, vdupq_n_u8('"')), vcltq_u8(v, vdupq_n_u8(32)));
    if (escapes) stop = vorrq_u8(stop, vceqq_u8(v, vdupq_n_u8('\\')));
    return sk_text_bits(stop);
}
#endif

#ifdef SK_JSON_VECTOR
SK_INLINE unsigned sk_json_ctz(unsigned m) {
#ifdef _MSC_VER
    unsigned long bit;
    _BitScanForward(&bit, m);
    return (unsigned)bit;
#else
    return (unsigned)__builtin_ctz(m);
#endif
}
#endif

// First quote, backslash, unescaped control or end of input.
SK_INLINE size_t sk_json_run(sk_string s, size_t i) {
#ifdef SK_JSON_VECTOR
    while (s.length - i >= 16) {
        unsigned mask = sk_json_stop_mask(sk_json_load16(s.data + i), true);
        if (mask) return i + sk_json_ctz(mask);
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

// ASCII hex digits plus one. Every other byte maps to zero.
static const unsigned char sk_json_hex[256] = {
    ['0']=1, ['1']=2, ['2']=3, ['3']=4, ['4']=5, ['5']=6, ['6']=7, ['7']=8, ['8']=9, ['9']=10,
    ['a']=11, ['b']=12, ['c']=13, ['d']=14, ['e']=15, ['f']=16,
    ['A']=11, ['B']=12, ['C']=13, ['D']=14, ['E']=15, ['F']=16
};

SK_INLINE int sk_json_hex4(sk_string s, size_t at) {
    if (s.length - at < 4) return -1;
    const unsigned char *p = (const unsigned char *)s.data + at;
    unsigned a = sk_json_hex[p[0]] - 1u, b = sk_json_hex[p[1]] - 1u;
    unsigned c = sk_json_hex[p[2]] - 1u, d = sk_json_hex[p[3]] - 1u;
    if ((a | b | c | d) > 15) return -1;
    return (int)((a << 12) | (b << 8) | (c << 4) | d);
}

static sk_json_Token sk_json_bad(size_t at, sk_string error) {
    sk_json_Token token = {SK_LITERAL(""), (int64_t)at, error};
    return token;
}

// Index by the unsigned byte after a backslash. A zero requires the
// complete Unicode and error path, shared by all JSON consumers.
static const unsigned char sk_json_short_escape[256] = {
    ['"'] = '"', ['/'] = '/', ['\\'] = '\\', ['b'] = '\b',
    ['f'] = '\f', ['n'] = '\n', ['r'] = '\r', ['t'] = '\t'
};

SK_INLINE unsigned char sk_json_escape_byte(sk_string s, size_t i) {
    return s.length - i > 1 ? sk_json_short_escape[(unsigned char)s.data[i + 1]] : 0;
}

// The input cursor points at a backslash. Zero signals an error because a
// Sakust string cannot contain NUL. Both reading modes report the same byte.
static uint32_t sk_json_decode_long(sk_string s, size_t *cursor, sk_json_Token *error) {
    size_t slash = *cursor, i = slash + 1;
#define SK_JSON_FAIL(at, message) do { *error = sk_json_bad(at, SK_LITERAL(message)); return 0; } while (0)
    if (i == s.length) SK_JSON_FAIL(slash, "invalid escape sequence");
    if (s.data[i++] != 'u') SK_JSON_FAIL(slash, "invalid escape sequence");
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
    *cursor = i;
#undef SK_JSON_FAIL
    return cp;
}

// The next escape can overwrite speculative bytes in the unused suffix.
// Neither the vector load nor the store may cross its own region's end.
SK_INLINE size_t sk_json_copy_run(sk_string s, size_t i, char *dst, size_t room) {
#ifdef SK_JSON_VECTOR
    while (s.length - i >= 16 && room >= 16) {
        sk_json_block v = sk_json_load16(s.data + i);
        sk_json_store16(dst, v);
        unsigned mask = sk_json_stop_mask(v, true);
        if (mask) return i + sk_json_ctz(mask);
        i += 16;
        dst += 16;
        room -= 16;
    }
#else
    (void)room;
#endif
    size_t end = sk_json_run(s, i);
    if (end > i) memcpy(dst, s.data + i, end - i);
    return end;
}

// Unescaping never expands the input. The caller owns the destination until
// it has checked the closing quote and can publish the complete string.
static sk_json_Token sk_json_unescape_into(sk_string s, size_t begin, size_t first,
                                             char *dst, size_t capacity) {
    size_t n = first - begin;
    if (n) memcpy(dst, s.data + begin, n);
    size_t i = first;
    while (i < s.length && s.data[i] == '\\') {
        unsigned char byte = sk_json_escape_byte(s, i);
        if (byte) {
            dst[n++] = (char)byte;
            i += 2;
        } else {
            sk_json_Token error;
            uint32_t cp = sk_json_decode_long(s, &i, &error);
            if (!cp) return error;
            n += sk_encode_scalar(dst + n, cp);
        }
        if (i < s.length && s.data[i] == '\\') continue;
        size_t next = sk_json_copy_run(s, i, dst + n, capacity - n);
        n += next - i;
        i = next;
    }
    if (i == s.length || s.data[i] != '"') {
        return sk_json_bad(i, i == s.length ? SK_LITERAL("unterminated string")
                                            : SK_LITERAL("unescaped control character"));
    }
    sk_json_Token token = {sk_view(dst, n), (int64_t)(i + 1), SK_LITERAL("")};
    return token;
}

#ifdef SK_JSON_VECTOR
// Locate a delimiter from any position inside a string, with no pending
// escape. At a block boundary the caller resumes with the slash parity.
static size_t sk_json_string_stop(sk_string s, size_t first) {
    // A quote closes the token exactly when the preceding backslash run
    // has even length. The decoder still validates the escape spellings.
    size_t at = first;
    while (s.length - at >= 16) {
        unsigned mask = sk_json_stop_mask(sk_json_load16(s.data + at), false);
        while (mask) {
            size_t pos = at + sk_json_ctz(mask), cursor = pos;
            while (cursor > first && s.data[cursor - 1] == '\\') --cursor;
            if (!((pos - cursor) & 1)) return pos;
            mask &= mask - 1;
        }
        at += 16;
    }
    while (at < s.length) {
        if (s.data[at] == '"' || (unsigned char)s.data[at] < 32) {
            size_t cursor = at;
            while (cursor > first && s.data[cursor - 1] == '\\') --cursor;
            if (!((at - cursor) & 1)) break;
        }
        ++at;
    }
    return at;
}
#endif

// Only strings with escapes need storage. Bound the allocation by the
// raw token, even when there are many more strings in this document.
static size_t sk_json_escape_bound(sk_string s, size_t begin, size_t first) {
#ifdef SK_JSON_VECTOR
    return sk_json_string_stop(s, first) - begin;
#else
    size_t end = first;
    while (end < s.length && s.data[end] == '\\' && s.length - end >= 2)
        end = sk_json_run(s, end + 2);
    return end - begin;
#endif
}

static sk_json_Token sk_json_unescape_bounded(sk_string s, size_t begin, size_t first, size_t capacity) {
    sk_buffer *b = sk_text_buffer(capacity);
    sk_json_Token token = sk_json_unescape_into(s, begin, first, b->data, capacity);
    if (token.sk_f_error.length) free(b);
    else token.sk_f_data = sk_publish(b, token.sk_f_data.length, capacity);
    return token;
}

static sk_json_Token sk_json_unescape(sk_string s, size_t begin, size_t first) {
    return sk_json_unescape_bounded(s, begin, first, sk_json_escape_bound(s, begin, first));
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

static char *sk_json_encode_escape(char *dst, char byte) {
    static const char hex[] = "0123456789abcdef";
    char code = sk_json_escape(byte);
    *dst++ = '\\';
    if (code) *dst++ = code;
    else {
        unsigned c = (unsigned char)byte;
        *dst++ = 'u'; *dst++ = '0'; *dst++ = '0';
        *dst++ = hex[c >> 4]; *dst++ = hex[c & 15];
    }
    return dst;
}

// A quoted field borrows the current string until the final copy. Plain
// parts have first == SIZE_MAX. No pointer escapes the enclosing expression.
typedef struct {
    sk_string text;
    size_t first, length;
} sk_json_part;

SK_INLINE sk_json_part sk_json_plain_part(sk_string s) {
    sk_json_part part = {s, SIZE_MAX, s.length};
    return part;
}

SK_INLINE sk_json_part sk_json_quoted_part(sk_string s) {
    size_t first = sk_json_run(s, 0);
    size_t length = sk_concat_length(s.length, 2);
    for (size_t i = first; i < s.length; i = sk_json_run(s, i + 1))
        length = sk_concat_length(length, sk_json_escape(s.data[i]) ? 1 : 5);
    if (length >= SIZE_MAX - sizeof(sk_buffer)) sk_runtime_error("String is too long");
    sk_json_part part = {s, first, length};
    return part;
}

static char *sk_json_write_part(char *dst, sk_json_part part) {
    sk_string s = part.text;
    size_t first = part.first;
    if (first == SIZE_MAX) {
        if (s.length) memcpy(dst, s.data, s.length);
        return dst + s.length;
    }
    *dst++ = '"';
    if (first) memcpy(dst, s.data, first);
    dst += first;
    for (size_t i = first; i < s.length;) {
        dst = sk_json_encode_escape(dst, s.data[i]);
        size_t next = sk_json_run(s, ++i);
        if (next > i) memcpy(dst, s.data + i, next - i);
        dst += next - i;
        i = next;
    }
    *dst = '"';
    return dst + 1;
}

static sk_string sk_json_quote(sk_string s) {
    sk_json_part part = sk_json_quoted_part(s);
    sk_buffer *b = sk_text_buffer(part.length);
    sk_json_write_part(b->data, part);
    return sk_publish(b, part.length, part.length);
}

// Compute the aggregate size only after the separator has been evaluated,
// with exactly the checked arithmetic of join. At least two parts are present.
static sk_string sk_json_join(const sk_json_part *parts, size_t count, sk_string sep) {
    int64_t length = sk_mul((int64_t)count - 1, sk_len(sep));
    for (size_t i = 0; i < count; ++i) length = sk_add(length, (int64_t)parts[i].length);
    sk_buffer *b = sk_text_buffer((uint64_t)length);
    char *dst = b->data;
    for (size_t i = 0; i < count; ++i) {
        if (i && sep.length) {
            memcpy(dst, sep.data, sep.length);
            dst += sep.length;
        }
        dst = sk_json_write_part(dst, parts[i]);
    }
    return sk_publish(b, (size_t)length, (size_t)length);
}

// Traverse a preorder subtree twice. Between passes no managed value can
// change: there is no callback, collection point or shared writable input.
// The first pass checks the links and computes the exact byte count. The
// second writes directly to that allocation, including all keys and escapes.
typedef struct { size_t begin, end; bool object; } sk_json_frame;

SK_INLINE size_t sk_json_punctuation(char *out, size_t pos, char c) {
    if (!out) return sk_concat_length(pos, 1);
    out[pos] = c;
    return pos + 1;
}

SK_INLINE size_t sk_json_append(char *out, size_t pos, sk_string text, bool quoted) {
    if (!out) return sk_concat_length(pos, quoted ? sk_json_quoted_part(text).length : text.length);
    if (!quoted) {
        if (text.length) memcpy(out + pos, text.data, text.length);
        return pos + text.length;
    }
    sk_json_part part = {text, sk_json_run(text, 0), 0};
    return (size_t)(sk_json_write_part(out + pos, part) - out);
}

static size_t sk_json_render_pass(const sk_json_Node *nodes, size_t first, size_t limit, char *out) {
    sk_json_frame stack[64];
    size_t depth = 0, pos = 0;
    for (size_t i = first; i < limit; ++i) {
        const sk_json_Node *node = nodes + i;
        if (depth) {
            const sk_json_frame *parent = stack + depth - 1;
            if (i != parent->begin) pos = sk_json_punctuation(out, pos, ',');
            if (parent->object) {
                pos = sk_json_append(out, pos, node->sk_f_key, true);
                pos = sk_json_punctuation(out, pos, ':');
            }
        }
        bool object = sk_equal(node->sk_f_tag, SK_LITERAL("object"));
        if (object || sk_equal(node->sk_f_tag, SK_LITERAL("array"))) {
            size_t end = depth ? stack[depth - 1].end : limit;
            if (depth == 64 || node->sk_f_next <= (int64_t)i || (uint64_t)node->sk_f_next > end)
                sk_runtime_error("invalid JSON subtree");
            sk_json_frame group = {i + 1, (size_t)node->sk_f_next, object};
            stack[depth++] = group;
            pos = sk_json_punctuation(out, pos, object ? '{' : '[');
        } else {
            if (node->sk_f_next != (int64_t)(i + 1)) sk_runtime_error("invalid JSON scalar");
            pos = sk_json_append(out, pos, node->sk_f_data, sk_equal(node->sk_f_tag, SK_LITERAL("string")));
        }
        while (depth && i + 1 == stack[depth - 1].end) {
            --depth;
            pos = sk_json_punctuation(out, pos, stack[depth].object ? '}' : ']');
        }
        if (!depth) break;
    }
    return pos;
}

static sk_string sk_json_render(sk_array *tree, int64_t index) {
    sk_array_check_element_size(tree, sizeof(sk_json_Node));
    size_t first = sk_array_index(tree, index);
    const sk_json_Node *nodes = (const sk_json_Node *)tree->data;
    size_t length = sk_json_render_pass(nodes, first, tree->length, NULL);
    sk_buffer *b = sk_text_buffer(length);
    sk_json_render_pass(nodes, first, tree->length, b->data);
    return sk_publish(b, length, length);
}

// Numeric tokens preserve their spelling and need no integer or floating conversion.
SK_INLINE bool sk_json_digit(sk_string s, size_t i) {
    return i < s.length && (unsigned char)s.data[i] - (unsigned)'0' < 10;
}

static sk_json_Token sk_json_number(sk_string s, int64_t start) {
    if (start < 0 || (uint64_t)start >= s.length) return sk_json_bad(0, SK_LITERAL("expected decimal digit"));
    size_t i = (size_t)start;
    if (s.data[i] == '-') ++i;
    if (!sk_json_digit(s, i)) return sk_json_bad(i, SK_LITERAL("expected decimal digit"));
    if (s.data[i] == '0') ++i;
    else do { ++i; } while (sk_json_digit(s, i));
    if (i < s.length && s.data[i] == '.') {
        ++i;
        if (!sk_json_digit(s, i)) return sk_json_bad(i, SK_LITERAL("expected fraction digits"));
        do { ++i; } while (sk_json_digit(s, i));
    }
    if (i < s.length && (s.data[i] == 'e' || s.data[i] == 'E')) {
        ++i;
        if (i < s.length && (s.data[i] == '-' || s.data[i] == '+')) ++i;
        if (!sk_json_digit(s, i)) return sk_json_bad(i, SK_LITERAL("expected exponent digits"));
        do { ++i; } while (sk_json_digit(s, i));
    }
    sk_json_Token token = {sk_subview(s, (size_t)start, i - (size_t)start), (int64_t)i, SK_LITERAL("")};
    return token;
}

// Render a finite binary64 value with enough digits for round-tripping.
// A host library can use a comma; never change the caller's locale. Reject
// any spelling outside the JSON grammar rather than publishing invalid JSON.
static sk_string sk_json_decimal(sk_number_buffer *tmp, double x) {
    if (!sk_is_finite(x)) return SK_LITERAL("");
    int n = snprintf(tmp->bytes, sizeof(tmp->bytes), "%.17g", x);
    if (n <= 0 || (size_t)n >= sizeof(tmp->bytes) - 2) return SK_LITERAL("");
    char *comma = strchr(tmp->bytes, ',');
    if (comma) *comma = '.';
    if (!strpbrk(tmp->bytes, ".eE")) {
        tmp->bytes[n++] = '.';
        tmp->bytes[n++] = '0';
    }
    sk_string text = sk_view(tmp->bytes, (size_t)n);
    sk_json_Token token = sk_json_number(text, 0);
    return !token.sk_f_error.length && (uint64_t)token.sk_f_next == text.length ? text : SK_LITERAL("");
}

SK_INLINE sk_json_Token sk_json_literal(sk_string s, int64_t start, sk_string expected) {
    if (start < 0 || (uint64_t)start > s.length) return sk_json_bad(0, SK_LITERAL("invalid literal"));
    size_t i = (size_t)start;
    for (size_t j = 0; j < expected.length; ++j, ++i) {
        if (i == s.length || s.data[i] != expected.data[j]) return sk_json_bad(i, SK_LITERAL("invalid literal"));
    }
    sk_json_Token token = {expected, (int64_t)i, SK_LITERAL("")};
    return token;
}

// A valid document may still have a bad pointer. Keep its first pointer
// error pending until the last input byte has been checked. A later JSON
// error always wins, exactly as with parse followed by pointer.
typedef struct {
    sk_string source, path;
    size_t at;
    // Track spelling changes only until the selected value closes. Later
    // siblings must still validate but cannot change the saved decision.
    bool rewrite, selected_needs_compaction;
    sk_json_Selection result;
} sk_json_cursor;

static bool sk_json_reject(sk_json_cursor *p, size_t i, sk_string why, bool pointer) {
    p->result.sk_f_ok = false;
    p->result.sk_f_value = SK_LITERAL("");
    p->result.sk_f_offset = (int64_t)i;
    p->result.sk_f_error = why;
    p->result.sk_f_in_pointer = pointer;
    return false;
}

SK_INLINE int sk_json_space(sk_json_cursor *p) {
    while (p->at < p->source.length) {
        unsigned char c = (unsigned char)p->source.data[p->at];
        if (c != ' ' && c != '\r' && c != '\t' && c != '\n') return c;
        p->rewrite = true;
        ++p->at;
    }
    return -1;
}

typedef struct {
    sk_string key;
    size_t next;
    int64_t index;
    bool escaped;
} sk_json_step;

static bool sk_json_path_step(sk_json_cursor *p, size_t step, bool array, sk_json_step *out) {
    sk_string path = p->path;
    if (path.data[step] != '/') return sk_json_reject(p, step, SK_LITERAL("expected '/' in pointer"), true);
    size_t first = step + 1, i = first;
    out->escaped = false;
    while (i < path.length && path.data[i] != '/') {
        if (path.data[i] == '~') {
            if (i + 1 == path.length || (path.data[i + 1] != '0' && path.data[i + 1] != '1'))
                return sk_json_reject(p, i, SK_LITERAL("invalid pointer escape"), true);
            out->escaped = true;
            ++i;
        }
        ++i;
    }
    out->key = sk_subview(path, first, i - first);
    out->next = i;
    if (array) {
        // A decoded escape is either '~' or '/', neither of which is a digit.
        sk_int_result index = sk_try_parse_int(out->key);
        if (!index.sk_f_ok || !sk_json_digit(out->key, 0) || (i - first > 1 && path.data[first] == '0'))
            return sk_json_reject(p, first, SK_LITERAL("invalid pointer array index"), true);
        out->index = index.sk_f_value;
    }
    return true;
}

SK_INLINE bool sk_json_matches(const sk_json_step *step, sk_string name) {
    if (!step->escaped) return sk_equal(step->key, name);
    size_t j = 0;
    for (size_t i = 0; i < step->key.length; ++i) {
        char c = step->key.data[i];
        if (c == '~') c = step->key.data[++i] == '0' ? '~' : '/';
        if (j == name.length || name.data[j++] != c) return false;
    }
    return j == name.length;
}

// There is no GC safe point in the selector. Only decoded member names and
// their temporary indexes can be allocated between the saved head and here.
// Results always borrow the original input. Drop scratch space as soon as
// its object closes, even for many wide objects in the same large array.
SK_INLINE void sk_json_drop_temps(sk_header *head) {
    while (sk_gc.objects != head) {
        sk_header *h = sk_gc.objects;
        sk_gc.objects = h->next;
        // Record rollback also comes through here. Pages allocated since
        // its checkpoint have no published slots. Return only these pages
        // to the reader, never a temporary text buffer as a file window.
        sk_release_object(h, h->kind == SK_STRING_PAGE);
    }
}

typedef struct {
    sk_string local_keys[8];
    sk_map *index;
} sk_json_keys;

static bool sk_json_unique_large(sk_json_keys *keys, size_t count, sk_string name) {
    const bool present = true;
    if (count == 8) {
        keys->index = sk_map_make(SK_KEY_STRING, sizeof(bool), NULL);
        for (size_t i = 0; i < 8; ++i) sk_map_set(keys->index, &keys->local_keys[i], &present, sizeof(bool));
    }
    uint64_t hash = sk_key_hash(SK_KEY_STRING, &name);
    size_t slot = sk_map_slot(keys->index, &name, hash);
    if (keys->index->buckets[slot]) return false;
    sk_map_insert(keys->index, &name, hash, slot, &present, sizeof(bool));
    return true;
}

SK_INLINE bool sk_json_unique(sk_json_keys *keys, size_t count, sk_string name) {
    if (count >= 8) return sk_json_unique_large(keys, count, name);
    for (size_t i = 0; i < count; ++i) if (sk_equal(keys->local_keys[i], name)) return false;
    keys->local_keys[count] = name;
    return true;
}

SK_INLINE bool sk_json_skip_escape(sk_json_cursor *p, sk_string s, size_t *i) {
    unsigned char byte = sk_json_escape_byte(s, *i);
    if (byte) {
        if (byte == '/') p->rewrite = true;
        *i += 2;
    } else {
        sk_json_Token error;
        if (!sk_json_decode_long(s, i, &error))
            return sk_json_reject(p, (size_t)error.sk_f_next, error.sk_f_error, false);
        p->rewrite = true;
    }
    return true;
}

// An unselected string needs validation but no copy. Process all stops
// in a vector before loading the next one. An escape consumes at most 12
// bytes, so even an escape at byte 15 shifts the 32-bit mask by at most 27.
static bool sk_json_string_tail(sk_json_cursor *p, size_t i) {
    sk_string s = p->source;
#ifdef SK_JSON_VECTOR
    while (s.length - i >= 16) {
        size_t start = i;
        unsigned mask = sk_json_stop_mask(sk_json_load16(s.data + start), true);
        while (mask) {
            i = start + sk_json_ctz(mask);
            if (s.data[i] != '\\') goto stop;
            if (!sk_json_skip_escape(p, s, &i)) return false;
            mask &= ~0u << (i - start);
        }
        if (i < start + 16) i = start + 16;
    }
    i = sk_json_run(s, i);
#endif
    while (i < s.length && s.data[i] == '\\') {
        if (!sk_json_skip_escape(p, s, &i)) return false;
        i = sk_json_run(s, i);
    }
#ifdef SK_JSON_VECTOR
stop:
#endif
    if (i == s.length) return sk_json_reject(p, i, SK_LITERAL("unterminated string"), false);
    if (s.data[i] != '"') return sk_json_reject(p, i, SK_LITERAL("unescaped control character"), false);
    p->at = i + 1;
    return true;
}

static bool sk_json_walk(sk_json_cursor *p, int c, unsigned depth, size_t step);

static bool sk_json_slow_scalar(sk_json_cursor *p, int c) {
    sk_json_Token t;
    sk_string s = p->source;
    int64_t start = (int64_t)p->at;
    if (c == '-' || (c >= '0' && c <= '9')) t = sk_json_number(s, start);
    else if (c == 't') t = sk_json_literal(s, start, SK_LITERAL("true"));
    else if (c == 'f') t = sk_json_literal(s, start, SK_LITERAL("false"));
    else if (c == 'n') t = sk_json_literal(s, start, SK_LITERAL("null"));
    else return sk_json_reject(p, p->at, SK_LITERAL("expected a JSON value"), false);
    if (t.sk_f_error.length) return sk_json_reject(p, (size_t)t.sk_f_next, t.sk_f_error, false);
    p->at = (size_t)t.sk_f_next;
    return true;
}

// Called on the first digit. A leading zero ends an integer, so unexpected
// extra digits still fail the following delimiter check. A fraction or
// exponent asks the full numeric decoder to restart at the token boundary.
SK_INLINE size_t sk_json_integer_end(sk_string s, size_t at) {
    size_t end = at + 1;
    if (s.data[at] != '0') while (sk_json_digit(s, end)) ++end;
    if (end < s.length && (s.data[end] == '.' || s.data[end] == 'e' || s.data[end] == 'E')) return 0;
    return end;
}

SK_INLINE bool sk_json_scalar(sk_json_cursor *p, int c) {
    size_t i = p->at;
    sk_string s = p->source;
    if (c == '"') {
        i = sk_json_run(s, i + 1);
        if (i == s.length || s.data[i] != '"') return sk_json_string_tail(p, i);
        ++i;
    } else if (c >= '0' && c <= '9') {
        i = sk_json_integer_end(s, i);
        if (!i) return sk_json_slow_scalar(p, c);
    } else if (c == 't' && s.length - i >= 4 && !memcmp(s.data + i, "true", 4)) i += 4;
    else if (c == 'f' && s.length - i >= 5 && !memcmp(s.data + i, "false", 5)) i += 5;
    else if (c == 'n' && s.length - i >= 4 && !memcmp(s.data + i, "null", 4)) i += 4;
    else return sk_json_slow_scalar(p, c);
    p->at = i;
    return true;
}

// Within one array an object often repeats the keys of its previous sibling.
// Keep the exact source spelling (including quotes) of one validated set.
// A match proves uniqueness. A mismatch always restarts the ordinary parser
// at the opening brace, including escape normalization and error reporting.
typedef struct {
    const char *field[8];
    size_t length[8], count;
} sk_json_layout;

typedef enum { SK_JSON_OTHER, SK_JSON_MATCH, SK_JSON_ERROR } sk_json_match;

static sk_json_match sk_json_repeat(sk_json_cursor *p, const sk_json_layout *layout) {
    size_t start = p->at;
    bool rewrite = p->rewrite;
    const char *data = p->source.data;
    size_t n = p->source.length, i = start + 1;
    for (size_t j = 0; j < layout->count; ++j) {
        size_t len = layout->length[j];
        if (n - i < len) goto miss;
        const char *name = layout->field[j];
        if (len >= 4 && len <= 8) {
            // Two overlapping fixed-width comparisons, in bounds on both
            // sides and independent of endianness and alignment.
            if (memcmp(data + i, name, 4) || memcmp(data + i + len - 4, name + len - 4, 4)) goto miss;
        } else if (len < 4) {
            // At least two bytes for the opening and closing quote.
            if (data[i] != name[0] || memcmp(data + i + len - 2, name + len - 2, 2)) goto miss;
        } else if (memcmp(data + i, name, len)) goto miss;
        i += len;
        if (i >= n || data[i] != ':') goto miss;
        if (++i == n) goto miss;
        int c = (unsigned char)data[i];
        if (c == '[' || c == '{' || c <= ' ') goto miss;
        p->at = i;
        if (!sk_json_scalar(p, c)) return SK_JSON_ERROR;
        i = p->at;
        if (i == n || data[i] != (j + 1 == layout->count ? '}' : ',')) goto miss;
        ++i;
    }
    p->at = i;
    return SK_JSON_MATCH;
miss:
    p->at = start;
    p->rewrite = rewrite;
    return SK_JSON_OTHER;
}

static bool sk_json_walk_group(sk_json_cursor *p, bool object, unsigned depth, size_t step,
                               const sk_json_step *want, sk_json_layout *save) {
    // Each group is either an object with a key set or an array with a
    // cached layout. Only the active member is read.
    union { sk_json_keys keys; sk_json_layout layout; } group;
    if (!object) group.layout.count = 0;
    if (save) save->count = 0;
    const int close = object ? '}' : ']';
    ++p->at;
    int c = sk_json_space(p);
    if (c != close) {
        for (size_t count = 0;; ++count) {
            size_t target = SIZE_MAX;
            if (object) {
                if (c != '"') return sk_json_reject(p, p->at, SK_LITERAL("expected a member name"), false);
                size_t begin = p->at + 1, end = sk_json_run(p->source, begin);
                sk_string name;
                if (end < p->source.length && p->source.data[end] == '"') {
                    name = sk_subview(p->source, begin, end - begin);
                    ++end;
                } else {
                    sk_json_Token field = sk_json_quoted(p->source, (int64_t)p->at);
                    if (field.sk_f_error.length)
                        return sk_json_reject(p, (size_t)field.sk_f_next, field.sk_f_error, false);
                    name = field.sk_f_data;
                    end = (size_t)field.sk_f_next;
                    p->rewrite = true;
                }
                if (save) {
                    if (count >= 8 || name.length != end - begin - 1) {
                        save->count = 0;
                        save = NULL;
                    } else {
                        save->field[count] = p->source.data + p->at;
                        save->length[count] = end - p->at;
                        ++save->count;
                    }
                }
                if (!sk_json_unique(&group.keys, count, name))
                    return sk_json_reject(p, p->at, SK_LITERAL("duplicate member name"), false);
                if (step != SIZE_MAX && sk_json_matches(want, name)) target = want->next;
                p->at = end;
                if (sk_json_space(p) != ':') return sk_json_reject(p, p->at, SK_LITERAL("expected ':'"), false);
                ++p->at;
                c = sk_json_space(p);
            } else if (step != SIZE_MAX && count == (uint64_t)want->index) {
                target = want->next;
            }
            if (target != SIZE_MAX) step = SIZE_MAX;
            if (save && (c == '[' || c == '{')) { save->count = 0; save = NULL; }
            if (!object && target == SIZE_MAX && c == '{' && depth < 64) {
                sk_json_match match = group.layout.count ? sk_json_repeat(p, &group.layout) : SK_JSON_OTHER;
                if (match == SK_JSON_ERROR) return false;
                if (match == SK_JSON_OTHER) {
                    sk_header *head = sk_gc.objects;
                    bool ok = sk_json_walk_group(p, true, depth + 1, SIZE_MAX, NULL, &group.layout);
                    sk_json_drop_temps(head);
                    if (!ok) return false;
                }
            } else if (target == SIZE_MAX && c != '[' && c != '{') {
                if (!sk_json_scalar(p, c)) return false;
            } else if (!sk_json_walk(p, c, depth, target)) return false;
            c = sk_json_space(p);
            if (c == close) break;
            if (c != ',')
                return sk_json_reject(p, p->at, SK_LITERAL("expected comma or closing delimiter"), false);
            ++p->at;
            c = sk_json_space(p);
        }
    }
    ++p->at;
    if (step != SIZE_MAX) sk_json_reject(p, step + 1, SK_LITERAL("pointer target not found"), true);
    return true;
}

static bool sk_json_walk(sk_json_cursor *p, int c, unsigned depth, size_t step) {
    size_t start = p->at;
    bool selected = step == p->path.length;
    if (selected) p->rewrite = false;
    sk_json_step want;
    if (selected || (step != SIZE_MAX && !sk_json_path_step(p, step, c == '[', &want))) step = SIZE_MAX;
    if (c == '{' || c == '[') {
        if (depth == 64) return sk_json_reject(p, start, SK_LITERAL("maximum nesting depth is 64"), false);
        sk_header *head = sk_gc.objects;
        bool ok = sk_json_walk_group(p, c == '{', depth + 1, step, &want, NULL);
        sk_json_drop_temps(head);
        if (!ok) return false;
    } else {
        if (!sk_json_scalar(p, c)) return false;
        if (step != SIZE_MAX) sk_json_reject(p, step + 1, SK_LITERAL("pointer target not found"), true);
    }
    if (selected) {
        p->selected_needs_compaction = p->rewrite;
        p->result.sk_f_ok = true;
        p->result.sk_f_offset = (int64_t)start;
        p->result.sk_f_value = sk_subview(p->source, start, p->at - start);
    }
    return true;
}

// Input has already passed validation. Whitespace is dropped only outside
// strings. Every encoded scalar fits its original JSON spelling, so one
// buffer bounded by the selected span suffices even for nested containers.
static sk_string sk_json_compact_span(sk_string s) {
    sk_buffer *b = sk_text_buffer(s.length);
    char *out = b->data;
    size_t i = 0;
    while (i < s.length) {
        char c = s.data[i++];
        if (c == ' ' || c == '\t' || c == '\n' || c == '\r') continue;
        *out++ = c;
        if (c != '"') continue;
        for (;;) {
            size_t end = sk_json_run(s, i);
            if (end > i) memcpy(out, s.data + i, end - i);
            out += end - i;
            i = end;
            if (s.data[i] == '"') { *out++ = '"'; ++i; break; }
            sk_json_Token error;
            uint32_t cp = sk_json_escape_byte(s, i);
            if (cp) i += 2;
            else cp = sk_json_decode_long(s, &i, &error);
            if (cp < 32 || cp == '"' || cp == '\\') out = sk_json_encode_escape(out, (char)cp);
            else out += sk_encode_scalar(out, cp);
        }
    }
    return sk_publish(b, (size_t)(out - b->data), s.length);
}

#ifndef SK_JSON_NO_SHAPE
// A fixed ring of recently validated layouts. Stop speculating after a
// run of misses. This bounds extra work on unpredictable input and keeps
// all storage local to the worker, without retaining a document or tree.
#ifdef __wasi__
#define SK_JSON_LAYOUTS 2
#else
#define SK_JSON_LAYOUTS 8
#endif
typedef struct { unsigned char last, next, misses, skip; } sk_json_ring;

SK_INLINE bool sk_json_train(sk_json_ring *r) {
    if (r->skip) { --r->skip; return false; }
    if (r->misses >= SK_JSON_LAYOUTS + 2) {
        r->skip = 15;
        r->misses = 0;
        return false;
    }
    ++r->misses;
    r->last = r->next;
    r->next = (unsigned char)((r->next + 1) % SK_JSON_LAYOUTS);
    return true;
}

// A successful scalar selection fixes the path, all container delimiters
// and all object member names. Reuse that proof only when every such byte
// matches, in order. Scalar values can change type, spelling and length.
// Store no pointers into a previous input or managed heap. Each worker has
// its own bounded set of plans.
typedef struct {
    uint16_t end[97];
    uint16_t count, selected, path_length;
    char literal[1536];
} sk_json_shape;

static SK_LOCAL sk_json_shape sk_json_recent[SK_JSON_LAYOUTS];
static SK_LOCAL sk_json_ring sk_json_select_ring;

SK_INLINE bool sk_json_same(const char *a, const char *b, size_t n) {
    if (n >= 8 && n <= 16)
        return !memcmp(a, b, 8) && !memcmp(a + n - 8, b + n - 8, 8);
    if (n >= 4 && n < 8)
        return !memcmp(a, b, 4) && !memcmp(a + n - 4, b + n - 4, 4);
    if (n >= 2 && n < 4) return *a == *b && !memcmp(a + n - 2, b + n - 2, 2);
    if (n <= 1) return !n || *a == *b;
    return !memcmp(a, b, n);
}

// Learn only from a completely valid document. A quoted token followed
// by a colon (after any whitespace) is a name and remains in the literal.
// The stored fragments separate successive values and include the suffix.
static void sk_json_learn(sk_json_shape *shape, sk_string s, sk_string path, size_t chosen) {
    sk_json_cursor p = {s, path, 0, false, false, {false, SK_LITERAL(""), 0, SK_LITERAL(""), false}};
    size_t used = path.length, first = 0, count = 0, selected = SIZE_MAX;
    memcpy(shape->literal, path.data, used);
    while (p.at < s.length) {
        size_t at = p.at;
        int c = (unsigned char)s.data[at];
        if (c <= ' ' || c == ',' || c == ':' || c == '{' || c == '}' || c == '[' || c == ']') {
            ++p.at;
            continue;
        }
        if (!sk_json_scalar(&p, c)) return;
        size_t end = p.at;
        if (c == '"' && sk_json_space(&p) == ':') continue;
        if (count == 96 || at - first > sizeof(shape->literal) - used) return;
        memcpy(shape->literal + used, s.data + first, at - first);
        used += at - first;
        shape->end[count] = (uint16_t)used;
        if (at == chosen) selected = count;
        first = end;
        ++count;
    }
    if (selected == SIZE_MAX || s.length - first > sizeof(shape->literal) - used) return;
    memcpy(shape->literal + used, s.data + first, s.length - first);
    shape->end[count] = (uint16_t)(used + s.length - first);
    shape->selected = (uint16_t)selected;
    shape->path_length = (uint16_t)path.length;
    shape->count = (uint16_t)count;
}

static bool sk_json_replay(const sk_json_shape *shape, sk_json_cursor *p) {
    const char *data = p->source.data;
    size_t n = p->source.length, prev = shape->path_length;
    size_t last = shape->end[shape->count - 1];
    size_t tail = shape->end[shape->count] - last;
    p->at = 0;
    if (p->path.length != prev || !sk_json_same(p->path.data, shape->literal, prev) ||
            n < last - prev + tail + shape->count ||
            !sk_json_same(data + n - tail, shape->literal + last, tail)) return false;
    for (size_t i = 0; i < shape->count; ++i) {
        size_t end = shape->end[i], len = end - prev;
        if (len >= n - p->at || !sk_json_same(data + p->at, shape->literal + prev, len)) return false;
        prev = end;
        size_t at = p->at + len;
        p->at = at;
        p->rewrite = false;
        if (!sk_json_scalar(p, (unsigned char)data[at])) return false;
        if (i == shape->selected) {
            p->result.sk_f_offset = (int64_t)at;
            p->result.sk_f_value = sk_subview(p->source, at, p->at - at);
            p->selected_needs_compaction = p->rewrite;
        }
    }
    if (tail != n - p->at) return false;
    p->result.sk_f_error = SK_LITERAL("");
    p->result.sk_f_ok = true;
    return true;
}
#endif

static sk_json_Selection sk_json_select(sk_string s, sk_string path, bool compact) {
    sk_json_cursor p = {s, path, 0, false, false, {false, SK_LITERAL(""), 0, SK_LITERAL(""), false}};
#ifndef SK_JSON_NO_SHAPE
    sk_json_ring *ring = &sk_json_select_ring;
    if (!ring->skip && path.length && path.length <= 192 && s.length <= 65536) {
        // Several layouts may differ only in the last field. Do not scan
        // a long common prefix once per entry on an unfamiliar document.
        size_t inspected = 0;
        for (unsigned i = 0; i < SK_JSON_LAYOUTS; ++i) {
            unsigned slot = (ring->last + i) % SK_JSON_LAYOUTS;
            const sk_json_shape *shape = &sk_json_recent[slot];
            if (!shape->count) continue;
            if (sk_json_replay(shape, &p)) {
                ring->last = (unsigned char)slot;
                ring->misses = 0;
                if (compact && p.selected_needs_compaction)
                    p.result.sk_f_value = sk_json_compact_span(p.result.sk_f_value);
                return p.result;
            }
            inspected += p.at;
            if (inspected > s.length) break;
        }
        // Never reuse an error or range from an unsuccessful attempt.
        sk_json_cursor reset = {s, path, 0, false, false, {false, SK_LITERAL(""), 0, SK_LITERAL(""), false}};
        p = reset;
    }
#endif
    int c = sk_json_space(&p);
    if (sk_json_walk(&p, c, 0, 0) && sk_json_space(&p) != -1)
        sk_json_reject(&p, p.at, SK_LITERAL("trailing input"), false);
#ifndef SK_JSON_NO_SHAPE
    if (p.result.sk_f_ok && path.length && path.length <= 192 && s.length <= 65536 &&
            p.result.sk_f_value.data[0] != '{' && p.result.sk_f_value.data[0] != '[' && sk_json_train(ring)) {
        sk_json_shape *shape = &sk_json_recent[ring->last];
        shape->count = 0;
        sk_json_learn(shape, s, path, (size_t)p.result.sk_f_offset);
    }
#endif
    if (compact && p.result.sk_f_ok && p.selected_needs_compaction)
        p.result.sk_f_value = sk_json_compact_span(p.result.sk_f_value);
    return p.result;
}

static sk_json_Selection sk_json_extract(sk_string s, sk_string path) {
    return sk_json_select(s, path, false);
}

static sk_json_Selection sk_json_extract_compact(sk_string s, sk_string path) {
    return sk_json_select(s, path, true);
}

// Cache just the syntax of a small, completely checked tree. Each entry
// describes one preorder node, its key within the preceding literal and
// the index after its subtree. Values, input pointers and array addresses
// never survive a call. Keys containing escapes use the normal parser.
#ifndef SK_JSON_NO_SHAPE
typedef struct {
    uint16_t end, key, length;
    uint8_t group, next;
} sk_json_pattern;

typedef struct {
    // Match the document parser's maximum initial reservation.
    sk_json_pattern nodes[128];
    char literal[1536];
    uint16_t count, used;
    uint16_t prefix;
} sk_json_template;

static SK_LOCAL sk_json_template sk_json_previous[SK_JSON_LAYOUTS];
static SK_LOCAL sk_json_ring sk_json_tree_ring;

static void sk_json_learn_tree(sk_json_template *plan, sk_string s, sk_array *tree) {
    sk_json_cursor p = {s, SK_LITERAL(""), 0, false, false, {false, SK_LITERAL(""), 0, SK_LITERAL(""), false}};
    bool object[65] = {false};
    size_t depth = 0, used = 0;
    const sk_json_Node *nodes = (const sk_json_Node *)tree->data;
    for (size_t j = 0; j < tree->length; ++j) {
        size_t begin = p.at;
        int c = sk_json_space(&p);
        while (c == '}' || c == ']') {
            if (!depth) return;
            --depth;
            ++p.at;
            c = sk_json_space(&p);
        }
        if (c == ',') { ++p.at; c = sk_json_space(&p); }
        size_t key = 0, length = 0;
        if (object[depth]) {
            if (c != '"') return;
            key = ++p.at - begin;
            size_t end = sk_json_run(s, p.at);
            if (end == s.length || s.data[end] != '"') return;
            length = end - p.at;
            p.at = end + 1;
            if (sk_json_space(&p) != ':') return;
            ++p.at;
            c = sk_json_space(&p);
        }
        uint8_t group = 0;
        if (c == '[' || c == '{') {
            if (depth == 64) return;
            object[++depth] = c == '{';
            group = c == '{' ? 2 : 1;
            ++p.at;
        }
        size_t bytes = p.at - begin;
        if (bytes > sizeof(plan->literal) - used) return;
        memcpy(plan->literal + used, s.data + begin, bytes);
        used += bytes;
        sk_json_pattern entry = {(uint16_t)used, (uint16_t)key, (uint16_t)length, group,
                                 (uint8_t)nodes[j].sk_f_next};
        plan->nodes[j] = entry;
        if (!group && !sk_json_scalar(&p, c)) return;
    }
    if (s.length - p.at > sizeof(plan->literal) - used) return;
    memcpy(plan->literal + used, s.data + p.at, s.length - p.at);
    plan->used = (uint16_t)(used + s.length - p.at);
    plan->count = (uint16_t)tree->length;
    size_t j = 0;
    while (j + 1 < plan->count && plan->nodes[j].group) ++j;
    plan->prefix = plan->nodes[j].end;
}

// No safe point inside this call. Initialize each node before publishing
// the array; use the original scalar decoders for numbers and escapes.
static bool sk_json_build_tree(const sk_json_template *plan, sk_string s, sk_array *tree, size_t *inspected) {
    size_t at = 0, prev = 0;
    // A changed root, prefix or suffix cannot be a hit. In particular, a
    // scalar following a large object should not reserve the old tree size.
    size_t prefix = plan->prefix;
    size_t suffix = plan->used - plan->nodes[plan->count - 1].end;
    if (s.length < plan->used || !sk_json_same(s.data, plan->literal, prefix) ||
            !sk_json_same(s.data + s.length - suffix, plan->literal + plan->used - suffix, suffix)) return false;
    sk_array_reserve(tree, plan->count);
    sk_json_Node *nodes = (sk_json_Node *)tree->data;
    for (size_t j = 0; j < plan->count; ++j) {
        sk_json_pattern entry = plan->nodes[j];
        size_t len = entry.end - prev;
        if (entry.end > prefix && (len > s.length - at ||
                !sk_json_same(s.data + at, plan->literal + prev, len))) {
            goto miss;
        }
        sk_json_Node *node = nodes + j;
        node->sk_f_key = sk_subview(s, at + entry.key, entry.length);
        node->sk_f_next = entry.next;
        at += len;
        prev = entry.end;
        if (entry.group) {
            node->sk_f_tag = entry.group == 2 ? SK_LITERAL("object") : SK_LITERAL("array");
            node->sk_f_data = SK_LITERAL("");
            continue;
        }
        if (at == s.length) goto miss;
        unsigned c = (unsigned char)s.data[at];
        if (c == '"') {
            sk_json_Token value = sk_json_quoted(s, (int64_t)at);
            if (value.sk_f_error.length) goto miss;
            node->sk_f_tag = SK_LITERAL("string");
            node->sk_f_data = value.sk_f_data;
            at = (size_t)value.sk_f_next;
        } else if (c == 't' && s.length - at >= 4 && !memcmp(s.data + at, "true", 4)) {
            node->sk_f_tag = SK_LITERAL("bool");
            node->sk_f_data = SK_LITERAL("true");
            at += 4;
        } else if (c == 'f' && s.length - at >= 5 && !memcmp(s.data + at, "false", 5)) {
            node->sk_f_tag = SK_LITERAL("bool");
            node->sk_f_data = SK_LITERAL("false");
            at += 5;
        } else if (c == 'n' && s.length - at >= 4 && !memcmp(s.data + at, "null", 4)) {
            node->sk_f_tag = SK_LITERAL("null");
            node->sk_f_data = SK_LITERAL("null");
            at += 4;
        } else if (c == '-' || c - '0' <= 9) {
            size_t start = at;
            size_t end = c == '-' ? 0 : sk_json_integer_end(s, at);
            if (end) at = end;
            else {
                sk_json_Token value = sk_json_number(s, (int64_t)start);
                if (value.sk_f_error.length) goto miss;
                at = (size_t)value.sk_f_next;
            }
            node->sk_f_tag = SK_LITERAL("number");
            node->sk_f_data = sk_subview(s, start, at - start);
        } else goto miss;
    }
    if (s.length - at != suffix) goto miss;
    tree->length = plan->count;
    return true;
miss:
    *inspected += at;
    return false;
}
#endif

static bool sk_json_reuse_tree(sk_string s, sk_array *tree) {
#ifndef SK_JSON_NO_SHAPE
    sk_json_ring *ring = &sk_json_tree_ring;
    if (ring->skip || s.length > 65536) return false;
    size_t inspected = 0;
    for (unsigned i = 0; i < SK_JSON_LAYOUTS; ++i) {
        unsigned slot = (ring->last + i) % SK_JSON_LAYOUTS;
        const sk_json_template *plan = &sk_json_previous[slot];
        if (!plan->count) continue;
        sk_header *saved = sk_gc.objects;
        if (sk_json_build_tree(plan, s, tree, &inspected)) {
            ring->last = (unsigned char)slot;
            ring->misses = 0;
            return true;
        }
        // Only unpublished decoded strings were allocated during the attempt.
        sk_json_drop_temps(saved);
        if (inspected > s.length) break;
    }
#else
    (void)s; (void)tree;
#endif
    return false;
}

static void sk_json_remember_tree(sk_string s, sk_array *tree) {
#ifndef SK_JSON_NO_SHAPE
    sk_json_ring *ring = &sk_json_tree_ring;
    if (s.length <= 65536 && tree->length >= 2 && tree->length <= 128 && sk_json_train(ring)) {
        sk_json_template *plan = &sk_json_previous[ring->last];
        plan->count = 0;
        sk_json_learn_tree(plan, s, tree);
    }
#else
    (void)s; (void)tree;
#endif
}
