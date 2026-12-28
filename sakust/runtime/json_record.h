// An ordered record can be decoded directly into its typed destination.
// Every key, delimiter and token is checked. The ordinary document parser
// owns diagnostics when a speculative read fails.
SK_INLINE bool sk_record_take(sk_string input, size_t *at, sk_string bytes) {
    if (bytes.length > input.length - *at || memcmp(input.data + *at, bytes.data, bytes.length)) return false;
    *at += bytes.length;
    return true;
}

SK_INLINE void sk_record_space(sk_string s, size_t *pos) {
    while (*pos < s.length) {
        char c = s.data[*pos];
        if (c != ' ' && c != '\n' && c != '\t' && c != '\r') break;
        ++*pos;
    }
}

// A small unselected object usually has distinct, unescaped member
// names. A clear bit proves that a name is new. Any collision, escape or
// deeper nesting restarts the exact comparison from the original offset.
#ifndef SK_JSON_RECORD_NO_COMPACT
static bool sk_record_compact(sk_string s, size_t *at, unsigned depth) {
    uint64_t names[8];
    char end[8];
    unsigned level = 0;
    sk_json_cursor p = {0};
    p.source = s;
    p.at = *at;
    int c = sk_json_space(&p);
    for (;;) {
        if (c == '{' || c == '[') {
            if (level == 8 || depth + level >= 64) return false;
            names[level] = 0;
            end[level++] = c == '{' ? '}' : ']';
            ++p.at;
            c = sk_json_space(&p);
            if (c != end[level - 1]) goto item;
            --level;
            ++p.at;
        } else if (!sk_json_scalar(&p, c)) return false;
        while (level) {
            c = sk_json_space(&p);
            if (c != end[level - 1]) break;
            --level;
            ++p.at;
        }
        if (!level) {
            *at = p.at;
            return true;
        }
        if (c != ',') return false;
        ++p.at;
        c = sk_json_space(&p);
    item:
        if (end[level - 1] == '}') {
            if (c != '"') return false;
            size_t start = p.at + 1, close = sk_json_run(s, start);
            if (close == s.length || s.data[close] != '"') return false;
            // At the empty name both bytes are the enclosing quotes.
            size_t h = (close - start) * 11 + (unsigned char)s.data[start] * 3 + (unsigned char)s.data[close - 1];
            uint64_t bit = UINT64_C(1) << (h & 63);
            if (names[level - 1] & bit) return false;
            names[level - 1] |= bit;
            p.at = close + 1;
            if (sk_json_space(&p) != ':') return false;
            ++p.at;
            c = sk_json_space(&p);
        }
    }
}
#endif

// Validate an unrequested value in place. Reuse the selector's exact token,
// duplicate-name and nesting rules, with the enclosing depth still charged.
static bool sk_record_skip(sk_string s, size_t *at, unsigned depth) {
#ifndef SK_JSON_RECORD_NO_COMPACT
    if (sk_record_compact(s, at, depth)) return true;
#endif
    sk_json_cursor p = {0};
    p.source = s;
    p.at = *at;
    int c = sk_json_space(&p);
    if (!sk_json_walk(&p, c, depth, SIZE_MAX)) return false;
    *at = p.at;
    return true;
}

// Decoding may interleave strings with arrays and other allocations. A
// page belongs to one heap and is never a root. The collector clears its
// weak pointer on release, and worker/host heap swaps carry it with them.
typedef struct {
    sk_header *head;
    sk_record_page *page;
    size_t used;
} sk_record_mark;

// No collection or user code runs during a speculative read. The only
// mutation to an older object is appending bytes to this page's free tail.
SK_INLINE sk_record_mark sk_record_checkpoint(void) {
    sk_record_page *page = (sk_record_page *)sk_gc.string_page;
    sk_record_mark saved = {sk_gc.objects, page, page ? page->used : 0};
    return saved;
}

SK_INLINE void sk_record_rollback(sk_record_mark saved) {
    sk_json_drop_temps(saved.head);
    sk_gc.string_page = (sk_header *)saved.page;
    if (saved.page) saved.page->used = saved.used;
}

