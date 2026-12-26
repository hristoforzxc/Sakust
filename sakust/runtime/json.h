// Input strings are valid UTF-8. Delimiters and escapes are all ASCII, so
// slicing at their positions never splits a UTF-8 scalar. The parser and
// selective reader share scalar tokens and byte-accurate diagnostics.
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

// The input cursor points at a backslash. Zero signals an error because a
// Sakust string cannot contain NUL. Both reading modes report the same byte.
static uint32_t sk_json_decode(sk_string s, size_t *cursor, sk_json_Token *error) {
    size_t slash = *cursor, i = slash + 1;
#define SK_JSON_FAIL(at, message) do { *error = sk_json_bad(at, SK_LITERAL(message)); return 0; } while (0)
    if (i == s.length) SK_JSON_FAIL(slash, "invalid escape sequence");
    char c = s.data[i++];
    *cursor = i;
    switch (c) {
    case '"': case '\\': case '/': return (unsigned)c;
    case 'b': return '\b';
    case 'f': return '\f';
    case 'n': return '\n';
    case 'r': return '\r';
    case 't': return '\t';
    case 'u': break;
    default: SK_JSON_FAIL(slash, "invalid escape sequence");
    }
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
    size_t i = first;
    while (i < s.length && s.data[i] == '\\') {
        sk_json_Token error;
        uint32_t cp = sk_json_decode(s, &i, &error);
        if (!cp) { free(b); return error; }
        n += sk_encode_scalar(b->data + n, cp);
        size_t next = sk_json_run(s, i);
        if (next > i) memcpy(b->data + n, s.data + i, next - i);
        n += next - i;
        i = next;
    }
    if (i == s.length || s.data[i] != '"') {
        free(b);
        return sk_json_bad(i, i == s.length ? SK_LITERAL("unterminated string")
                                            : SK_LITERAL("unescaped control character"));
    }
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

static sk_string sk_json_quote(sk_string s) {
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
        dst = sk_json_encode_escape(dst, s.data[i]);
        size_t next = sk_json_run(s, ++i);
        if (next > i) memcpy(dst, s.data + i, next - i);
        dst += next - i;
        i = next;
    }
    *dst = '"';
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
        sk_release_object(h, false);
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

// A string value that is not a key never needs a decoded copy. Check every
// escape now, keeping only the source span. Only escaped slashes and Unicode
// escapes can have a different spelling in the compact output.
static bool sk_json_string_tail(sk_json_cursor *p, size_t i) {
    sk_string s = p->source;
    while (i < s.length && s.data[i] == '\\') {
        sk_json_Token error;
        size_t start = i;
        if (!sk_json_decode(s, &i, &error))
            return sk_json_reject(p, (size_t)error.sk_f_next, error.sk_f_error, false);
        if (s.data[start + 1] == '/' || s.data[start + 1] == 'u') p->rewrite = true;
        i = sk_json_run(s, i);
    }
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

SK_INLINE bool sk_json_scalar(sk_json_cursor *p, int c) {
    size_t i = p->at;
    sk_string s = p->source;
    if (c == '"') {
        i = sk_json_run(s, i + 1);
        if (i == s.length || s.data[i] != '"') return sk_json_string_tail(p, i);
        ++i;
    } else if (c >= '0' && c <= '9') {
        ++i;
        if (c != '0') while (sk_json_digit(s, i)) ++i;
        if (i < s.length && (s.data[i] == '.' || s.data[i] == 'e' || s.data[i] == 'E'))
            return sk_json_slow_scalar(p, c);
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
            uint32_t cp = sk_json_decode(s, &i, &error);
            if (cp < 32 || cp == '"' || cp == '\\') out = sk_json_encode_escape(out, (char)cp);
            else out += sk_encode_scalar(out, cp);
        }
    }
    return sk_publish(b, (size_t)(out - b->data), s.length);
}

static sk_json_Selection sk_json_select(sk_string s, sk_string path, bool compact) {
    sk_json_cursor p = {s, path, 0, false, false, {false, SK_LITERAL(""), 0, SK_LITERAL(""), false}};
    int c = sk_json_space(&p);
    if (sk_json_walk(&p, c, 0, 0) && sk_json_space(&p) != -1)
        sk_json_reject(&p, p.at, SK_LITERAL("trailing input"), false);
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
