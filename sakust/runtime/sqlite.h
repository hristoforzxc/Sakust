// std.sqlite: link winsqlite3.lib (Windows SDK) or -lsqlite3 (Unix).
#ifdef _WIN32
#include <winsqlite/winsqlite3.h>
#else
#include <sqlite3.h>
#endif

typedef enum { SK_SQL_WRITE, SK_SQL_READING, SK_SQL_DONE, SK_SQL_FAILED } sk_sql_state;

typedef struct sk_sqlite_command {
    int64_t id;
    sqlite3_stmt *stmt;
    sk_sql_state state;
    struct sk_sqlite_command *next;
} sk_sqlite_command;

// Never expose sqlite3* as an Int. A copied token must not start referring to
// a new connection when a previous connection is closed and its address reused.
typedef struct sk_sqlite_entry {
    int64_t id;
    sqlite3 *db;
    int64_t serial;
    sk_sqlite_command *commands;
    struct sk_sqlite_entry *next;
} sk_sqlite_entry;

// A server worker cannot import a Database from the caller. Its token space
// is local and the pool closes leftover connections at each request boundary.
static SK_LOCAL sk_sqlite_entry *sk_sqlite_all;
static SK_LOCAL int64_t sk_sqlite_serial;

static void sk_sqlite_clear_commands(sk_sqlite_entry *entry) {
    // execute resets even failed commands before returning their status.
    while (entry->commands) {
        sk_sqlite_command *item = entry->commands;
        entry->commands = item->next;
        sqlite3_finalize(item->stmt);
        free(item);
    }
}

static void sk_sqlite_shutdown(void) {
    while (sk_sqlite_all) {
        sk_sqlite_entry *entry = sk_sqlite_all;
        sk_sqlite_all = entry->next;
        sk_sqlite_clear_commands(entry);
        sqlite3_close(entry->db);
        free(entry);
    }
}

static sk_sqlite_entry **sk_sqlite_find(sk_sqlite_Database handle) {
    sk_sqlite_entry **p = &sk_sqlite_all;
    while (*p && (*p)->id != handle.sk_f_token.sk_f_id) p = &(*p)->next;
    return p;
}

static sk_sqlite_Status sk_sqlite_error(int code, const char *message) {
    // SQLite owns the original message until the next call on this database.
    // RAISE(ABORT, '') can supply an empty diagnostic despite a real error.
    if (!message || !*message) message = sqlite3_errstr(code);
    size_t n = strlen(message);
    sk_string text = sk_valid_utf8(message, n) ? sk_copy_text(sk_view(message, n)) : SK_LITERAL("SQLite error");
    sk_sqlite_Status result = {false, code & 255, text};
    return result;
}

static sk_sqlite_Status sk_sqlite_ok(void) {
    sk_sqlite_Status result = {true, 0, SK_LITERAL("")};
    return result;
}

