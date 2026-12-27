// Encode SQLite rows while their column pointers are still valid. No callback,
// safe point, per-row allocation or pointer into SQLite escapes this call.
// Only metadata and the bounded byte buffer live across sqlite3_step calls.
typedef struct {
    sk_fs_Writer writer;
    size_t used;
    char data[65536];
} sk_sqlite_json_sink;

typedef struct {
    sk_string label, key;
    bool boolean;
} sk_sqlite_json_field;

static bool sk_sqlite_json_flush(sk_sqlite_json_sink *out) {
    if (!out->used) return true;
    sk_fs_Status status = sk_fs_write(out->writer, sk_view(out->data, out->used));
    out->used = 0;
    return status.sk_f_ok;
}

SK_INLINE bool sk_sqlite_json_bytes(sk_sqlite_json_sink *out, const char *data, size_t count) {
    if (count > sizeof(out->data) - out->used) {
        if (!sk_sqlite_json_flush(out)) return false;
        if (count >= sizeof(out->data)) return sk_fs_write(out->writer, sk_view(data, count)).sk_f_ok;
    }
    if (count) memcpy(out->data + out->used, data, count);
    out->used += count;
    return true;
}

// A large column does not need a second copy or a larger output buffer.
static bool sk_sqlite_json_string(sk_sqlite_json_sink *out, sk_string value) {
    if (!sk_sqlite_json_bytes(out, "\"", 1)) return false;
    size_t i = 0;
    while (i < value.length) {
        size_t end = sk_json_run(value, i);
        if (!sk_sqlite_json_bytes(out, value.data + i, end - i)) return false;
        if (end == value.length) break;
        char escape[6];
        size_t n = (size_t)(sk_json_encode_escape(escape, value.data[end]) - escape);
        if (!sk_sqlite_json_bytes(out, escape, n)) return false;
        i = end + 1;
    }
    return sk_sqlite_json_bytes(out, "\"", 1);
}

static sk_sqlite_Status sk_sqlite_json_fields(sqlite3_stmt *stmt, sk_sqlite_json_field *fields, int count,
                                               const sk_array *booleans) {
    sk_array_check_element_size(booleans, sizeof(sk_string));
    if (booleans->length > (size_t)count)
        return sk_sqlite_error(SQLITE_MISUSE, "unknown or duplicate boolean column");
    for (int i = 0; i < count; ++i) {
        const char *name = sqlite3_column_name(stmt, i);
        if (!name) return sk_sqlite_error(SQLITE_NOMEM, "cannot read column name");
        size_t n = strlen(name);
        if (!sk_valid_utf8(name, n)) return sk_sqlite_error(SQLITE_MISMATCH, "invalid UTF-8 column name");
        sk_string label = sk_view(name, n);
        for (int j = 0; j < i; ++j) {
            if (sk_equal(label, fields[j].label)) return sk_sqlite_error(SQLITE_MISUSE, "duplicate JSON key");
        }
        fields[i].label = label;
        fields[i].key = sk_json_quote(label);
        fields[i].boolean = false;
    }
    const sk_string *names = (const sk_string *)booleans->data;
    for (size_t i = 0; i < booleans->length; ++i) {
        int j = 0;
        while (j < count && !sk_equal(names[i], fields[j].label)) ++j;
        if (j == count || fields[j].boolean)
            return sk_sqlite_error(SQLITE_MISUSE, "unknown or duplicate boolean column");
        fields[j].boolean = true;
    }
    return sk_sqlite_ok();
}