#ifndef SK_JSON_RECORD_NO_PAGES
// Need includes the terminator. Longer streamed tokens start on a full
// page so small changes in their lengths do not defeat reuse on refill.
static sk_record_page *sk_record_new_page(size_t capacity, size_t need) {
    sk_record_page *page = NULL;
#ifdef SK_JSON_PAGE_CACHE
    page = (sk_record_page *)sk_fs_json_page(sizeof(*page) + need);
#endif
    if (page) {
        capacity = page->header.bytes - sizeof(*page);
    } else {
        if (need > 1024 || capacity >= SK_RECORD_PAGE_MAX / 2) capacity = SK_RECORD_PAGE_MAX;
        else capacity *= 2;
        if (capacity < need) capacity = need;
        page = (sk_record_page *)malloc(sizeof(*page) + capacity);
        if (!page && capacity > need) {
            capacity = need;
            page = (sk_record_page *)malloc(sizeof(*page) + capacity);
        }
        if (!page) sk_runtime_error("out of memory");
    }
    sk_track(&page->header, SK_STRING_PAGE, sizeof(*page) + capacity);
    page->used = 0;
    sk_gc.string_page = &page->header;
    return page;
}
#endif

static sk_json_Token sk_record_escape(sk_string s, size_t begin, size_t first) {
#ifndef SK_JSON_RECORD_NO_PAGES
    if (s.owner && s.owner->kind == SK_TEXT && s.owner->bytes >= 16384) {
        sk_record_page *page = (sk_record_page *)sk_gc.string_page;
        size_t capacity = page ? page->header.bytes - sizeof(*page) : 0;
        size_t room = page ? capacity - page->used : 0;
        // Decoding cannot expand the raw bytes and a complete token ends
        // with a quote. Limit the speculative input to the space available,
        // leaving at least one byte for the trailing zero on success. A
        // split escape or missing quote never advances the page cursor.
        sk_json_Token token;
        size_t trial = room < 384 ? room : 384;
        if (first - begin < trial) {
            sk_string prefix = s;
            if (trial < s.length - begin) prefix.length = begin + trial;
            token = sk_json_unescape_into(prefix, begin, first, page->data + page->used, trial);
            if (!token.sk_f_error.length) goto publish;
            if (prefix.length == s.length) return token;
        }
        size_t need = sk_json_escape_bound(s, begin, first) + 1;
        // A speculative reader only needs a failure here. An unfinished
        // token will be retried with more input or diagnosed by the full
        // parser, without reserving a page for this partial spelling.
        if (need > s.length - begin) return sk_json_bad(s.length, SK_LITERAL("unterminated string"));
        if (need > SK_RECORD_STRING_MAX) return sk_json_unescape_bounded(s, begin, first, need - 1);
        if (room < need) page = sk_record_new_page(capacity, need);
        token = sk_json_unescape_into(s, begin, first, page->data + page->used, need);
        if (token.sk_f_error.length) return token;
    publish:
        page->used += token.sk_f_data.length;
        page->data[page->used++] = '\0';
        token.sk_f_data.owner = &page->header;
        return token;
    }
#endif
    return sk_json_unescape(s, begin, first);
}

SK_INLINE bool sk_record_string(sk_string input, size_t *at, sk_string *out) {
    if (*at == input.length || input.data[*at] != '"') return false;
    size_t begin = *at + 1, end = sk_json_run(input, begin);
    if (end == input.length) return false;
    if (input.data[end] == '"') {
        *out = sk_subview(input, begin, end - begin);
        *at = end + 1;
        return true;
    }
    if (input.data[end] != '\\') return false;
    sk_json_Token token = sk_record_escape(input, begin, end);
    if (token.sk_f_error.length) return false;
    *at = (size_t)token.sk_f_next;
    *out = token.sk_f_data;
    return true;
}

// The first few fragments fit in local slots. Beyond that, store the
// resulting bytes in a single growable backing store. The
// private byte array is a managed allocation, so a failed record needs no
// extra cleanup. It is never exposed as a writable array after publication.
typedef struct {
    sk_string items[16];
    sk_array *more;
    size_t count;
    sk_record_mark mark;
} sk_record_parts;

