// A loop can extend an immutable String or Bytes without copying its whole
// prefix. Only the owning thread may claim unused space, and only for a view
// of the complete published range. Earlier strings and slices always remain
// valid. A branch from an older snapshot starts a new allocation.
static sk_string sk_extend_parts(const sk_string *parts, size_t count, size_t keep, size_t length) {
#ifdef SK_NO_TEXT_GROWTH
    (void)keep;
    return sk_interpolate(parts, count, length);
#else
    sk_string old = parts[keep];
    if (old.length == length) return old;
    size_t left = 0;
    for (size_t i = 0; i < keep; ++i) left += parts[i].length;
    size_t right = length - old.length - left;
    bool divided = left && right;
    sk_text_run *page = sk_claim_run(old, left, right, &divided);
    if (!page) {
        // Grow geometrically for small updates. Large individual chunks
        // already pay for copying the prefix. Under memory pressure fall
        // back to an exact allocation, including on 32-bit targets.
        if (length > SIZE_MAX - sizeof(*page)) return sk_interpolate(parts, count, length);
        size_t limit = SIZE_MAX - sizeof(*page);
        size_t capacity = length;
        if (old.length < 64 && length < 96) capacity = 96;
        else if (old.length >= 64 && old.length / 2 <= limit - old.length) {
            size_t grown = old.length + old.length / 2;
            if (grown > capacity) capacity = grown;
        }
        page = malloc(sizeof(*page) + capacity);
        if (!page && capacity != length) {
            capacity = length;
            page = malloc(sizeof(*page) + length);
        }
        if (!page) sk_runtime_error("out of memory");
        sk_track(&page->header, SK_TEXT_RUN, sizeof(*page) + capacity);
        sk_leaf_resize(0, capacity);
        size_t spare = capacity - length;
        page->begin = divided ? spare / 2 : left ? spare : 0;
        page->end = page->begin + length;
        if (old.length) memcpy(page->data + page->begin + left, old.data, old.length);
    }
    return sk_fill_run(page, parts, count, keep);
#endif
}