static sk_sqlite_OpenResult sk_sqlite_connect(sk_string path, int64_t timeout, int flags, bool temporary) {
    sk_sqlite_OpenResult result = {0};
    result.sk_f_error = SK_LITERAL("");
    if ((!temporary && !path.length) || path.length > INT_MAX || timeout < 0 || timeout > INT_MAX ||
        (!(flags & SQLITE_OPEN_CREATE) && (sk_equal(path, SK_LITERAL(":memory:")) ||
                                          (path.length >= 5 && !memcmp(path.data, "file:", 5))))) {
        result.sk_f_code = SQLITE_RANGE;
        result.sk_f_error = SK_LITERAL("invalid SQLite path or busy timeout");
        return result;
    }
    bool register_shutdown = !sk_sqlite_serial;
#ifdef SK_LIBRARY
    register_shutdown = false;
    if (!sqlite3_threadsafe()) {
        result.sk_f_code = SQLITE_MISUSE;
        result.sk_f_error = SK_LITERAL("SQLite was built without thread support");
        return result;
    }
#endif
#ifdef SK_PARALLEL
    if (sk_in_worker) {
        register_shutdown = false;
        if (!sqlite3_threadsafe()) {
            result.sk_f_code = SQLITE_MISUSE;
            result.sk_f_error = SK_LITERAL("SQLite was built without thread support");
            return result;
        }
    }
#endif
    sqlite3 *db = NULL;
    // A Sakust slice need not have a terminator at its logical end.
    // Only the explicit temporary constructor can ask SQLite for an empty name.
    sk_string name = temporary ? SK_LITERAL("") : sk_copy_text(path);
    // Only this task can use the connection. Its statements and aliases
    // live in the same thread-local registry and never cross a worker join.
#ifndef SK_SQLITE_SERIALIZED
    flags |= SQLITE_OPEN_NOMUTEX;
#endif
    int rc = sqlite3_open_v2(name.data, &db, flags, NULL);
    if (rc == SQLITE_OK) rc = sqlite3_busy_timeout(db, (int)timeout);
    if (rc == SQLITE_OK) rc = sqlite3_exec(db, "PRAGMA foreign_keys = ON", NULL, NULL, NULL);
    if (rc != SQLITE_OK) {
        sk_sqlite_Status error = sk_sqlite_error(rc, db ? sqlite3_errmsg(db) : sqlite3_errstr(rc));
        result.sk_f_code = error.sk_f_code;
        result.sk_f_error = error.sk_f_error;
        sqlite3_close(db);
        return result;
    }
    if (sk_sqlite_serial == INT64_MAX || (register_shutdown && atexit(sk_sqlite_shutdown))) {
        sqlite3_close(db);
        result.sk_f_code = SQLITE_FULL;
        result.sk_f_error = SK_LITERAL("cannot register SQLite connection");
        return result;
    }
    sk_sqlite_entry *entry = malloc(sizeof(*entry));
    if (!entry) {
        sqlite3_close(db);
        sk_runtime_error("out of memory");
    }
    entry->id = ++sk_sqlite_serial;
    entry->db = db;
    entry->serial = 0;
    entry->commands = NULL;
    entry->next = sk_sqlite_all;
    sk_sqlite_all = entry;
    result.sk_f_value.sk_f_token.sk_f_id = entry->id;
    result.sk_f_ok = true;
    return result;
}

static sk_sqlite_OpenResult sk_sqlite_open_timeout(sk_string path, int64_t timeout) {
    return sk_sqlite_connect(path, timeout, SQLITE_OPEN_READWRITE | SQLITE_OPEN_CREATE, false);
}

static sk_sqlite_OpenResult sk_sqlite_open_temporary(void) {
    return sk_sqlite_connect(SK_LITERAL(""), 0, SQLITE_OPEN_READWRITE | SQLITE_OPEN_CREATE, true);
}

static sk_sqlite_OpenResult sk_sqlite_open_existing(sk_string path, int64_t timeout) {
    return sk_sqlite_connect(path, timeout, SQLITE_OPEN_READWRITE, false);
}

static sk_sqlite_OpenResult sk_sqlite_open_readonly(sk_string path, int64_t timeout) {
    return sk_sqlite_connect(path, timeout, SQLITE_OPEN_READONLY, false);
}

static bool sk_sqlite_in_transaction(sk_sqlite_Database handle) {
    sk_sqlite_entry *entry = *sk_sqlite_find(handle);
    return entry && !sqlite3_get_autocommit(entry->db);
}

static sk_sqlite_Status sk_sqlite_close(sk_sqlite_Database handle) {
    sk_sqlite_entry **slot = sk_sqlite_find(handle);
    sk_sqlite_entry *entry = *slot;
    if (!entry) return sk_sqlite_error(SQLITE_MISUSE, "closed SQLite connection");
    sk_sqlite_clear_commands(entry);
    int rc = sqlite3_close(entry->db);  // Roll back any unfinished transaction.
    if (rc != SQLITE_OK) return sk_sqlite_error(rc, sqlite3_errmsg(entry->db));
    *slot = entry->next;
    free(entry);
    return sk_sqlite_ok();
}