static void sk_record_add_part(sk_record_parts *parts, sk_string s) {
    if (!s.length) return;
    size_t limit = sizeof(parts->items) / sizeof(*parts->items);
    if (parts->count < limit) {
        parts->items[parts->count++] = s;
        return;
    }
    sk_array *out = parts->more;
    if (!out) {
        size_t need = s.length;
        for (size_t i = 0; i < limit; ++i) need = sk_concat_length(need, parts->items[i].length);
        out = parts->more = sk_array_allocate(1, NULL, need < 64 ? 64 : need + 1);
        out->length = 0;
        for (size_t i = 0; i < limit; ++i) {
            sk_string text = parts->items[i];
            memcpy(out->data + out->length, text.data, text.length);
            out->length += text.length;
        }
        parts->mark = sk_record_checkpoint();
    }
    size_t length = sk_concat_length(out->length, s.length);
    if (length >= out->capacity) {
        size_t next = out->capacity <= (SIZE_MAX - sizeof(*out)) / 2 ? out->capacity * 2 : length + 1;
        sk_array_grow(out, length < next ? next : length + 1);
    }
    memcpy(out->data + out->length, s.data, s.length);
    out->length = length;
    // A projected fragment has just one string. Once copied, all temporaries
    // since the spill, including decoded escapes, are private to this field.
    // If the last page was full, reuse the replacement for the rest of
    // this field. No bytes on a page created since mark have escaped.
    if (sk_gc.string_page != (sk_header *)parts->mark.page && sk_gc.string_page == sk_gc.objects &&
        sk_gc.objects && sk_gc.objects->next == parts->mark.head) {
        ((sk_record_page *)sk_gc.string_page)->used = 0;
        parts->mark = sk_record_checkpoint();
    } else if (sk_gc.objects != parts->mark.head || parts->mark.page) {
        sk_record_rollback(parts->mark);
    }
}

// Append directly to the private destination after a spill. Try only
// the available suffix. A token crossing its end can still be decoded
// by the ordinary reader, which grows the output after validating it.
SK_INLINE bool sk_record_part_string(sk_string s, size_t *at, sk_record_parts *parts) {
    sk_array *out = parts->more;
    if (out && *at < s.length && s.data[*at] == '"') {
        size_t begin = *at + 1, first = sk_json_run(s, begin);
        if (first == s.length) return false;
        size_t n = first - begin, room = out->capacity - out->length;
        if (n < room && s.data[first] == '"') {
            if (n == 1) out->data[out->length] = (unsigned char)s.data[begin];
            else if (n) memcpy(out->data + out->length, s.data + begin, n);
            out->length += n;
            *at = first + 1;
            return true;
        }
        if (n < room && s.data[first] == '\\') {
            sk_string span = s;
            if (room < s.length - begin) span.length = begin + room;
            sk_json_Token token = sk_json_unescape_into(span, begin, first, (char *)out->data + out->length, room);
            if (!token.sk_f_error.length) {
                out->length += token.sk_f_data.length;
                *at = (size_t)token.sk_f_next;
                return true;
            }
            if (span.length == s.length) return false;
        }
    }
    sk_string text;
    if (!sk_record_string(s, at, &text)) return false;
    sk_record_add_part(parts, text);
    return true;
}

