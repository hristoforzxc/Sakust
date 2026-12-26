// Bytes and String share immutable storage. Only the checker can erase that
// distinction, and the only way back to text is a checked UTF-8 conversion.
static sk_string sk_encode_utf8(sk_string text) { return text; }
static sk_string sk_copy_bytes(sk_string bytes) { return sk_copy_text(bytes); }

static sk_string sk_bytes_from(const sk_array *values) {
    sk_array_check_element_size(values, sizeof(int64_t));
    sk_buffer *buffer = sk_text_buffer(values->length);
    const int64_t *items = (const int64_t *)values->data;
    for (size_t i = 0; i < values->length; ++i) {
        if ((uint64_t)items[i] > 255) {
            free(buffer);
            sk_runtime_error("byte must be in 0..255");
        }
        ((unsigned char *)buffer->data)[i] = (unsigned char)items[i];
    }
    return sk_publish(buffer, values->length, values->length);
}

static sk_string sk_slice_bytes(sk_string bytes, int64_t start, int64_t end) {
    if (start < 0 || end < start || end > sk_len(bytes)) sk_runtime_error("Bytes slice out of bounds");
    return sk_subview(bytes, (size_t)start, (size_t)(end - start));
}

static sk_bytes_result sk_bytes_error(sk_string message) {
    sk_bytes_result result = {false, SK_LITERAL(""), message};
    return result;
}

static sk_io_result_t sk_io_error(sk_string message) {
    sk_io_result_t result = {false, SK_LITERAL(""), message};
    return result;
}

static sk_io_result_t sk_try_decode_utf8(sk_string data) {
    if (memchr(data.data, 0, data.length)) return sk_io_error(SK_LITERAL("text file contains a NUL byte"));
    if (!sk_valid_utf8(data.data, data.length)) return sk_io_error(SK_LITERAL("text file is not valid UTF-8"));
    sk_io_result_t result = {true, data, SK_LITERAL("")};
    return result;
}

static sk_string sk_expect_io(sk_io_result_t result) {
    if (!result.sk_f_ok) sk_runtime_error(result.sk_f_error.data);
    return result.sk_f_value;
}

static sk_string sk_decode_utf8(sk_string data) { return sk_expect_io(sk_try_decode_utf8(data)); }

static sk_bytes_result sk_read_stream(FILE *file) {
    size_t length = 0, capacity = 4096;
    sk_buffer *contents = sk_resize_buffer(NULL, capacity);
    if (!contents) return sk_bytes_error(SK_LITERAL("out of memory"));
    while (true) {
        if (length == capacity) {
            if (capacity > SIZE_MAX / 2 - 1) {
                free(contents);
                return sk_bytes_error(SK_LITERAL("file is too large"));
            }
            sk_buffer *next = sk_resize_buffer(contents, capacity * 2);
            if (!next) {
                free(contents);
                return sk_bytes_error(SK_LITERAL("out of memory"));
            }
            contents = next;
            capacity *= 2;
        }
        size_t count = fread(contents->data + length, 1, capacity - length, file);
        length += count;
        if (!count) break;
    }
    if (ferror(file)) {
        free(contents);
        return sk_bytes_error(SK_LITERAL("could not read file"));
    }
    sk_bytes_result result = {true, sk_publish(contents, length, capacity), SK_LITERAL("")};
    return result;
}

static sk_bytes_result sk_try_read_bytes(sk_string path) {
    FILE *file = sk_open(path, false);
    if (!file) return sk_bytes_error(SK_LITERAL("could not open file for reading"));
    sk_bytes_result result = sk_read_stream(file);
    if (fclose(file) && result.sk_f_ok) return sk_bytes_error(SK_LITERAL("could not close file after reading"));
    return result;
}

static sk_bytes_result sk_try_read_stdin_bytes(void) {
    sk_finish_cr(stdin, &sk_stdin_after_cr);
    return sk_read_stream(stdin);
}

static sk_string sk_expect_bytes(sk_bytes_result result) {
    if (!result.sk_f_ok) sk_runtime_error(result.sk_f_error.data);
    return result.sk_f_value;
}

static sk_string sk_read_bytes(sk_string path) { return sk_expect_bytes(sk_try_read_bytes(path)); }
static sk_string sk_read_stdin_bytes(void) { return sk_expect_bytes(sk_try_read_stdin_bytes()); }

static sk_io_result_t sk_as_text(sk_bytes_result input) {
    return input.sk_f_ok ? sk_try_decode_utf8(input.sk_f_value) : sk_io_error(input.sk_f_error);
}

static sk_io_result_t sk_try_read_text(sk_string path) { return sk_as_text(sk_try_read_bytes(path)); }
static sk_io_result_t sk_try_read_stdin(void) { return sk_as_text(sk_try_read_stdin_bytes()); }
static sk_string sk_read_text(sk_string path) { return sk_expect_io(sk_try_read_text(path)); }
static sk_string sk_read_stdin(void) { return sk_expect_io(sk_try_read_stdin()); }

static sk_io_result_t sk_try_write_bytes(sk_string path, sk_string contents) {
    FILE *file = sk_open(path, true);
    if (!file) return sk_io_error(SK_LITERAL("could not open file for writing"));
    size_t written = fwrite(contents.data, 1, contents.length, file);
    int status = fclose(file);
    if (written != contents.length) return sk_io_error(SK_LITERAL("could not write file"));
    if (status) return sk_io_error(SK_LITERAL("could not close file after writing"));
    sk_io_result_t result = {true, SK_LITERAL(""), SK_LITERAL("")};
    return result;
}

static sk_io_result_t sk_try_write_text(sk_string path, sk_string contents) {
    return sk_try_write_bytes(path, contents);
}
static void sk_write_bytes(sk_string path, sk_string data) { sk_expect_io(sk_try_write_bytes(path, data)); }
static void sk_write_text(sk_string path, sk_string text) { sk_write_bytes(path, text); }
static void sk_write_stdout_bytes(sk_string data) { sk_write_stdout(data); }