// Synchronous calls finish or clear all bindings before the next GC safe
// point. Only a retained cursor needs SQLite-owned copies of its inputs.
#if defined(SK_SQLITE_COPY_INPUT) || defined(SK_LIBRARY)
#define SK_SQLITE_BORROW false
#else
#define SK_SQLITE_BORROW true
#endif
// An immediate list of parameters only needs its storage classes and live
// payloads. Text and blob owners stay rooted at the call site. Neither this
// compact form nor a pointer into it survives the synchronous operation.
typedef struct {
    int type;
    union { int64_t i; double f; sk_string s; } value;
} sk_sqlite_arg;

typedef struct {
    size_t length;
    const sk_sqlite_arg *packed;
    const sk_sqlite_Value *values;
} sk_sqlite_inputs;

SK_INLINE sk_sqlite_inputs sk_sqlite_literals(const sk_sqlite_arg *args, size_t length) {
    sk_sqlite_inputs input = {length, args, NULL};
    return input;
}

SK_INLINE sk_sqlite_inputs sk_sqlite_array(const sk_array *array) {
    sk_array_check_element_size(array, sizeof(sk_sqlite_Value));
    sk_sqlite_inputs input = {array->length, NULL, (const sk_sqlite_Value *)array->data};
    return input;
}

SK_INLINE sk_sqlite_arg sk_sqlite_pack(const sk_sqlite_Value *v) {
    sk_string kind = v->sk_f_kind;
    sk_sqlite_arg a;
    if (sk_equal(kind, SK_LITERAL("integer"))) { a.type = SQLITE_INTEGER; a.value.i = v->sk_f_i; }
    else if (sk_equal(kind, SK_LITERAL("text"))) { a.type = SQLITE_TEXT; a.value.s = v->sk_f_text; }
    else if (sk_equal(kind, SK_LITERAL("real"))) { a.type = SQLITE_FLOAT; a.value.f = v->sk_f_f; }
    else if (sk_equal(kind, SK_LITERAL("blob"))) { a.type = SQLITE_BLOB; a.value.s = v->sk_f_bytes; }
    else { a.type = sk_equal(kind, SK_LITERAL("null")) ? SQLITE_NULL : 0; a.value.i = 0; }
    return a;
}

SK_INLINE int sk_sqlite_bind(sqlite3_stmt *stmt, int index, const sk_sqlite_arg *arg, bool borrow) {
    if (arg->type == SQLITE_INTEGER) return sqlite3_bind_int64(stmt, index, arg->value.i);
    if (arg->type == SQLITE_FLOAT) {
        if (!isfinite(arg->value.f)) return SQLITE_MISMATCH;  // NaN would turn into NULL.
        return sqlite3_bind_double(stmt, index, arg->value.f);
    }
    if (arg->type == SQLITE_NULL) return sqlite3_bind_null(stmt, index);
    if (arg->type == SQLITE_TEXT || arg->type == SQLITE_BLOB) {
        sk_string s = arg->value.s;
        if (s.length > INT_MAX) return SQLITE_TOOBIG;
        if (arg->type == SQLITE_TEXT)
            return sqlite3_bind_text(stmt, index, s.data, (int)s.length, borrow ? SQLITE_STATIC : SQLITE_TRANSIENT);
        return sqlite3_bind_blob(stmt, index, s.data, (int)s.length, borrow ? SQLITE_STATIC : SQLITE_TRANSIENT);
    }
    return SQLITE_MISMATCH;
}

