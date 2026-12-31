// Only a regular redirected file may be read ahead. A terminal or a pipe
// must be able to return one line while the writer remains open. A native
// library or a user C adapter may share stdin, so leave that cursor to stdio.
#ifdef SK_STDIN_WINDOW
static sk_stream sk_stdin_stream;
#define sk_stdin_after_cr sk_stdin_stream.after_cr
static sk_stream *sk_input_stream(void) {
    if (!sk_stdin_stream.file) {
        sk_stdin_stream.file = stdin;
        sk_stdin_stream.regular = sk_fs_regular(stdin);
    }
    return &sk_stdin_stream;
}
#else
static SK_LOCAL bool sk_stdin_after_cr;
#endif

static sk_line_result sk_try_read_line_limit(int64_t limit) {
#ifdef SK_STDIN_WINDOW
    return sk_stream_line(sk_input_stream(), limit);
#else
    return sk_read_line_from(stdin, &sk_stdin_after_cr, limit);
#endif
}

static sk_line_result sk_try_read_line(void) { return sk_try_read_line_limit(INT64_MAX); }

// Bytes and String share immutable storage. Only the checker can erase that
// distinction, and the only way back to text is a checked UTF-8 conversion.
static sk_string sk_encode_utf8(sk_string text) { return text; }
static sk_string sk_copy_bytes(sk_string bytes) { return sk_copy_text(bytes); }

// Mutable arrays and immutable byte strings must never share writable storage.
static sk_array *sk_byte_array(sk_string bytes) {
    uint64_t capacity = bytes.length;
#if defined(SK_LIBRARY) && !defined(__wasm__)
    // A native result needs a trailing NUL. Reserve it up front for a
    // subsequent take_bytes, without exposing it as an array element.
    if (capacity) ++capacity;
#endif
    sk_array *array = sk_array_allocate(sizeof(uint8_t), NULL, capacity);
    array->length = bytes.length;
    if (bytes.length) memcpy(array->data, bytes.data, bytes.length);
    return array;
}

// Validate both element ranges before forming either pointer. Empty arrays
// may have a null backing store. Length and allocated width already fit size_t.
SK_INLINE void sk_copy_range(sk_array *dest, int64_t at, const void *source, size_t length,
                             int64_t start, int64_t count, size_t width) {
    sk_array_check_element_size(dest, width);
    if (at < 0 || start < 0 || count < 0 || (uint64_t)at > dest->length || (uint64_t)start > length ||
            (uint64_t)count > dest->length - (size_t)at || (uint64_t)count > length - (size_t)start)
        sk_runtime_error("copy range out of bounds");
    if (count) memmove(dest->data + (size_t)at * width, (const unsigned char *)source + (size_t)start * width,
                       (size_t)count * width);
}

static void sk_array_copy_into(sk_array *dest, int64_t at, const sk_array *source, int64_t start, int64_t count) {
    sk_copy_range(dest, at, source->data, source->length, start, count, source->element_size);
}

static void sk_copy_bytes_into(sk_array *dest, int64_t at, sk_string source, int64_t start, int64_t count) {
    sk_copy_range(dest, at, source.data, source.length, start, count, 1);
}

static void sk_append_bytes_from(sk_array *dest, sk_string src, int64_t start, int64_t count) {
    sk_array_check_element_size(dest, 1);
    if (start < 0 || count < 0 || (uint64_t)start > src.length || (uint64_t)count > src.length - (size_t)start)
        sk_runtime_error("append range out of bounds");
    if (!count) return;
    sk_array_append_room(dest, (size_t)count);
    memcpy(dest->data + dest->length, src.data + (size_t)start, (size_t)count);
    dest->length += (size_t)count;
}

static sk_string sk_bytes_from_u8(const sk_array *values) {
    sk_array_check_element_size(values, sizeof(uint8_t));
    if (!values->length) return SK_LITERAL("");
    return sk_copy_bytes(sk_view((const char *)values->data, values->length));
}

