// Called only for an unaliased read result proven by the compiler. Status
// fields may have been used, but nothing else can observe its byte payload.
// A line window or a short read can have a shared or larger backing store.
static sk_string sk_private_read(sk_string view) {
    if (view.owner && view.owner->kind == SK_TEXT &&
            view.data == ((const sk_buffer *)view.owner)->data &&
            view.length == view.owner->bytes - sizeof(sk_buffer) - 1) return view;
    return sk_copy_bytes(view);
}

// A temporary array consumed immediately by bytes_from has no mutable
// aliases. It can own the final bytes directly. The array is rooted during
// callbacks, including when a runtime error interrupts a partial mapping.
static sk_array *sk_packed_map(int64_t count) {
    uint64_t capacity = (uint64_t)count;
#if defined(SK_LIBRARY) && !defined(__wasm__)
    if (capacity) ++capacity;  // Leave room for the native ABI terminator.
#endif
    sk_array *array = sk_array_allocate(1, NULL, capacity);
    array->length = (size_t)count;
    return array;
}

static sk_string sk_packed_result(sk_array *array) {
    if (!array->length) return SK_LITERAL("");
    sk_string view = {(const char *)array->data, array->length, {&array->header}};
    return view;
}

// The input may remain in an inactive root slot, so never realloc it.
// Detach a sparse result before it can pin an entire input allocation.
static sk_string sk_filtered_view(sk_string data, size_t used) {
    if (!used) return SK_LITERAL("");
    size_t waste = data.length - used;
    data.length = used;
    return waste > 4096 && waste > used ? sk_copy_bytes(data) : data;
}

// No view of this newly allocated destination has been published yet.
// Shrinking is optional. The collector can still compact slices later.
static sk_string sk_filtered_result(sk_array *array, size_t used) {
    size_t capacity = array->capacity, waste = capacity - used;
    if (!used || (waste > 4096 && waste > used)) {
        size_t keep = used;
#if defined(SK_LIBRARY) && !defined(__wasm__)
        if (keep) ++keep;
#endif
        uint8_t *data = keep ? realloc(array->data, keep) : NULL;
        if (!keep) free(array->data);
        if (!keep || data) {
            array->data = data;
            array->capacity = keep;
            sk_backing(&array->header, capacity, keep);
            sk_leaf_resize(capacity, keep);
        }
    }
    array->length = used;
    array->header.kind = SK_BYTE_STORE;
    return sk_packed_result(array);
}