// The caller owns *stmt even on a rejected tail or result kind.
static sk_sqlite_Status sk_sqlite_prepare(sqlite3 *db, sk_string sql, bool query, sqlite3_stmt **stmt) {
    if (!db) return sk_sqlite_error(SQLITE_MISUSE, "closed SQLite connection");
    if (sql.length > INT_MAX) return sk_sqlite_error(SQLITE_TOOBIG, "SQL is too long");
    const char *tail;
    int rc = sqlite3_prepare_v2(db, sql.data, (int)sql.length, stmt, &tail);
    if (rc != SQLITE_OK) return sk_sqlite_error(rc, sqlite3_errmsg(db));
    const char *end = sql.data + sql.length;
    while (tail < end && (*tail == ' ' || (*tail >= '\t' && *tail <= '\r'))) ++tail;
    if (!*stmt || tail != end) return sk_sqlite_error(SQLITE_MISUSE, "expected one SQL statement");
    if (query && (!sqlite3_stmt_readonly(*stmt) || !sqlite3_column_count(*stmt)))
        return sk_sqlite_error(SQLITE_MISUSE, "query requires a read-only statement with columns");
    if (!query && sqlite3_column_count(*stmt))
        return sk_sqlite_error(SQLITE_MISUSE, "exec does not accept result columns");
    return sk_sqlite_ok();
}

static sk_sqlite_Status sk_sqlite_bind_inputs(sqlite3_stmt *stmt, sk_sqlite_inputs params, bool borrow) {
    if ((size_t)sqlite3_bind_parameter_count(stmt) != params.length)
        return sk_sqlite_error(SQLITE_RANGE, "wrong SQL parameter count");
    for (size_t i = 0; i < params.length; ++i) {
        sk_sqlite_arg converted;
        const sk_sqlite_arg *arg;
        if (params.packed) arg = &params.packed[i];
        else { converted = sk_sqlite_pack(&params.values[i]); arg = &converted; }
        int rc = sk_sqlite_bind(stmt, (int)i + 1, arg, borrow);
        if (rc != SQLITE_OK) return sk_sqlite_error(rc, sqlite3_errstr(rc));
    }
    return sk_sqlite_ok();
}

static sk_sqlite_Status sk_sqlite_bind_all(sqlite3_stmt *stmt, sk_array *params, bool borrow) {
    return sk_sqlite_bind_inputs(stmt, sk_sqlite_array(params), borrow);
}

static sk_sqlite_Status sk_sqlite_run(sqlite3_stmt *stmt, sk_sqlite_inputs params) {
    sk_sqlite_Status status = sk_sqlite_bind_inputs(stmt, params, SK_SQLITE_BORROW);
    if (!status.sk_f_ok) return status;
    int rc = sqlite3_step(stmt);
    if (rc != SQLITE_DONE) return sk_sqlite_error(rc, sqlite3_errmsg(sqlite3_db_handle(stmt)));
    return status;
}

static sk_sqlite_Status sk_sqlite_exec(sk_sqlite_Database handle, sk_string sql, sk_array *params) {
    sk_sqlite_entry *entry = *sk_sqlite_find(handle);
    sqlite3 *db = entry ? entry->db : NULL;
    sqlite3_stmt *stmt = NULL;
    sk_sqlite_Status status = sk_sqlite_prepare(db, sql, false, &stmt);
    if (status.sk_f_ok) status = sk_sqlite_run(stmt, sk_sqlite_array(params));
    int rc = sqlite3_finalize(stmt);
    if (status.sk_f_ok && rc != SQLITE_OK) return sk_sqlite_error(rc, sqlite3_errmsg(db));
    return status;
}

// Reads and writes share a connection-local registry and a never-reused id.
static sk_sqlite_PrepareResult sk_sqlite_register(sk_sqlite_Database handle, sk_string sql, sk_array *bindings) {
    sk_sqlite_PrepareResult result = {0};
    sk_sqlite_entry *entry = *sk_sqlite_find(handle);
    sqlite3_stmt *stmt = NULL;
    sk_sqlite_Status status = sk_sqlite_prepare(entry ? entry->db : NULL, sql, bindings != NULL, &stmt);
    if (status.sk_f_ok && bindings) status = sk_sqlite_bind_all(stmt, bindings, false);
    if (status.sk_f_ok && entry->serial == INT64_MAX)
        status = sk_sqlite_error(SQLITE_FULL, "SQLite statement counter exhausted");
    sk_sqlite_command *item = NULL;
    if (status.sk_f_ok) {
        item = malloc(sizeof(*item));
        if (!item) status = sk_sqlite_error(SQLITE_NOMEM, "cannot register SQLite statement");
    }
    if (!status.sk_f_ok) {
        sqlite3_finalize(stmt);
    } else {
        item->id = ++entry->serial;
        item->stmt = stmt;
        item->state = bindings ? SK_SQL_READING : SK_SQL_WRITE;
        item->next = entry->commands;
        entry->commands = item;
        result.sk_f_value.sk_f_token.sk_f_database = handle;
        result.sk_f_value.sk_f_token.sk_f_id = item->id;
    }
    result.sk_f_ok = status.sk_f_ok;
    result.sk_f_code = status.sk_f_code;
    result.sk_f_error = status.sk_f_error;
    return result;
}

