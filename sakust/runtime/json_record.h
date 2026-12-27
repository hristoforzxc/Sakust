// An ordered record can be decoded directly into its typed destination.
// Every key, delimiter and token is checked. On any miss the ordinary
// document parser validates the entire input, including unknown subtrees.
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

// File readers expose short immutable slices of a large input window. Group
// their escaped fields in the unused tail of the most recent page on this
// heap. Published strings never move or change, including across workers.
// No extra roots or cached pointers survive a GC, heap swap or failed read.
typedef struct { sk_header header; size_t used; char data[]; } sk_record_page;

SK_INLINE size_t sk_record_checkpoint(sk_header *head) {
    return head && head->kind == SK_STRING_PAGE ? ((sk_record_page *)head)->used : 0;
}

SK_INLINE void sk_record_rollback(sk_header *head, size_t used) {
    sk_json_drop_temps(head);
    if (head && head->kind == SK_STRING_PAGE) ((sk_record_page *)head)->used = used;
}

static sk_json_Token sk_record_escape(sk_string s, size_t begin, size_t first) {
#ifndef SK_JSON_RECORD_NO_PAGES
    size_t bound = s.length - begin;
    if (bound < 1024 && s.owner && s.owner->kind == SK_TEXT && s.owner->bytes >= 16384) {
        sk_header *head = sk_gc.objects;
        sk_record_page *page = head && head->kind == SK_STRING_PAGE ? (sk_record_page *)head : NULL;
        size_t capacity = page ? head->bytes - sizeof(*page) : 0;
        size_t room = page ? capacity - page->used : 0;
        if (room <= bound) {
            // Measure only near a boundary. An isolated field costs its own
            // length, not a full page, even when nested in a new array.
            size_t need = sk_json_escape_bound(s, begin, first) + 1;
            if (room < need) {
                capacity = capacity < 2048 ? capacity * 2 : 4096;
                if (capacity < need) capacity = need;
                page = (sk_record_page *)malloc(sizeof(*page) + capacity);
                if (!page) sk_runtime_error("out of memory");
                sk_track(&page->header, SK_STRING_PAGE, sizeof(*page) + capacity);
                page->used = 0;
            }
        }
        sk_json_Token token = sk_json_unescape_into(s, begin, first, page->data + page->used);
        if (!token.sk_f_error.length) {
            page->used += token.sk_f_data.length;
            page->data[page->used++] = '\0';
            token.sk_f_data.owner = &page->header;
        }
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