// Move the backing store, never the public array handle. Every alias sees
// the same empty array. Only immutable views can reach the new owner.
static sk_string sk_array_take_bytes(sk_array *values) {
    sk_array_check_element_size(values, sizeof(uint8_t));
    sk_string result;
    size_t length = values->length, capacity = values->capacity;
    if (!length || (capacity - length > length && capacity - length > 4096)) {
        // A short result should not pin a large reservation indefinitely.
        result = sk_bytes_from_u8(values);
        free(values->data);
        sk_backing(&values->header, capacity, 0);
        sk_leaf_resize(capacity, 0);
    } else {
        result = sk_view((const char *)values->data, length);
        sk_array *owner = sk_array_allocate(1, NULL, 0);
        owner->header.kind = SK_BYTE_STORE;
        owner->data = values->data;
        owner->length = length;
        owner->capacity = capacity;
        result.owner = &owner->header;
        // No change to the heap total when transferring the reservation.
        owner->header.bytes += capacity;
        values->header.bytes -= capacity;
    }
    values->data = NULL;
    values->length = values->capacity = 0;
    return result;
}

#if defined(SK_LIBRARY) && !defined(__wasm__)
// bytes_from(Array<U8>) keeps the original mutable array intact. When the
// result goes straight to a native host, copy once into an independently
// releasable backing store, even if the function has deferred work to do.
static sk_string sk_lib_snapshot(const sk_array *values) {
    sk_array_check_element_size(values, sizeof(uint8_t));
    if (!values->length) return SK_LITERAL("");
    sk_array *owner = sk_byte_array(sk_view((const char *)values->data, values->length));
    sk_string result = {(const char *)owner->data, owner->length, {&owner->header}};
    return result;
}

// Called once after the exported function and all deferred actions return.
// Export only a complete detached byte store. Literals, borrowed buffers,
// ordinary strings and interior views still need their own terminated copy.
static sakust_buffer sk_lib_buffer(sk_string value) {
    size_t n = value.length;
    if (n == SIZE_MAX) sk_runtime_error("result too large");
    uint8_t *data = NULL;
    if (value.owner && (value.owner->kind == SK_ARRAY || value.owner->kind == SK_BYTE_STORE)) {
        sk_array *a = (sk_array *)value.owner;
        if ((const char *)a->data == value.data && a->length == n) {
            // On a failed resize the collector still owns the original block.
            data = a->capacity > n ? a->data : realloc(a->data, n + 1);
            if (!data) sk_runtime_error("out of memory");
            a->data = NULL;
            sk_leaf_resize(a->capacity, 0);
            // The host now owns the payload. Drop the small wrapper too if it
            // is at the head, so repeated snapshots of live state cost no GC.
            if (sk_gc.objects == &a->header) {
                sk_gc.objects = a->header.next;
                sk_gc.live -= a->header.bytes;
                free(a);
            } else {
                sk_backing(&a->header, a->capacity, 0);
                a->capacity = a->length = 0;
            }
        }
    }
    if (!data) {
        data = malloc(n + 1);
        if (!data) sk_runtime_error("out of memory");
        memcpy(data, value.data, n);
    }
    data[n] = 0;
    sakust_buffer result = {data, n};
    return result;
}
#endif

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
    if (!sk_valid_text(data.data, data.length)) {
        if (memchr(data.data, 0, data.length)) return sk_io_error(SK_LITERAL("text file contains a NUL byte"));
        return sk_io_error(SK_LITERAL("text file is not valid UTF-8"));
    }
    sk_io_result_t result = {true, data, SK_LITERAL("")};
    return result;
}

static sk_string sk_expect_io(sk_io_result_t result) {
    if (!result.sk_f_ok) sk_runtime_error(result.sk_f_error.data);
    return result.sk_f_value;
}

static sk_string sk_decode_utf8(sk_string data) { return sk_expect_io(sk_try_decode_utf8(data)); }

// A size observed on the open handle is a reservation hint, never EOF.
// Do not seek: stdin may have buffered bytes, and a pipe must keep working
// without file metadata. Browser WASI hosts need no additional imports.
#if !defined(_WIN32) && !defined(__wasi__) && defined(_POSIX_C_SOURCE) && _POSIX_C_SOURCE >= 200112L
#include <sys/stat.h>
#include <unistd.h>
#define SK_POSIX_FILE_HINT 1
#endif