static sk_sqlite_PrepareResult sk_sqlite_prepare_exec(sk_sqlite_Database handle, sk_string sql) {
    return sk_sqlite_register(handle, sql, NULL);
}

static sk_sqlite_CursorResult sk_sqlite_cursor(sk_sqlite_Database handle, sk_string sql, sk_array *params) {
    sk_sqlite_PrepareResult prepared = sk_sqlite_register(handle, sql, params);
    sk_sqlite_Cursor cursor = {prepared.sk_f_value.sk_f_token};
    sk_sqlite_CursorResult result = {prepared.sk_f_ok, cursor, prepared.sk_f_code, prepared.sk_f_error};
    return result;
}

static sk_sqlite_command **sk_sqlite_lookup(sk_sqlite_StatementToken token, bool read) {
    sk_sqlite_entry *entry = *sk_sqlite_find(token.sk_f_database);
    if (!entry) return NULL;
    sk_sqlite_command **slot = &entry->commands;
    while (*slot && (*slot)->id != token.sk_f_id) slot = &(*slot)->next;
    return *slot && ((*slot)->state != SK_SQL_WRITE) == read ? slot : NULL;
}

static sk_sqlite_Status sk_sqlite_execute_args(sk_sqlite_Statement handle, sk_sqlite_inputs params) {
    sk_sqlite_command **slot = sk_sqlite_lookup(handle.sk_f_token, false);
    if (!slot) return sk_sqlite_error(SQLITE_MISUSE, "closed SQLite statement");
    sqlite3_stmt *stmt = (*slot)->stmt;
    sk_sqlite_Status status = sk_sqlite_run(stmt, params);
    // reset reports the last step error and leaves bindings in place. Always
    // clear even a partially bound row, preserving the original diagnostic.
    int rc = sqlite3_reset(stmt);
    if (status.sk_f_ok && rc != SQLITE_OK) status = sk_sqlite_error(rc, sqlite3_errmsg(sqlite3_db_handle(stmt)));
    rc = sqlite3_clear_bindings(stmt);
    if (rc != SQLITE_OK) {
        // A command that could not release borrowed values cannot be reused.
        sk_sqlite_command *dead = *slot;
        *slot = dead->next;
        sqlite3_finalize(stmt);
        free(dead);
        if (status.sk_f_ok) status = sk_sqlite_error(rc, sqlite3_errstr(rc));
    }
    return status;
}

static sk_sqlite_Status sk_sqlite_execute(sk_sqlite_Statement handle, sk_array *params) {
    return sk_sqlite_execute_args(handle, sk_sqlite_array(params));
}

static sk_sqlite_Status sk_sqlite_drop(sk_sqlite_StatementToken token, bool read) {
    sk_sqlite_command **slot = sk_sqlite_lookup(token, read);
    if (!slot) return sk_sqlite_error(SQLITE_MISUSE, read ? "closed SQLite cursor" : "closed SQLite statement");
    sk_sqlite_command *item = *slot;
    *slot = item->next;
    int rc = sqlite3_finalize(item->stmt);
    free(item);
    if (rc != SQLITE_OK) return sk_sqlite_error(rc, sqlite3_errstr(rc));
    return sk_sqlite_ok();
}

static sk_sqlite_Status sk_sqlite_finalize(sk_sqlite_Statement handle) {
    return sk_sqlite_drop(handle.sk_f_token, false);
}