static sk_sqlite_Status sk_sqlite_json_rows(sqlite3_stmt *stmt, const sk_array *booleans,
                                             sk_sqlite_json_sink *out, int64_t *rows) {
    // Prepare may be repeated automatically on the first step after a schema
    // change. Resolve aliases only once SQLite has selected the final schema.
    int rc = sqlite3_step(stmt);
    if (rc != SQLITE_ROW && rc != SQLITE_DONE) return sk_sqlite_error(rc, sqlite3_errmsg(sqlite3_db_handle(stmt)));
    int count = sqlite3_column_count(stmt);
    if (count <= 0) return sk_sqlite_error(SQLITE_MISUSE, "expected result columns");
    sk_array *metadata = sk_array_allocate(sizeof(sk_sqlite_json_field), NULL, (uint64_t)count);
    sk_sqlite_json_field *fields = (sk_sqlite_json_field *)metadata->data;
    sk_sqlite_Status status = sk_sqlite_json_fields(stmt, fields, count, booleans);
    if (!status.sk_f_ok) return status;
    while (rc == SQLITE_ROW) {
        for (int i = 0; i < count; ++i) {
            sk_sqlite_json_field field = fields[i];
            if (!sk_sqlite_json_bytes(out, i ? "," : "{", 1) ||
                    !sk_sqlite_json_bytes(out, field.key.data, field.key.length) ||
                    !sk_sqlite_json_bytes(out, ":", 1)) goto io_error;
            int kind = sqlite3_column_type(stmt, i);
            sk_number_buffer tmp;
            sk_string literal;
            if (kind == SQLITE_NULL) literal = SK_LITERAL("null");
            else if (kind == SQLITE_INTEGER) {
                int64_t n = sqlite3_column_int64(stmt, i);
                if (!field.boolean) literal = sk_format_int(&tmp, n);
                else if (n == 0 || n == 1) literal = sk_str_bool(n == 1);
                else return sk_sqlite_error(SQLITE_MISMATCH, "expected 0 or 1 for boolean column");
            } else if (field.boolean) {
                return sk_sqlite_error(SQLITE_MISMATCH, "expected integer for boolean column");
            } else if (kind == SQLITE_TEXT) {
                const char *p = (const char *)sqlite3_column_text(stmt, i);
                if (!p) return sk_sqlite_error(SQLITE_NOMEM, "cannot read SQLite text");
                size_t n = (size_t)sqlite3_column_bytes(stmt, i);
                if (memchr(p, 0, n) || !sk_valid_utf8(p, n))
                    return sk_sqlite_error(SQLITE_MISMATCH, "SQLite text must be UTF-8 without NUL");
                if (!sk_sqlite_json_string(out, sk_view(p, n))) goto io_error;
                continue;
            } else if (kind == SQLITE_FLOAT) {
                double x = sqlite3_column_double(stmt, i);
                literal = sk_json_decimal(&tmp, x);
                if (!literal.length) return sk_sqlite_error(SQLITE_MISMATCH, "non-finite or invalid JSON number");
            } else return sk_sqlite_error(SQLITE_MISMATCH, "convert BLOB columns to text before JSON export");
            if (!sk_sqlite_json_bytes(out, literal.data, literal.length)) goto io_error;
        }
        if (!sk_sqlite_json_bytes(out, "}\n", 2)) goto io_error;
        if (*rows == INT64_MAX) return sk_sqlite_error(SQLITE_TOOBIG, "too many rows");
        ++*rows;
        rc = sqlite3_step(stmt);
    }
    if (rc != SQLITE_DONE) return sk_sqlite_error(rc, sqlite3_errmsg(sqlite3_db_handle(stmt)));
    if (sk_sqlite_json_flush(out)) return sk_sqlite_ok();
io_error:
    return sk_sqlite_error(SQLITE_IOERR, "could not write temporary file");
}

static sk_sqlite_json_Result sk_sqlite_json_write_lines(sk_sqlite_Database handle, sk_string sql,
        sk_array *params, sk_array *booleans, sk_fs_Writer writer) {
    sk_fs_entry *file = *sk_fs_find(writer.sk_f_token.sk_f_id, true);
    sk_sqlite_entry *entry = *sk_sqlite_find(handle);
    sqlite3 *db = entry ? entry->db : NULL;
    int64_t rows = 0;
    sqlite3_stmt *stmt = NULL;
    sk_sqlite_Status status = !file || file->failed ? sk_sqlite_error(SQLITE_MISUSE, "closed or failed writer")
                                                   : sk_sqlite_prepare(db, sql, true, &stmt);
    if (status.sk_f_ok) status = sk_sqlite_bind_all(stmt, params, SK_SQLITE_BORROW);
    if (status.sk_f_ok) {
        sk_sqlite_json_sink out;
        out.writer = writer;
        out.used = 0;
        status = sk_sqlite_json_rows(stmt, booleans, &out, &rows);
    }
    int rc = sqlite3_finalize(stmt);
    if (status.sk_f_ok && rc != SQLITE_OK) status = sk_sqlite_error(rc, sqlite3_errmsg(db));
    if (!status.sk_f_ok && file) file->failed = true;
    sk_sqlite_json_Result result = {status.sk_f_ok, rows, status.sk_f_code, status.sk_f_error};
    return result;
}
