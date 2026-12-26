// Offsets originate in signed Ints, including on 32-bit WebAssembly.
// Keep signed and long spellings on the same checked path as try_parse_int.
static sk_scan_Integer sk_scan_signed(sk_string data, size_t start) {
    size_t i = start;
    if (data.data[i] == '+' || data.data[i] == '-') ++i;
    while (i < data.length && (unsigned char)data.data[i] - (unsigned)'0' <= 9) ++i;
    sk_int_result parsed = sk_try_parse_int(sk_subview(data, start, i - start));
    sk_scan_Integer result = {parsed.sk_f_ok, parsed.sk_f_value, parsed.sk_f_ok ? (int64_t)i : -1};
    return result;
}

SK_INLINE sk_scan_Integer sk_scan_integer(sk_string data, int64_t offset) {
    sk_scan_Integer bad = {false, 0, -1};
    if (offset < 0 || (uint64_t)offset >= data.length) return bad;
    size_t start = (size_t)offset, i = start;
    int64_t value = 0;
    // Any 18-digit unsigned decimal fits. Avoid an overflow branch per digit.
    size_t stop = data.length - start < 18 ? data.length : start + 18;
    // Eliminate the repeated bounds test on common short fields. The slow
    // path below also handles a delimiter at the end of a short slice.
    if (data.length - start >= 7) {
#define SK_SCAN_DIGIT() do { \
        unsigned digit = (unsigned char)data.data[i] - (unsigned)'0'; \
        if (digit > 9) goto finish; \
        value = 10 * value + digit; \
        ++i; \
    } while (0)
        SK_SCAN_DIGIT(); SK_SCAN_DIGIT(); SK_SCAN_DIGIT(); SK_SCAN_DIGIT();
        SK_SCAN_DIGIT(); SK_SCAN_DIGIT(); SK_SCAN_DIGIT();
#undef SK_SCAN_DIGIT
    }
    while (i < stop) {
        unsigned digit = (unsigned char)data.data[i] - (unsigned)'0';
        if (digit > 9) break;
        value = 10 * value + digit;
        ++i;
    }
finish:
    if (i == start || i - start == 18) return sk_scan_signed(data, start);
    sk_scan_Integer result = {true, value, (int64_t)i};
    return result;
}

SK_INLINE sk_scan_Integer sk_scan_integer_field(sk_string data, int64_t offset, int64_t separator) {
    sk_scan_Integer bad = {false, 0, -1};
    if (separator < 0 || separator > 255 || (separator >= '0' && separator <= '9')) return bad;
    sk_scan_Integer result = sk_scan_integer(data, offset);
    if (!result.sk_f_ok || (uint64_t)result.sk_f_next >= data.length ||
            (unsigned char)data.data[result.sk_f_next] != separator) return bad;
    ++result.sk_f_next;
    return result;
}
