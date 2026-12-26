// Do not block waiting for a second byte when a pipe delivers a bare CR.
// Each input owns a cursor shared by its line and bulk reads.
static SK_LOCAL bool sk_stdin_after_cr;

static void sk_finish_cr(FILE *stream, bool *after_cr) {
    if (!*after_cr) return;
    *after_cr = false;
    int c = fgetc(stream);
    if (c != '\n' && c != EOF) ungetc(c, stream);
}

// Take the UCRT stream lock once per record, not once per byte. Keep stdio's
// buffer so a subsequent bulk read still observes every unconsumed byte.
#ifdef _MSC_VER
#define SK_LINE_GETC _fgetc_nolock
#else
#define SK_LINE_GETC fgetc
#endif

static sk_line_result sk_read_record(FILE *stream, bool *after_cr, int64_t limit) {
    sk_line_result result = {false, SK_LITERAL(""), SK_LITERAL(""), false};
    if (limit < 0) {
        result.sk_f_error = SK_LITERAL("negative line limit");
        return result;
    }
    sk_finish_cr(stream, after_cr);
    size_t length = 0, capacity = 0;
    sk_buffer *buffer = NULL;
    int c;
    while ((c = SK_LINE_GETC(stream)) != EOF && c != '\r' && c != '\n') {
        if (length == (uint64_t)limit) {
            // Discard the rest of this record so a caller can resume on the next.
            do { c = SK_LINE_GETC(stream); } while (c != EOF && c != '\r' && c != '\n');
            *after_cr = c == '\r';
            result.sk_f_error = ferror(stream) ? SK_LITERAL("could not read input line")
                                               : SK_LITERAL("line exceeds byte limit");
            free(buffer);
            return result;
        }
        if (length == capacity) {
            if (capacity > (SIZE_MAX - 1) / 2) {
                result.sk_f_error = SK_LITERAL("input line is too long");
                free(buffer);
                return result;
            }
            capacity = capacity ? 2 * capacity : 128;
            if (capacity > (uint64_t)limit) capacity = (size_t)limit;
            sk_buffer *larger = sk_resize_buffer(buffer, capacity);
            if (!larger) {
                result.sk_f_error = SK_LITERAL("out of memory");
                free(buffer);
                return result;
            }
            buffer = larger;
        }
        buffer->data[length++] = (char)c;
    }
    *after_cr = c == '\r';
    if (c == EOF && ferror(stream)) {
        result.sk_f_error = SK_LITERAL("could not read input line");
    } else if (length && memchr(buffer->data, 0, length)) {
        result.sk_f_error = SK_LITERAL("input line contains a NUL byte");
    } else if (length && !sk_valid_utf8(buffer->data, length)) {
        result.sk_f_error = SK_LITERAL("input line is not valid UTF-8");
    } else {
        result.sk_f_ok = true;
        result.sk_f_done = c == EOF && !length;
        if (length) result.sk_f_value = sk_publish(buffer, length, capacity);
        return result;
    }
    free(buffer);
    return result;
}

#undef SK_LINE_GETC

static sk_line_result sk_read_line_from(FILE *stream, bool *after_cr, int64_t limit) {
#ifdef _MSC_VER
    _lock_file(stream);
    sk_line_result result = sk_read_record(stream, after_cr, limit);
    _unlock_file(stream);
    return result;
#else
    return sk_read_record(stream, after_cr, limit);
#endif
}

static sk_line_result sk_try_read_line_limit(int64_t limit) {
    return sk_read_line_from(stdin, &sk_stdin_after_cr, limit);
}

static sk_line_result sk_try_read_line(void) { return sk_try_read_line_limit(INT64_MAX); }