static sk_sqlite_Status sk_sqlite_finish(sk_sqlite_Cursor cursor) {
    return sk_sqlite_drop(cursor.sk_f_token, true);
}

static sk_sqlite_Status sk_sqlite_restart(sk_sqlite_Cursor cursor, sk_array *params) {
    sk_sqlite_command **slot = sk_sqlite_lookup(cursor.sk_f_token, true);
    if (!slot) return sk_sqlite_error(SQLITE_MISUSE, "closed SQLite cursor");
    sk_sqlite_command *item = *slot;
    item->state = SK_SQL_FAILED;
    int rc = sqlite3_reset(item->stmt);
    int clear = sqlite3_clear_bindings(item->stmt);
    if (rc != SQLITE_OK) return sk_sqlite_error(rc, sqlite3_errstr(rc));
    if (clear != SQLITE_OK) return sk_sqlite_error(clear, sqlite3_errstr(clear));
    sk_sqlite_Status status = sk_sqlite_bind_all(item->stmt, params, false);
    if (status.sk_f_ok) item->state = SK_SQL_READING;
    else sqlite3_clear_bindings(item->stmt);
    return status;
}

static sk_array *sk_sqlite_values(void) {
    return sk_array_make(sizeof(sk_sqlite_Value), sk_sqlite_Value_trace, 0);
}

static sk_sqlite_Status sk_sqlite_row(sqlite3_stmt *stmt, sk_array *row) {
    int cols = sqlite3_column_count(stmt);
    sk_array_reserve(row, cols);
    sk_sqlite_Value *cells = (sk_sqlite_Value *)row->data;
    // SQLite column pointers are valid until the next step, reset or finalize.
    // Gather short fields only; one retained key must not pin a large blob.
    sk_string *fields[16];
    size_t count = 0, used = 0;
    for (int i = 0; i < cols; ++i) {
        sk_sqlite_Value value = {SK_LITERAL("null"), 0, 0.0, SK_LITERAL(""), SK_LITERAL("")};
        int type = sqlite3_column_type(stmt, i);
        bool deferred = false;
        if (type == SQLITE_INTEGER) {
            value.sk_f_kind = SK_LITERAL("integer");
            value.sk_f_i = sqlite3_column_int64(stmt, i);
        } else if (type == SQLITE_FLOAT) {
            value.sk_f_kind = SK_LITERAL("real");
            value.sk_f_f = sqlite3_column_double(stmt, i);
        } else if (type == SQLITE_TEXT || type == SQLITE_BLOB) {
            // Column pointers expire at step/finalize. A zero-length BLOB may
            // have a null pointer even though the SQL value is not NULL.
            const void *p = type == SQLITE_TEXT ? (const void *)sqlite3_column_text(stmt, i)
                                                : sqlite3_column_blob(stmt, i);
            if (!p && (type == SQLITE_TEXT || sqlite3_errcode(sqlite3_db_handle(stmt)) == SQLITE_NOMEM))
                return sk_sqlite_error(SQLITE_NOMEM, "cannot read SQLite value");
            size_t n = (size_t)sqlite3_column_bytes(stmt, i);
            sk_string s = sk_view(p ? p : "", n);
            if (type == SQLITE_TEXT) {
                if (!sk_valid_text(s.data, n))
                    return sk_sqlite_error(SQLITE_MISMATCH, "SQLite text must be UTF-8 without NUL");
                value.sk_f_kind = SK_LITERAL("text");
                value.sk_f_text = s;
            } else {
                value.sk_f_kind = SK_LITERAL("blob");
                value.sk_f_bytes = s;
            }
            sk_string *field = type == SQLITE_TEXT ? &value.sk_f_text : &value.sk_f_bytes;
            if (!n) *field = SK_LITERAL("");
            else if (n <= 4096 - used && count < 16) {
                used += n;
                deferred = true;
            } else *field = sk_copy_bytes(s);
        }
        cells[i] = value;
        if (deferred) fields[count++] = type == SQLITE_TEXT ? &cells[i].sk_f_text : &cells[i].sk_f_bytes;
    }
    if (count) {
        sk_buffer *block = sk_text_buffer(used);
        size_t pos = 0;
        for (size_t j = 0; j < count; ++j) {
            sk_string *field = fields[j];
            memcpy(block->data + pos, field->data, field->length);
            field->data = block->data + pos;
            field->owner = &block->header;
            pos += field->length;
        }
        sk_publish(block, used, used);
    }
    row->length = (size_t)cols;
    return sk_sqlite_ok();
}

