// Each field has already been evaluated and its length checked. Copy even a
// single nonempty part: number views may point into a caller's stack frame.
static sk_string sk_interpolate(const sk_string *parts, size_t count, size_t length) {
    if (!length) return SK_LITERAL("");
#if defined(SK_TEXT_GROWTH) && !defined(SK_NO_TEXT_GROWTH)
    if (length >= 4096) {
        sk_string result = sk_reuse_parts(parts, count, length);
        if (result.owner) return result;
    }
#endif
    sk_buffer *buffer = sk_text_buffer(length);
    char *out = buffer->data;
    for (size_t i = 0; i < count; ++i) {
        memcpy(out, parts[i].data, parts[i].length);
        out += parts[i].length;
    }
    return sk_publish(buffer, length, length);
}

// An immediate consumer may use the caller's stack for short text. Long
// inputs take the same checked allocation path as escaping interpolations.
typedef struct { char bytes[96]; } sk_local_text;

static sk_string sk_format_local(sk_local_text *local, const sk_string *parts, size_t count, size_t length) {
    if (length > sizeof(local->bytes)) return sk_interpolate(parts, count, length);
    char *out = local->bytes;
    for (size_t i = 0; i < count; ++i) {
        memcpy(out, parts[i].data, parts[i].length);
        out += parts[i].length;
    }
    return sk_view(local->bytes, length);
}
