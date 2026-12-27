// Literals, arguments and temporary formatting buffers have no managed owner.
// A slice keeps the original allocation alive, even at an interior address.
typedef struct {
    const char *data;
    size_t length;
    sk_header *owner;
} sk_string;

static sk_string sk_view(const char *data, size_t length) {
    if (length > (size_t)INT64_MAX) sk_runtime_error("String is too long for Int length");
    sk_string result = {data, length, NULL};
    return result;
}

#define SK_LITERAL(s) sk_view((s), sizeof(s) - 1)

static void sk_trace_string(const void *slot) {
    sk_mark(((const sk_string *)slot)->owner);
}

SK_INLINE sk_string sk_subview(sk_string text, size_t start, size_t length) {
    if (!length) return SK_LITERAL("");
    sk_string result = {text.data + start, length, text.owner};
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
#ifdef SK_FILE_OUTPUT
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

static bool sk_next_word(sk_string text, size_t *cursor, sk_string *word) {
    size_t i = *cursor;
    while (i < text.length && sk_space(text.data[i])) ++i;
    if (i == text.length) return false;
    size_t start = i;
    while (i < text.length && !sk_space(text.data[i])) ++i;
    *word = sk_subview(text, start, i - start);
    *cursor = i;
    return true;
}

static bool sk_next_line(sk_string text, size_t *cursor, sk_string *line) {
    size_t start = *cursor, i = start;
    if (start == text.length) return false;
    while (i < text.length && text.data[i] != '\r' && text.data[i] != '\n') ++i;
    *line = sk_subview(text, start, i - start);
    if (i < text.length && text.data[i++] == '\r' && i < text.length && text.data[i] == '\n') ++i;
    *cursor = i;
    return true;
}

static sk_array *sk_collect(sk_string text, bool (*next)(sk_string, size_t *, sk_string *)) {
    sk_array *items = sk_array_make(sizeof(sk_string), sk_trace_string, 0);
    sk_string item;
    size_t cursor = 0;
    while (next(text, &cursor, &item)) sk_array_push(items, &item, sizeof(item));
    return items;
}

static sk_array *sk_words(sk_string text) { return sk_collect(text, sk_next_word); }
static sk_array *sk_lines(sk_string text) { return sk_collect(text, sk_next_line); }

// sep must be nonempty; text.length denotes no match.
static size_t sk_find(sk_string text, sk_string sep, size_t cursor) {
    while (sep.length <= text.length - cursor) {
        const char *p = memchr(text.data + cursor, (unsigned char)sep.data[0],
                               text.length - cursor - sep.length + 1);
        if (!p) break;
        cursor = (size_t)(p - text.data);
        if (sep.length == 1 || !memcmp(p, sep.data, sep.length)) return cursor;
        ++cursor;
    }
    return text.length;
}

static sk_array *sk_split(sk_string text, sk_string sep) {
    if (!sep.length) sk_runtime_error("split: empty separator");
    sk_array *fields = sk_array_make(sizeof(sk_string), sk_trace_string, 0);
    size_t start = 0, match;
    while ((match = sk_find(text, sep, start)) != text.length) {
        sk_string field = sk_subview(text, start, match - start);
        sk_array_push(fields, &field, sizeof(field));
        start = match + sep.length;
    }
    sk_string last = sk_subview(text, start, text.length - start);
    sk_array_push(fields, &last, sizeof(last));
    return fields;
}

static sk_buffer *sk_text_buffer(uint64_t length) {
    if (length >= SIZE_MAX - sizeof(sk_buffer) || length > INT64_MAX) sk_runtime_error("String is too long");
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

static sk_string sk_replace(sk_string text, sk_string old, sk_string replacement) {
    if (!old.length) sk_runtime_error("replace: empty pattern");
    if (sk_equal(old, replacement)) return text;
    size_t first = sk_find(text, old, 0);
    if (first == text.length) return text;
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

static sk_string sk_concat(sk_string a, sk_string b) {
    if (!a.length) return b;
    if (!b.length) return a;
    size_t length = sk_concat_length(a.length, b.length);
    sk_buffer *buffer = sk_text_buffer(length);
    memcpy(buffer->data, a.data, a.length);
    memcpy(buffer->data + a.length, b.data, b.length);
    return sk_publish(buffer, length, length);
}

static sk_string sk_join(const sk_array *array, sk_string sep) {
    sk_array_check_element_size(array, sizeof(sk_string));
    if (!array->length) return SK_LITERAL("");
    const sk_string *items = (const sk_string *)array->data;
    if (array->length == 1) return items[0];
    int64_t length = sk_mul(sk_array_len(array) - 1, sk_len(sep));
    for (size_t i = 0; i < array->length; ++i) {
        length = sk_add(length, sk_len(items[i]));
    }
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

static sk_string sk_str_int(int64_t value) {
    sk_number_buffer local;
    return sk_copy_text(sk_format_int(&local, value));
}

static sk_string sk_str_float(double value) {
    sk_number_buffer local;
    return sk_copy_text(sk_format_float(&local, value));
}

static sk_string sk_str_bool(bool value) { return value ? SK_LITERAL("true") : SK_LITERAL("false"); }
static sk_string sk_str_string(sk_string value) { return value; }
