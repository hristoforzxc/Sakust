// An eager map passed directly to join cannot publish its temporary array.
// Keep short results in the caller's frame. A callback or the separator can
// trigger collection, so trace only the prefix already produced. A one-item
// join may return that item's view, never the frame containing its slot.
typedef struct {
    sk_array inline_rows;
    sk_array *rows;
    sk_string slots[16];
} sk_join_batch;

static sk_array *sk_join_begin(sk_join_batch *batch, int64_t count) {
    if ((uint64_t)count <= sizeof(batch->slots) / sizeof(batch->slots[0])) {
        batch->rows = &batch->inline_rows;
        batch->inline_rows.data = (unsigned char *)batch->slots;
        batch->inline_rows.element_size = sizeof(sk_string);
        batch->inline_rows.capacity = (size_t)count;
    } else {
        batch->rows = sk_array_allocate(sizeof(sk_string), sk_trace_string, (uint64_t)count);
    }
    batch->rows->length = 0;
    return batch->rows;
}

static void sk_trace_join_batch(const void *slot) {
    const sk_join_batch *batch = slot;
    if (batch->rows != &batch->inline_rows) {
        sk_mark(&batch->rows->header);
    } else {
        for (size_t i = 0; i < batch->inline_rows.length; ++i) sk_trace_string(&batch->slots[i]);
    }
}