// Compare without retaining SQLite column pointers or copying the row.
// Byte equality with a Sakust string already proves well-formed UTF-8.
// Dispatch once per row. A dynamic Value only needs its tag checked against
// the actual storage class. Avoid decoding all possible tags into a union.
SK_INLINE sk_sqlite_Status sk_sqlite_match(sqlite3_stmt *stmt, int cols, const sk_sqlite_arg *args,
                                           const sk_sqlite_Value *values, bool *equal) {
    for (int i = 0; i < cols; ++i) {
        int type = sqlite3_column_type(stmt, i);
        if (args && type != args[i].type) return sk_sqlite_ok();
        if (type == SQLITE_INTEGER) {
            if (values && !sk_equal(values[i].sk_f_kind, SK_LITERAL("integer"))) return sk_sqlite_ok();
            int64_t expected = args ? args[i].value.i : values[i].sk_f_i;
            if (sqlite3_column_int64(stmt, i) != expected) return sk_sqlite_ok();
        } else if (type == SQLITE_FLOAT) {
            if (values && !sk_equal(values[i].sk_f_kind, SK_LITERAL("real"))) return sk_sqlite_ok();
            double expected = args ? args[i].value.f : values[i].sk_f_f;
            if (sqlite3_column_double(stmt, i) != expected) return sk_sqlite_ok();
        } else if (type == SQLITE_NULL) {
            if (values && !sk_equal(values[i].sk_f_kind, SK_LITERAL("null"))) return sk_sqlite_ok();
        } else {
            bool text = type == SQLITE_TEXT;
            if (values && !sk_equal(values[i].sk_f_kind, text ? SK_LITERAL("text") : SK_LITERAL("blob")))
                return sk_sqlite_ok();
            const void *p = text ? (const void *)sqlite3_column_text(stmt, i) : sqlite3_column_blob(stmt, i);
            if (!p && (text || sqlite3_errcode(sqlite3_db_handle(stmt)) == SQLITE_NOMEM))
                return sk_sqlite_error(SQLITE_NOMEM, "cannot read SQLite value");
            size_t n = (size_t)sqlite3_column_bytes(stmt, i);
            sk_string s = args ? args[i].value.s : (text ? values[i].sk_f_text : values[i].sk_f_bytes);
            if (n != s.length || (n && memcmp(p, s.data, n))) return sk_sqlite_ok();
        }
    }
    *equal = true;
    return sk_sqlite_ok();
}

static sk_sqlite_Status sk_sqlite_compare_row(sqlite3_stmt *stmt, const sk_sqlite_inputs *expected, bool *equal) {
    int cols = sqlite3_column_count(stmt);
    if (expected->length != (size_t)cols) return sk_sqlite_ok();
    if (expected->packed) return sk_sqlite_match(stmt, cols, expected->packed, NULL, equal);
    return sk_sqlite_match(stmt, cols, NULL, expected->values, equal);
}

