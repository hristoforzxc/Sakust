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
    sk_array *records = sk_array_allocate(sizeof(sk_string), sk_trace_string, (uint64_t)count);
    sk_string *items = (sk_string *)records->data;
    for (size_t i = 0; i < records->length; ++i) {
        items[i] = sk_subview(data, i * (size_t)width, (size_t)width);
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

// Convert to a signed value in range before narrowing. The expression for a
// negative field also works for INT64_MIN, without shifting a signed value.
SK_INLINE int64_t sk_binary_signed(uint64_t bits, uint64_t mask) {
    return bits <= (mask >> 1) ? (int64_t)bits : -1 - (int64_t)(bits ^ mask);
}

SK_INLINE int64_t sk_binary_i16le(sk_string data, int64_t offset) {
    return sk_binary_signed((uint64_t)sk_binary_u16le(data, offset), UINT16_MAX);
}

SK_INLINE int64_t sk_binary_i16be(sk_string data, int64_t offset) {
    return sk_binary_signed((uint64_t)sk_binary_u16be(data, offset), UINT16_MAX);
}

SK_INLINE int64_t sk_binary_i32le(sk_string data, int64_t offset) {
    return sk_binary_signed((uint64_t)sk_binary_u32le(data, offset), UINT32_MAX);
}

SK_INLINE int64_t sk_binary_i32be(sk_string data, int64_t offset) {
    return sk_binary_signed((uint64_t)sk_binary_u32be(data, offset), UINT32_MAX);
}

SK_INLINE int64_t sk_binary_i64le(sk_string data, int64_t offset) {
    const unsigned char *p = sk_binary_at(data, offset, 8);
    uint64_t bits = 0;
#ifdef SK_BINARY_LE
    memcpy(&bits, p, sizeof(bits));
#else
    for (unsigned i = 0; i < 8; ++i) bits |= (uint64_t)p[i] << (8 * i);
#endif
    return sk_binary_signed(bits, UINT64_MAX);
}

SK_INLINE int64_t sk_binary_i64be(sk_string data, int64_t offset) {
    const unsigned char *p = sk_binary_at(data, offset, 8);
    uint64_t bits = 0;
    for (unsigned i = 0; i < 8; ++i) bits = (bits << 8) | p[i];
    return sk_binary_signed(bits, UINT64_MAX);
}

SK_INLINE void sk_binary_store(unsigned char *p, uint64_t value, unsigned width, bool little) {
    for (unsigned i = 0; i < width; ++i) {
        p[little ? i : width - 1 - i] = (unsigned char)value;
        value >>= 8;
    }
}

static sk_string sk_binary_pack(int64_t value, unsigned width, bool little) {
    unsigned char data[8];
    sk_binary_store(data, (uint64_t)value, width, little);
    return sk_small_copy(sk_view((const char *)data, width), 256);
}

SK_INLINE int64_t sk_binary_check_u16(int64_t value) {
    if ((uint64_t)value > UINT16_MAX) sk_runtime_error("value out of range for u16");
    return value;
}

SK_INLINE int64_t sk_binary_check_i16(int64_t value) {
    if (value < INT16_MIN || value > INT16_MAX) sk_runtime_error("value out of range for i16");
    return value;
}

SK_INLINE int64_t sk_binary_check_u32(int64_t value) {
    if ((uint64_t)value > UINT32_MAX) sk_runtime_error("value out of range for u32");
    return value;
}

SK_INLINE int64_t sk_binary_check_i32(int64_t value) {
    if (value < INT32_MIN || value > INT32_MAX) sk_runtime_error("value out of range for i32");
    return value;
}

SK_INLINE int64_t sk_binary_check_i64(int64_t value) {
    return value;
}

#define SK_BINARY_PACK(name, width) \
    static sk_string sk_binary_pack_##name##le(int64_t value) { \
        return sk_binary_pack(sk_binary_check_##name(value), width, true); \
    } \
    static sk_string sk_binary_pack_##name##be(int64_t value) { \
        return sk_binary_pack(sk_binary_check_##name(value), width, false); \
    }

SK_BINARY_PACK(u16, 2)
SK_BINARY_PACK(i16, 2)
SK_BINARY_PACK(u32, 4)
SK_BINARY_PACK(i32, 4)
SK_BINARY_PACK(i64, 8)
#undef SK_BINARY_PACK

// Keep the array handle rooted by the caller. No view escapes the load or
// store, so a later push, reserve or clear cannot invalidate a saved pointer.
SK_INLINE unsigned char *sk_binary_field(sk_array *array, int64_t offset, unsigned width) {
    sk_array_check_element_size(array, sizeof(uint8_t));
    if (offset < 0 || (uint64_t)offset + width > array->length)
        sk_runtime_error("binary field out of bounds");
    return array->data + (size_t)offset;
}

#define SK_BINARY_ACCESS(name, width, order, little) \
    SK_INLINE int64_t sk_binary_get_##name##order(sk_array *array, int64_t offset) { \
        const char *p = (const char *)sk_binary_field(array, offset, width); \
        return sk_binary_##name##order(sk_view(p, width), 0); \
    } \
    SK_INLINE void sk_binary_put_##name##order(sk_array *array, int64_t offset, int64_t value) { \
        unsigned char *p = sk_binary_field(array, offset, width); \
        sk_binary_store(p, (uint64_t)sk_binary_check_##name(value), width, little); \
    }

#define SK_BINARY_BOTH(name, width) \
    SK_BINARY_ACCESS(name, width, le, true) \
    SK_BINARY_ACCESS(name, width, be, false)
