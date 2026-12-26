// Check before narrowing to size_t, including on wasm32. The former readers
// sliced the first two bytes before checking the second pair. Preserve their
// diagnostic when a signed end offset itself cannot be represented.
SK_INLINE const unsigned char *sk_binary_at(sk_string data, int64_t offset, unsigned width) {
    if (offset < 0 || (uint64_t)offset + width > data.length) {
        if (offset > INT64_MAX - 2 ||
                (offset > INT64_MAX - 4 && width == 4 && (uint64_t)offset + 2 <= data.length))
            sk_runtime_error("Int addition overflow");
        sk_runtime_error("Bytes slice out of bounds");
    }
    return (const unsigned char *)data.data + (size_t)offset;
}

// Validate the whole layout before yielding the first record. Compute in
// 64 bits so a large positive width cannot turn into zero on wasm32.
SK_INLINE int64_t sk_binary_count(sk_string data, int64_t width) {
    if (width <= 0) sk_runtime_error("record width must be positive");
    if (data.length % (uint64_t)width != 0) sk_runtime_error("incomplete binary record");
    return (int64_t)(data.length / (uint64_t)width);
}

// Bytes and String use the same immutable, explicitly sized view.
static sk_string sk_binary_join(sk_array *parts, sk_string separator) {
    return sk_join(parts, separator);
}

static sk_array *sk_binary_records(sk_string data, int64_t width) {
    int64_t count = sk_binary_count(data, width);
    sk_array *records = sk_array_make(sizeof(sk_string), sk_trace_string, 0);
    sk_array_reserve(records, count);
    for (int64_t i = 0; i < count; ++i) {
        sk_string row = sk_subview(data, (size_t)(i * width), (size_t)width);
        sk_array_push(records, &row, sizeof(row));
    }
    return records;
}

// Reading a byte array through a uint32_t pointer could violate both alignment
// and aliasing rules. Use memcpy on known little-endian targets and unsigned
// shifts elsewhere. Either path accepts an interior view at any byte offset.
#if !defined(SK_BINARY_PORTABLE) && (defined(_WIN32) || (defined(__BYTE_ORDER__) && \
        defined(__ORDER_LITTLE_ENDIAN__) && __BYTE_ORDER__ == __ORDER_LITTLE_ENDIAN__))
#define SK_BINARY_LE 1
#endif

SK_INLINE int64_t sk_binary_u16le(sk_string data, int64_t offset) {
    const unsigned char *p = sk_binary_at(data, offset, 2);
#ifdef SK_BINARY_LE
    uint16_t value;
    memcpy(&value, p, sizeof(value));
    return value;
#else
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8);
#endif
}

SK_INLINE int64_t sk_binary_u16be(sk_string data, int64_t offset) {
    const unsigned char *p = sk_binary_at(data, offset, 2);
    return ((uint32_t)p[0] << 8) | (uint32_t)p[1];
}

SK_INLINE int64_t sk_binary_u32le(sk_string data, int64_t offset) {
    const unsigned char *p = sk_binary_at(data, offset, 4);
#ifdef SK_BINARY_LE
    uint32_t value;
    memcpy(&value, p, sizeof(value));
    return value;
#else
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
#endif
}

SK_INLINE int64_t sk_binary_u32be(sk_string data, int64_t offset) {
    const unsigned char *p = sk_binary_at(data, offset, 4);
    return ((uint32_t)p[0] << 24) | ((uint32_t)p[1] << 16) | ((uint32_t)p[2] << 8) | (uint32_t)p[3];
}

// The text needs exactly two characters per byte. No array of String views.
static sk_string sk_binary_hex(sk_string data) {
    static const char digits[] = "0123456789abcdef";
    if (!data.length) return SK_LITERAL("");
    size_t length = sk_concat_length(data.length, data.length);
    sk_buffer *buffer = sk_text_buffer(length);
    for (size_t i = 0; i < data.length; ++i) {
        unsigned b = (unsigned char)data.data[i];
        buffer->data[2 * i] = digits[b >> 4];
        buffer->data[2 * i + 1] = digits[b & 15];
    }
    return sk_publish(buffer, length, length);
}

SK_INLINE unsigned sk_binary_digit(unsigned c) {
    if (c - '0' <= 9) return c - '0';
    c |= 32u;
    return c - 'a' <= 5 ? c - 'a' + 10 : 16;
}

static sk_bytes_result sk_binary_try_unhex(sk_string text) {
    sk_bytes_result result = {true, SK_LITERAL(""), SK_LITERAL("")};
    if (!text.length) return result;
    if (text.length & 1) return sk_bytes_error(SK_LITERAL("expected pairs of hex digits"));
    size_t length = text.length / 2;
    sk_buffer *buffer = sk_resize_buffer(NULL, length);
    if (!buffer) return sk_bytes_error(SK_LITERAL("out of memory"));
    for (size_t i = 0; i < length; ++i) {
        unsigned high = sk_binary_digit((unsigned char)text.data[2 * i]);
        unsigned low = sk_binary_digit((unsigned char)text.data[2 * i + 1]);
        if ((high | low) > 15) {
            free(buffer);
            return sk_bytes_error(SK_LITERAL("invalid hex digit"));
        }
        ((unsigned char *)buffer->data)[i] = (unsigned char)((high << 4) | low);
    }
    result.sk_f_value = sk_publish(buffer, length, length);
    return result;
}