static size_t sk_file_hint(FILE *file, size_t prefix) {
#ifdef _WIN32
    int fd = _fileno(file);
    if (fd < 0) return 0;
    HANDLE h = (HANDLE)_get_osfhandle(fd);
    LARGE_INTEGER size;
    if (GetFileType(h) != FILE_TYPE_DISK || !GetFileSizeEx(h, &size)) return 0;
    int64_t end = size.QuadPart, pos = file == stdin ? _ftelli64(file) : 0;
#elif defined(SK_POSIX_FILE_HINT)
    struct stat info;
    if (fstat(fileno(file), &info) || !S_ISREG(info.st_mode)) return 0;
    off_t end = info.st_size, pos = file == stdin ? ftello(file) : 0;
#else
    (void)file;
    (void)prefix;
    return 0;
#endif
#if defined(_WIN32) || defined(SK_POSIX_FILE_HINT)
    if (pos < 0 || end <= pos || (uint64_t)(end - pos) > SIZE_MAX - prefix) return 0;
    return prefix + (size_t)(end - pos);
#endif
}

// A fresh array can receive the payload directly. A text result instead
// needs a managed header and a trailing NUL in the same allocation.
static void *sk_input_resize(void *block, size_t capacity, bool array) {
    if (!array) return sk_resize_buffer((sk_buffer *)block, capacity);
    // Leave a whole number of fields for any supported integer width.
    if (capacity > SIZE_MAX - sizeof(sk_array) - 7) return NULL;
    return realloc(block, (capacity + 7) & ~(size_t)7);
}

static unsigned char *sk_input_data(void *block, bool array) {
    return array ? (unsigned char *)block : (unsigned char *)((sk_buffer *)block)->data;
}

static sk_bytes_result sk_read_stream(FILE *file, sk_string prefix, sk_array *dest) {
    size_t length = prefix.length, capacity = sk_file_hint(file, length);
    size_t initial = length > 4096 ? length : 4096;
    void *contents = capacity ? sk_input_resize(NULL, capacity, dest != NULL) : NULL;
    if (!contents) {
        capacity = initial;
        contents = sk_input_resize(NULL, capacity, dest != NULL);
        if (!contents) return sk_bytes_error(SK_LITERAL("out of memory"));
    }
    unsigned char *data = sk_input_data(contents, dest != NULL);
    if (length) memcpy(data, prefix.data, length);
    while (true) {
        if (length == capacity) {
            // Check for one more byte before growing a full buffer. This also
            // covers streams of unknown size ending exactly on a power of two.
            int byte = fgetc(file);
            if (byte == EOF) break;
            if (capacity > SIZE_MAX / 2 - 1) {
                free(contents);
                return sk_bytes_error(SK_LITERAL("file is too large"));
            }
            size_t larger = capacity < 2048 ? 4096 : capacity * 2;
            void *next = sk_input_resize(contents, larger, dest != NULL);
            if (!next) {
                free(contents);
                return sk_bytes_error(SK_LITERAL("out of memory"));
            }
            contents = next;
            capacity = larger;
            data = sk_input_data(contents, dest != NULL);
            data[length++] = (unsigned char)byte;
        }
        size_t count = fread(data + length, 1, capacity - length, file);
        length += count;
        if (!count) break;
    }
    if (ferror(file)) {
        free(contents);
        return sk_bytes_error(SK_LITERAL("could not read file"));
    }
    if (!length) {
        free(contents);
        sk_bytes_result empty = {true, SK_LITERAL(""), SK_LITERAL("")};
        return empty;
    }
    if (capacity - length > 4096 && length <= capacity - capacity / 4) {
        void *compact = sk_input_resize(contents, length, dest != NULL);
        if (compact) { contents = compact; capacity = length; }
    }
    if (dest) {
        capacity = (capacity + 7) & ~(size_t)7;
        dest->data = (unsigned char *)contents;
        dest->length = length;
        dest->capacity = capacity;
        sk_backing(&dest->header, 0, capacity);
        sk_leaf_resize(0, capacity);
        sk_bytes_result ok = {true, SK_LITERAL(""), SK_LITERAL("")};
        return ok;
    }
    sk_bytes_result result = {true, sk_publish((sk_buffer *)contents, length, capacity), SK_LITERAL("")};
    return result;
}

static sk_bytes_result sk_input_file(sk_string path, sk_array *dest) {
    FILE *file = sk_open(path, false);
    if (!file) return sk_bytes_error(SK_LITERAL("could not open file for reading"));
    sk_bytes_result result = sk_read_stream(file, SK_LITERAL(""), dest);
    if (fclose(file) && result.sk_f_ok) return sk_bytes_error(SK_LITERAL("could not close file after reading"));
    return result;
}