SK_BINARY_BOTH(u16, 2)
SK_BINARY_BOTH(i16, 2)
SK_BINARY_BOTH(u32, 4)
SK_BINARY_BOTH(i32, 4)
SK_BINARY_BOTH(i64, 8)
#undef SK_BINARY_BOTH
#undef SK_BINARY_ACCESS

// Write a length followed by two immutable views. Failure is atomic, even
// for an offset outside size_t on wasm32. The views cannot alias a mutable
// byte array; take_bytes detaches the original storage from every alias.
SK_INLINE int64_t sk_binary_frame(sk_array *dest, int64_t offset, sk_string prefix,
                                  sk_string body, bool little) {
    sk_array_check_element_size(dest, sizeof(uint8_t));
    if ((uint64_t)offset > dest->length || prefix.length > UINT32_MAX ||
            body.length > UINT32_MAX - prefix.length) return -1;
    size_t size = prefix.length + body.length;
    size_t room = dest->length - (size_t)offset;
    if (room < 4 || size > room - 4 || (uint64_t)offset + size + 4 > INT64_MAX) return -1;
    unsigned char *p = dest->data + (size_t)offset;
    sk_binary_store(p, size, 4, little);
    if (prefix.length == 1) p[4] = (unsigned char)prefix.data[0];
    else if (prefix.length) memcpy(p + 4, prefix.data, prefix.length);
    if (body.length) memcpy(p + 4 + prefix.length, body.data, body.length);
    return offset + (int64_t)size + 4;
}

SK_INLINE int64_t sk_binary_try_put_frame_be(sk_array *dest, int64_t offset, sk_string prefix, sk_string body) {
    return sk_binary_frame(dest, offset, prefix, body, false);
}

SK_INLINE int64_t sk_binary_try_put_frame_le(sk_array *dest, int64_t offset, sk_string prefix, sk_string body) {
    return sk_binary_frame(dest, offset, prefix, body, true);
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

// Fixed-width arrays use exactly the wire width. Copy through byte addresses
// so unaligned slices work too. The unsigned byte representation preserves
// every bit, including signed minima. No user code can run during a transfer.
SK_INLINE bool sk_binary_native_order(bool little) {
#ifdef SK_BINARY_LE
    return little;
#else
    uint16_t one = 1;
    unsigned char first;
    memcpy(&first, &one, 1);
    return (first == 1) == little;
#endif
}

SK_INLINE void sk_binary_flip(unsigned char *data, size_t bytes, unsigned width) {
    for (size_t at = 0; at < bytes; at += width) {
        for (unsigned i = 0; i < width / 2; ++i) {
            unsigned char tmp = data[at + i];
            data[at + i] = data[at + width - 1 - i];
            data[at + width - 1 - i] = tmp;
        }
    }
}

SK_INLINE sk_array *sk_binary_unpack_array(sk_string data, unsigned width, bool little) {
    int64_t count = sk_binary_count(data, width);
    sk_array *items = sk_array_allocate(width, NULL, (uint64_t)count);
    if (data.length) memcpy(items->data, data.data, data.length);
    if (!sk_binary_native_order(little)) sk_binary_flip(items->data, data.length, width);
    return items;
}

// Only a read immediately inside decode can supply this handle. No Bytes,
// slice or other array can still see it. The reader reserves a multiple
// of eight bytes, so changing the unit preserves exact heap accounting.
SK_INLINE sk_array *sk_binary_unpack_read(sk_array *fresh, unsigned width, bool little) {
    if (fresh->length % width) sk_runtime_error("incomplete binary record");
    if (!sk_binary_native_order(little)) sk_binary_flip(fresh->data, fresh->length, width);
    fresh->length /= width;
    fresh->capacity /= width;
    fresh->element_size = width;
    return fresh;
}

SK_INLINE sk_string sk_binary_pack_array(const sk_array *items, unsigned width, bool little, bool borrow) {
    sk_array_check_element_size(items, width);
    if (!items->length) return SK_LITERAL("");
    size_t bytes = items->length * width;
    bool native = sk_binary_native_order(little);
    // Only the synchronous writer or len may consume a borrow. Neither can
    // collect, call user code, resize an array or retain a pointer to it.
    if (borrow && native) return sk_view((const char *)items->data, bytes);
    sk_buffer *buffer = sk_text_buffer(bytes);
    memcpy(buffer->data, items->data, bytes);
    if (!native) sk_binary_flip((unsigned char *)buffer->data, bytes, width);
    return sk_publish(buffer, bytes, bytes);
}

#define SK_BINARY_ARRAY(name, width, little) \
    static sk_array *sk_binary_decode_##name(sk_string data) { \
        return sk_binary_unpack_array(data, width, little); \
    } \
    static sk_string sk_binary_encode_##name(const sk_array *items) { \
        return sk_binary_pack_array(items, width, little, false); \
    }
SK_BINARY_ARRAY(i16le, 2, true)
SK_BINARY_ARRAY(i16be, 2, false)
SK_BINARY_ARRAY(u16le, 2, true)
SK_BINARY_ARRAY(u16be, 2, false)
SK_BINARY_ARRAY(i32le, 4, true)
SK_BINARY_ARRAY(i32be, 4, false)
SK_BINARY_ARRAY(u32le, 4, true)
SK_BINARY_ARRAY(u32be, 4, false)
SK_BINARY_ARRAY(i64le, 8, true)
SK_BINARY_ARRAY(i64be, 8, false)
#undef SK_BINARY_ARRAY
