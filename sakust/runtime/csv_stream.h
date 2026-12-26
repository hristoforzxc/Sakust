// Find the end of a logical record without normalizing newlines inside
// quoted fields. std.csv.read_record validates the grammar and unescapes.
static sk_line_result sk_csv_stream_raw(sk_csv_stream_Source source, bool first, int64_t limit) {
    sk_line_result result = {false, SK_LITERAL(""), SK_LITERAL(""), false};
    if (limit < 0 || limit > 16777216) {
        result.sk_f_error = SK_LITERAL("expected CSV record limit in 0..16777216");
        return result;
    }
    FILE *file = stdin;
    sk_stream *e = NULL;
    bool *after_cr = &sk_stdin_after_cr;
    if (source.sk_tag == sk_csv_stream_Source_File) {
        sk_fs_entry *entry = *sk_fs_find(source.sk_data.sk_f_File.sk_f_token.sk_f_id, false);
        if (!entry) {
            result.sk_f_error = SK_LITERAL("closed file handle");
            return result;
        }
        e = &entry->stream;
        file = e->file;
        after_cr = &e->after_cr;
    }
#ifdef SK_STDIN_WINDOW
    else if (sk_stdin_stream.file) e = &sk_stdin_stream;
#endif
    if (e) {
        sk_fs_finish_cr(e);
        // On an error CSV can stop before a record or scalar boundary.
        e->checked_lines = false;
    } else sk_finish_cr(file, after_cr);
    enum { START, PLAIN, QUOTED, AFTER_QUOTE } state = START;
    size_t length = 0, capacity = 0, prefix = 0;
    sk_buffer *buffer = NULL;
#ifdef _MSC_VER
    _lock_file(file);
#define SK_CSV_GETC _fgetc_nolock
#else
#define SK_CSV_GETC fgetc
#endif
    int c;
    for (;;) {
        if (e && e->window.length) {
            c = (unsigned char)e->window.data[0];
            sk_fs_advance(e, 1);
        } else if ((c = SK_CSV_GETC(file)) == EOF) break;
        if (state != QUOTED && (c == '\r' || c == '\n')) {
            *after_cr = c == '\r';
            break;
        }
        if (length == (size_t)limit) {
            result.sk_f_error = SK_LITERAL("CSV record exceeds byte limit");
            break;
        }
        if (length == capacity) {
            capacity = capacity ? capacity * 2 : 128;
            if (capacity > (size_t)limit) capacity = (size_t)limit;
            sk_buffer *grown = sk_resize_buffer(buffer, capacity);
            if (!grown) { result.sk_f_error = SK_LITERAL("out of memory"); break; }
            buffer = grown;
        }
        buffer->data[length++] = (char)c;
        if (first && length == 3 && !memcmp(buffer->data, "\xef\xbb\xbf", 3)) {
            prefix = 3;
            state = START;
        } else if (state == QUOTED) {
            if (c == '"') state = AFTER_QUOTE;
        } else if (c == ',') state = START;
        else if ((state == START || state == AFTER_QUOTE) && c == '"') state = QUOTED;
        else state = PLAIN;
    }
#undef SK_CSV_GETC
#ifdef _MSC_VER
    _unlock_file(file);
#endif
    if (ferror(file)) result.sk_f_error = SK_LITERAL("could not read CSV record");
    if (!result.sk_f_error.length && length) {
        if (memchr(buffer->data, 0, length)) result.sk_f_error = SK_LITERAL("CSV record contains a NUL byte");
        else if (!sk_valid_utf8(buffer->data, length)) result.sk_f_error = SK_LITERAL("CSV record is not valid UTF-8");
    }
    if (!result.sk_f_error.length) {
        result.sk_f_ok = true;
        result.sk_f_done = c == EOF && length == prefix;
        if (length > prefix) {
            result.sk_f_value = sk_subview(sk_publish(buffer, length, capacity), prefix, length - prefix);
            return result;
        }
    }
    free(buffer);
    return result;
}