static sk_string sk_record_join(sk_record_parts *parts, bool stream) {
    if (parts->more) {
        sk_array *out = parts->more;
        out->data[out->length] = 0;
        sk_string result = {(const char *)out->data, out->length, {&out->header}};
        return result;
    }
    if (parts->count == 0) return SK_LITERAL("");
    if (parts->count == 1) return parts->items[0];
    size_t size = 0;
    for (size_t i = 0; i < parts->count; ++i) size = sk_concat_length(size, parts->items[i].length);
    sk_record_page *page = NULL;
#ifndef SK_JSON_RECORD_NO_PAGES
    if (stream && size < SK_RECORD_STRING_MAX) {
        page = (sk_record_page *)sk_gc.string_page;
        size_t capacity = page ? page->header.bytes - sizeof(*page) : 0;
        // This direct projection reads a SK_TEXT input, so a page-backed
        // fragment can only be its own freshly decoded escape. Its bytes
        // are still private. Slide the final fragment to make room for
        // the prefix, keeping all previously published data in place.
        sk_string last = parts->items[parts->count - 1];
        if (page && last.owner == &page->header && last.length < page->used &&
                last.data == page->data + page->used - last.length - 1 &&
                size - last.length <= capacity - page->used) {
            size_t start = page->used - last.length - 1;
            char *dst = page->data + start;
            memmove(dst + size - last.length, last.data, last.length);
            for (size_t i = 0; i + 1 < parts->count; ++i) {
                sk_string item = parts->items[i];
                memcpy(dst, item.data, item.length);
                dst += item.length;
            }
            page->used = start + size + 1;
            page->data[page->used - 1] = 0;
            sk_string joined = {page->data + start, size, {&page->header}};
            return joined;
        }
        if (!page || capacity - page->used <= size) page = sk_record_new_page(capacity, size + 1);
    }
#else
    (void)stream;
#endif
    sk_buffer *buf = page ? NULL : sk_text_buffer(size);
    char *data = page ? page->data + page->used : buf->data;
    size_t pos = 0;
    for (size_t i = 0; i < parts->count; ++i) {
        sk_string item = parts->items[i];
        memcpy(data + pos, item.data, item.length);
        pos += item.length;
    }
    if (!page) return sk_publish(buf, size, size);
    data[size] = '\0';
    page->used += size + 1;
    sk_string result = {data, size, {&page->header}};
    return result;
}

SK_INLINE bool sk_record_bool(sk_string input, size_t *at, bool *out) {
    if (sk_record_take(input, at, SK_LITERAL("true"))) *out = true;
    else if (sk_record_take(input, at, SK_LITERAL("false"))) *out = false;
    else return false;
    return true;
}

SK_INLINE bool sk_record_int(sk_string input, size_t *at, int64_t *out) {
    size_t start = *at, pos = start;
    if (pos < input.length && input.data[pos] == '-') ++pos;
    if (!sk_json_digit(input, pos)) return false;
    size_t end = sk_json_integer_end(input, pos);
    if (!end) return false;
    sk_int_result n = sk_try_parse_int(sk_subview(input, start, end - start));
    if (!n.sk_f_ok) return false;
    *out = n.sk_f_value;
    *at = end;
    return true;
}

SK_INLINE bool sk_record_float(sk_string input, size_t *at, double *out) {
    sk_json_Token token = sk_json_number(input, (int64_t)*at);
    if (token.sk_f_error.length) return false;
    sk_float_result n = sk_try_parse_float(token.sk_f_data);
    if (!n.sk_f_ok) return false;
    *out = n.sk_f_value;
    *at = (size_t)token.sk_f_next;
    return true;
}

static sk_string sk_record_syntax(sk_json_Result doc) {
    sk_string pos = sk_str_int(doc.sk_f_offset);
    return sk_concat(sk_concat(SK_LITERAL("invalid JSON at byte "), pos), sk_concat(SK_LITERAL(": "), doc.sk_f_error));
}

static sk_string sk_record_element(size_t index, sk_string error) {
    sk_string pos = sk_str_int((int64_t)index);
    return sk_concat(sk_concat(SK_LITERAL("index "), pos), sk_concat(SK_LITERAL(": "), error));
}

// Walk only immediate children; parsing has already validated every link.
static size_t sk_record_member(const sk_json_Node *nodes, size_t parent, sk_string key) {
    size_t end = (size_t)nodes[parent].sk_f_next;
    for (size_t i = parent + 1; i < end; i = (size_t)nodes[i].sk_f_next)
        if (sk_equal(nodes[i].sk_f_key, key)) return i;
    return SIZE_MAX;
}

// Size and write use identical traversal. Check the remaining size on each
// append, even if a native host changes numeric formatting between passes.
typedef struct { char *data; size_t pos, capacity; } sk_record_sink;

SK_INLINE void sk_record_append(sk_record_sink *out, sk_string s, bool quoted) {
    sk_json_part part = quoted ? sk_json_quoted_part(s) : sk_json_plain_part(s);
    size_t end = sk_concat_length(out->pos, part.length);
    if (out->data) {
        if (end > out->capacity) sk_runtime_error("JSON output length changed");
        sk_json_write_part(out->data + out->pos, part);
    }
    out->pos = end;
}
