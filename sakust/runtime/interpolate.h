// Each field has already been evaluated and its length checked. Copy even a
// single nonempty part: number views may point into a caller's stack frame.
static sk_string sk_interpolate(const sk_string *parts, size_t count, size_t length) {
    if (!length) return SK_LITERAL("");
    sk_buffer *buffer = sk_text_buffer(length);
    char *out = buffer->data;
    for (size_t i = 0; i < count; ++i) {
        memcpy(out, parts[i].data, parts[i].length);
        out += parts[i].length;
    }
    return sk_publish(buffer, length, length);
}
