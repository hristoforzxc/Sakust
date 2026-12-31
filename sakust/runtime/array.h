typedef struct sk_array {
    sk_header header;
    sk_trace trace;
    unsigned char *data;
    size_t length;
    size_t capacity;
    size_t element_size;
} sk_array;

// Small initialized arrays share one allocation with their handle. The
// payload has room for any Sakust value alignment. Byte arrays always have
// a detachable backing store for take_bytes and the native library ABI.
typedef union { sk_array handle; int64_t integer; double number; } sk_array_prefix;

static sk_array *sk_array_allocate(size_t element_size, sk_trace trace, uint64_t count) {
    if (!element_size || count > (SIZE_MAX - sizeof(sk_array)) / element_size) {
        sk_runtime_error("Array is too large");
    }
    size_t length = (size_t)count, bytes = length * element_size;
    bool compact = element_size > 1 && bytes && bytes <= 128;
    size_t prefix = compact ? sizeof(sk_array_prefix) : sizeof(sk_array);
    sk_array *array = (sk_array *)malloc(prefix + (compact ? bytes : 0));
    if (array == NULL) sk_runtime_error("out of memory");
    array->trace = trace;
    array->length = length;
    array->capacity = length;
    array->element_size = element_size;
    if (compact) {
        array->data = (unsigned char *)array + prefix;
    } else {
        array->data = bytes ? (unsigned char *)malloc(bytes) : NULL;
        if (bytes && array->data == NULL) {
            free(array);
            sk_runtime_error("out of memory");
        }
    }
    sk_track(&array->header, compact ? SK_SHORT_ARRAY : SK_ARRAY, prefix + bytes);
    if (!trace) sk_leaf_resize(0, array->header.bytes - sizeof(*array));
    return array;
}

static sk_array *sk_array_filled(int64_t count, const void *value, size_t element_size, sk_trace trace) {
    if (count < 0) sk_runtime_error("Array length cannot be negative");
    sk_array *array = sk_array_allocate(element_size, trace, (uint64_t)count);
    size_t bytes = array->length * element_size;
    if (!bytes) return array;
    if (element_size == 1) {
        memset(array->data, *(const unsigned char *)value, bytes);
    } else {
        memcpy(array->data, value, element_size);
        // Double the initialized prefix, then copy only the remaining tail.
        for (size_t used = element_size; used < bytes;) {
            size_t block = used < bytes - used ? used : bytes - used;
            memcpy(array->data + used, array->data, block);
            used += block;
        }
    }
    return array;
}

static sk_array *sk_array_make(size_t element_size, sk_trace trace, size_t length, ...) {
    sk_array *array = sk_array_allocate(element_size, trace, length);
    va_list values;
    va_start(values, length);
    for (size_t index = 0; index < length; ++index) {
        const void *value = va_arg(values, const void *);
        memcpy(array->data + index * element_size, value, element_size);
    }
    va_end(values);
    return array;
}

static int64_t sk_array_len(const sk_array *array) {
    if (array->length > (size_t)INT64_MAX) {
        sk_runtime_error("Array is too long for Int length");
    }
    return (int64_t)array->length;
}

// Validate ranges without adding two user-supplied signed integers.
SK_INLINE bool sk_array_range(const sk_array *a, int64_t offset, int64_t count) {
    return offset >= 0 && count >= 0 && (uint64_t)offset <= a->length &&
           (uint64_t)count <= a->length - (size_t)offset;
}

SK_INLINE size_t sk_array_index(const sk_array *array, int64_t index) {
    if (index < 0 || (uint64_t)index >= array->length) {
        sk_runtime_error("Array index out of bounds");
    }
    return (size_t)index;
}

SK_INLINE void sk_array_check_element_size(const sk_array *array, size_t element_size) {
    if (array->element_size != element_size) {
        sk_runtime_error("Array element type mismatch");
    }
}