static sk_sqlite_Status sk_sqlite_advance(sk_sqlite_Cursor cursor, sk_array *values,
        const sk_sqlite_inputs *expected, bool *equal, bool *done) {
    sk_sqlite_command **slot = sk_sqlite_lookup(cursor.sk_f_token, true);
    if (!slot) return sk_sqlite_error(SQLITE_MISUSE, "closed SQLite cursor");
    sk_sqlite_command *item = *slot;
    if (item->state == SK_SQL_DONE) { *done = true; return sk_sqlite_ok(); }
    if (item->state == SK_SQL_FAILED) return sk_sqlite_error(SQLITE_MISUSE, "SQLite cursor must be restarted");
    int rc = sqlite3_step(item->stmt);
    sk_sqlite_Status status = sk_sqlite_ok();
    if (rc == SQLITE_ROW) {
        status = expected ? sk_sqlite_compare_row(item->stmt, expected, equal) : sk_sqlite_row(item->stmt, values);
        if (status.sk_f_ok) return status;
    } else if (rc == SQLITE_DONE) *done = true;
    else status = sk_sqlite_error(rc, sqlite3_errmsg(sqlite3_db_handle(item->stmt)));
    // End the read snapshot even when conversion of a column failed. Never
    // step past DONE: some SQLite builds implicitly restart at that point.
    rc = sqlite3_reset(item->stmt);
    if (status.sk_f_ok && rc != SQLITE_OK) status = sk_sqlite_error(rc, sqlite3_errstr(rc));
    sqlite3_clear_bindings(item->stmt);
    item->state = status.sk_f_ok ? SK_SQL_DONE : SK_SQL_FAILED;
    return status;
}

static sk_sqlite_Row sk_sqlite_next(sk_sqlite_Cursor cursor) {
    sk_array *values = sk_sqlite_values();
    bool done = false;
    sk_sqlite_Status status = sk_sqlite_advance(cursor, values, NULL, NULL, &done);
    if (!status.sk_f_ok) sk_array_clear(values);
    sk_sqlite_Row result = {status.sk_f_ok, done && status.sk_f_ok, values, status.sk_f_code, status.sk_f_error};
    return result;
}

static sk_sqlite_Comparison sk_sqlite_compare_next_args(sk_sqlite_Cursor cursor, sk_sqlite_inputs expected) {
    bool done = false, equal = false;
    sk_sqlite_Status status = sk_sqlite_advance(cursor, NULL, &expected, &equal, &done);
    sk_sqlite_Comparison result = {status.sk_f_ok, done && status.sk_f_ok, equal, status.sk_f_code, status.sk_f_error};
    return result;
}

static sk_sqlite_Comparison sk_sqlite_compare_next(sk_sqlite_Cursor cursor, sk_array *expected) {
    return sk_sqlite_compare_next_args(cursor, sk_sqlite_array(expected));
}

static sk_sqlite_Result sk_sqlite_query(sk_sqlite_Database handle, sk_string sql, sk_array *params,
                                        int64_t max_rows) {
    sk_sqlite_entry *entry = *sk_sqlite_find(handle);
    sqlite3 *db = entry ? entry->db : NULL;
    sqlite3_stmt *stmt = NULL;
    sk_array *rows = sk_array_make(sizeof(sk_array *), sk_trace_array, 0);
    sk_sqlite_Status status = max_rows < 0 ? sk_sqlite_error(SQLITE_RANGE, "negative row limit")
                                             : sk_sqlite_prepare(db, sql, true, &stmt);
    if (status.sk_f_ok) status = sk_sqlite_bind_all(stmt, params, SK_SQLITE_BORROW);
    while (status.sk_f_ok) {
        int rc = sqlite3_step(stmt);
        if (rc == SQLITE_DONE) break;
        if (rc != SQLITE_ROW) status = sk_sqlite_error(rc, sqlite3_errmsg(db));
        else if (sk_array_len(rows) == max_rows) status = sk_sqlite_error(SQLITE_TOOBIG, "row limit exceeded");
        else {
            sk_array *row = sk_sqlite_values();
            status = sk_sqlite_row(stmt, row);
            if (status.sk_f_ok) sk_array_push(rows, &row, sizeof(row));
        }
    }
    int rc = sqlite3_finalize(stmt);
    if (status.sk_f_ok && rc != SQLITE_OK) status = sk_sqlite_error(rc, sqlite3_errmsg(db));
    if (!status.sk_f_ok) sk_array_clear(rows);
    sk_sqlite_Result result = {status.sk_f_ok, rows, status.sk_f_code, status.sk_f_error};
    return result;
}