#ifdef SK_STDIN_REUSE
// Only the main thread may own a spare for stdin. Worker heaps can be
// collected on that same thread while its original heap is frozen.
static bool sk_stdin_recycle(sk_header *h) {
#ifdef SK_PARALLEL
    if (sk_in_worker) return false;
#endif
    sk_stream *e = &sk_stdin_stream;
    if (!e->preferred || e->spare || h->bytes != sizeof(sk_buffer) + e->preferred + 1) return false;
    e->spare = (sk_buffer *)h;
    return true;
}
#endif

#ifdef SK_STDIN_CHUNKS
#ifdef SK_STDIN_REUSE
static sk_bytes_result sk_try_read_chunk(const sk_root *roots, int64_t size) {
    sk_stream *e = sk_input_stream();
    // A nested loop may have polled while the last block was still rooted.
    // Recheck it immediately before another large allocation. Avoid walking
    // a large retained graph on every read. Never allocate for an invalid size.
    if (e->preferred && (uint64_t)size == e->preferred && !e->spare && e->window.length < e->preferred &&
            sk_gc.live >= e->preferred && sk_gc.live - sk_gc.untraced < 5 * e->preferred)
        sk_collect_heap(roots);
#else
static sk_bytes_result sk_try_read_chunk(int64_t size) {
#endif
    sk_bytes_result result = {false, SK_LITERAL(""), SK_LITERAL("")};
#ifdef SK_STDIN_WINDOW
    result.sk_f_error = sk_stream_read(sk_input_stream(), size, &result.sk_f_value, true);
#else
    // No read-ahead. Library and FFI users can share the stdio cursor.
    sk_stream stream = {0};
    stream.file = stdin;
    stream.after_cr = sk_stdin_after_cr;
    result.sk_f_error = sk_stream_read(&stream, size, &result.sk_f_value, true);
    sk_stdin_after_cr = stream.after_cr;
#endif
    result.sk_f_ok = result.sk_f_error.length == 0;
    return result;
}
#endif

static sk_bytes_result sk_input_stdin(sk_array *dest) {
    sk_string prefix = SK_LITERAL("");
#ifdef SK_STDIN_WINDOW
    if (sk_stdin_stream.window.length) {
        sk_fs_finish_cr(&sk_stdin_stream);
        prefix = sk_stdin_stream.window;
        sk_stdin_stream.window = SK_LITERAL("");
        sk_stdin_stream.checked_lines = false;
    }
#endif
    sk_finish_cr(stdin, &sk_stdin_after_cr);
    return sk_read_stream(stdin, prefix, dest);
}

static sk_bytes_result sk_try_read_bytes(sk_string path) { return sk_input_file(path, NULL); }
static sk_bytes_result sk_try_read_stdin_bytes(void) { return sk_input_stdin(NULL); }

static sk_string sk_expect_bytes(sk_bytes_result result) {
    if (!result.sk_f_ok) sk_runtime_error(result.sk_f_error.data);
    return result.sk_f_value;
}

// Only used for a direct consuming call. The new handle is the sole owner
// of its storage, including when a short read makes the size hint stale.
static sk_array *sk_read_byte_array(sk_string path) {
    sk_array *dest = sk_array_allocate(1, NULL, 0);
    sk_expect_bytes(sk_input_file(path, dest));
    return dest;
}

static sk_array *sk_read_stdin_array(void) {
    sk_array *dest = sk_array_allocate(1, NULL, 0);
    sk_expect_bytes(sk_input_stdin(dest));
    return dest;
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
static void sk_write_stdout_bytes(sk_string data) {
#if defined(SK_BYTE_OUTPUT) && defined(SK_OUTPUT_BLOCK)
    // Compacted chunks often leave a short tail. Fill one contiguous block
    // across calls, copying only bytes, never holding a managed pointer.
    // Whole blocks already take the direct fwrite path.
    if (sk_output_regular && data.length < sizeof(sk_output_block)) {
        if (!data.length) return;
        size_t room = sizeof(sk_output_block) - sk_output_used;
        if (data.length >= room) {
            if (room) memcpy(sk_output_block + sk_output_used, data.data, room);
            sk_output_used += room;
            if (!sk_drain_output()) sk_runtime_error("could not write standard output");
            data.data += room;
            data.length -= room;
        }
        if (data.length) memcpy(sk_output_block + sk_output_used, data.data, data.length);
        sk_output_used += data.length;
        return;
    }
#endif
    sk_write_stdout(data);
}