SK_INLINE void sk_array_get(const sk_array *array, int64_t index, void *result, size_t element_size) {
    sk_array_check_element_size(array, element_size);
    memcpy(result, array->data + sk_array_index(array, index) * element_size, element_size);
}

SK_INLINE void sk_array_set(sk_array *array, int64_t index, const void *value, size_t element_size) {
    sk_array_check_element_size(array, element_size);
    memcpy(array->data + sk_array_index(array, index) * element_size, value, element_size);
}

// Keep the handle stable for all aliases. After the first spill, the old
// inline tail remains part of the handle until its last reference dies.
static void sk_array_grow(sk_array *array, size_t capacity) {
    size_t size = array->element_size;
    bool compact = array->header.kind == SK_SHORT_ARRAY;
    size_t previous = compact ? 0 : array->capacity * size;
    size_t prefix = array->header.bytes - previous;
    if (capacity > (SIZE_MAX - prefix) / size) sk_runtime_error("Array is too large");
    unsigned char *data = (unsigned char *)realloc(compact ? NULL : array->data, capacity * size);
    if (data == NULL) sk_runtime_error("out of memory");
    if (compact) {
        memcpy(data, array->data, array->length * size);
        array->header.kind = SK_ARRAY;
    }
    sk_backing(&array->header, previous, capacity * size);
    if (!array->trace) sk_leaf_resize(previous, capacity * size);
    array->data = data;
    array->capacity = capacity;
}

static void sk_array_push(sk_array *array, const void *value, size_t element_size) {
    sk_array_check_element_size(array, element_size);
    if (array->length == array->capacity) {
        size_t capacity = array->capacity == 0 ? 1 : array->capacity * 2;
        if (capacity < array->capacity) sk_runtime_error("Array is too large");
        sk_array_grow(array, capacity);
    }
    memcpy(array->data + array->length * element_size, value, element_size);
    array->length += 1;
}

static void sk_array_reserve(sk_array *array, int64_t requested) {
    if (requested < 0 || (uint64_t)requested > (SIZE_MAX - sizeof(*array)) / array->element_size) {
        sk_runtime_error("Array capacity is invalid");
    }
    size_t capacity = (size_t)requested;
    if (capacity > array->capacity) sk_array_grow(array, capacity);
}

// Validate and grow before borrowing either data pointer. A source may
// alias the destination, including when growth detaches a short array.
// No GC safe point can observe the new elements before the copy finishes.
static void sk_array_append_room(sk_array *dest, size_t count) {
    if (count <= dest->capacity - dest->length) return;
    // An inline tail remains in the header allocation after the first spill.
    size_t backing = dest->header.kind == SK_SHORT_ARRAY ? 0 : dest->capacity * dest->element_size;
    size_t prefix = dest->header.bytes - backing;
    size_t limit = (SIZE_MAX - prefix) / dest->element_size;
    if (dest->length > limit || count > limit - dest->length) sk_runtime_error("Array is too large");
    size_t end = dest->length + count;
    size_t capacity = dest->capacity <= limit / 2 ? dest->capacity * 2 : limit;
    sk_array_grow(dest, capacity < end ? end : capacity);
}

static void sk_array_append_from(sk_array *dest, const sk_array *src, int64_t start, int64_t count) {
    sk_array_check_element_size(dest, src->element_size);
    if (!sk_array_range(src, start, count)) sk_runtime_error("append range out of bounds");
    if (!count) return;
    sk_array_append_room(dest, (size_t)count);
    // The source ends at or before the old length even for self-append.
    size_t width = dest->element_size;
    memcpy(dest->data + dest->length * width, src->data + (size_t)start * width, (size_t)count * width);
    dest->length += (size_t)count;
}

static void sk_array_pop(sk_array *array, void *result, size_t element_size) {
    sk_array_check_element_size(array, element_size);
    if (array->length == 0) {
        sk_runtime_error("cannot pop from an empty Array");
    }
    array->length -= 1;
    memcpy(result, array->data + array->length * element_size, element_size);
}
static void sk_array_clear(sk_array *array) { array->length = 0; }
