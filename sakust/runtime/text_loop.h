// The result stays private until every byte is initialized. There is no
// GC poll or user call while filling it. For large results reserve a small
// margin on each side, capped at 1/64 in total and 1 KiB per side. If the
// margin does not fit, accept an ordinary exact allocation instead.
static char *sk_text_destination(sk_string *result, size_t length) {
    if (length >= 4096) {
        size_t margin = length >= 1048576 ? 1024 : length >= 131072 ? 128 : 32;
        size_t extra = 2 * margin;
        if (length <= SIZE_MAX - sizeof(sk_text_run) - extra) {
            size_t capacity = length + extra;
            sk_text_run *p = malloc(sizeof(*p) + capacity);
            if (p) {
                sk_track(&p->header, SK_TEXT_RUN, sizeof(*p) + capacity);
                sk_leaf_resize(0, capacity);
                p->begin = margin;
                p->end = margin + length;
                result->data = p->data + margin;
                result->length = length;
                result->owner = &p->header;
                return p->data + margin;
            }
        }
    }
    sk_buffer *buffer = sk_text_buffer(length);
    *result = sk_publish(buffer, length, length);
    return buffer->data;
}

// Size of a sequence of equally wide fragments. A range can cross zero
// and contain more than INT64_MAX indices, even when the output is empty.
static size_t sk_text_product(uint64_t count, size_t width) {
    const uint64_t limit = SIZE_MAX - 1 < (uint64_t)INT64_MAX ? SIZE_MAX - 1 : (uint64_t)INT64_MAX;
    if (width && count > limit / width) sk_runtime_error("String is too long");
    return (size_t)(count * width);
}

// Each magnitude contributes its first digit and one more digit for every
// power of ten it reaches. The largest possible magnitude is 2^63, so the
// last multiplication by ten is at most 10^19 and fits in uint64_t.
static size_t sk_decimal_span(uint64_t lo, uint64_t hi, size_t first) {
    size_t length = sk_text_product(hi - lo + 1, first);
    for (uint64_t base = 10; base <= hi; base *= 10) {
        uint64_t start = lo > base ? lo : base;
        length = sk_concat_length(length, sk_text_product(hi - start + 1, 1));
    }
    return length;
}

// Called only on a nonempty half-open range. Negative entries include a sign.
static size_t sk_decimal_range(int64_t start, int64_t stop) {
    size_t length = 0;
    if (start < 0) {
        uint64_t high = UINT64_C(0) - (uint64_t)start;
        uint64_t low = stop < 0 ? UINT64_C(1) - (uint64_t)stop : 1;
        length = sk_decimal_span(low, high, 2);
    }
    if (stop > 0) {
        size_t rest = sk_decimal_span(start > 0 ? (uint64_t)start : 0, (uint64_t)stop - 1, 1);
        length = sk_concat_length(length, rest);
    }
    return length;
}

static size_t sk_item_bytes(const sk_array *array) {
    sk_array_check_element_size(array, sizeof(sk_string));
    const sk_string *items = (const sk_string *)array->data;
    size_t length = 0;
    for (size_t i = 0; i < array->length; ++i) length = sk_concat_length(length, items[i].length);
    return length;
}

SK_INLINE char *sk_text_after(char *cursor, sk_string item) {
    if (item.length) memcpy(cursor, item.data, item.length);
    return cursor + item.length;
}

SK_INLINE char *sk_text_before(char *cursor, sk_string item) {
    cursor -= item.length;
    if (item.length) memcpy(cursor, item.data, item.length);
    return cursor;
}

// A constant group is written once, then doubled without overlapping copies.
static void sk_text_repeat(char *dest, size_t width, size_t length) {
    if (!width || length <= width) return;
    if (width == 1) {
        memset(dest + 1, (unsigned char)*dest, length - 1);
        return;
    }
    for (size_t used = width; used < length;) {
        size_t next = used < length - used ? used : length - used;
        memcpy(dest + used, dest, next);
        used += next;
    }
}
