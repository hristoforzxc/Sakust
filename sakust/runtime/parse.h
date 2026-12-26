// Accept a complete signed decimal view, including an unterminated slice.
SK_INLINE sk_int_result sk_try_parse_int(sk_string text) {
    sk_int_result result = {false, 0, SK_LITERAL("invalid decimal Int")};
    bool negative = text.length && text.data[0] == '-';
    size_t i = negative || (text.length && text.data[0] == '+');
    if (i == text.length) return result;
    const uint64_t limit = (uint64_t)INT64_MAX + negative;
    uint64_t magnitude = 0;
    for (; i < text.length; ++i) {
        unsigned digit = (unsigned char)text.data[i] - (unsigned)'0';
        if (digit > 9) return result;
        // Eighteen digits always fit, even when all of them are nines.
        if (i >= 18 && (magnitude > limit / 10 || (magnitude == limit / 10 && digit > limit % 10))) {
            result.sk_f_error = SK_LITERAL("Int parsing overflow");
            return result;
        }
        magnitude = 10 * magnitude + digit;
    }
    result.sk_f_ok = true;
    result.sk_f_error = SK_LITERAL("");
    if (magnitude > INT64_MAX) result.sk_f_value = INT64_MIN;
    else result.sk_f_value = negative ? -(int64_t)magnitude : (int64_t)magnitude;
    return result;
}

static int64_t sk_parse_int(sk_string text) {
    sk_int_result result = sk_try_parse_int(text);
    if (!result.sk_f_ok) sk_runtime_error(result.sk_f_error.data);
    return result.sk_f_value;
}

static bool sk_is_finite(double x) { return isfinite(x) != 0; }
static double sk_to_float(int64_t x) { return (double)x; }

static sk_int_result sk_try_to_int(double x) {
    // The upper bound is exclusive: (double)INT64_MAX already rounds to 2^63.
    sk_int_result result = {false, 0, SK_LITERAL("Float outside Int range")};
    if (!sk_is_finite(x) || x < -9223372036854775808.0 || x >= 9223372036854775808.0) return result;
    result.sk_f_ok = true;
    result.sk_f_value = (int64_t)x;
    result.sk_f_error = SK_LITERAL("");
    return result;
}

static int64_t sk_to_int(double x) {
    sk_int_result result = sk_try_to_int(x);
    if (!result.sk_f_ok) sk_runtime_error(result.sk_f_error.data);
    return result.sk_f_value;
}

static bool sk_decimal_digits(sk_string text, size_t *offset, bool *nonzero) {
    size_t start = *offset;
    while (*offset < text.length) {
        unsigned digit = (unsigned char)text.data[*offset] - (unsigned)'0';
        if (digit > 9) break;
        if (digit && nonzero) *nonzero = true;
        ++*offset;
    }
    return start != *offset;
}

static sk_float_result sk_try_parse_float(sk_string text) {
    // Validate the complete decimal grammar before invoking the CRT in the C
    // locale. strtod alone accepts whitespace, hexadecimal, NaN and infinity.
    sk_float_result result = {false, 0.0, SK_LITERAL("invalid decimal Float")};
    size_t i = text.length && (text.data[0] == '-' || text.data[0] == '+');
    bool nonzero = false;
    if (!sk_decimal_digits(text, &i, &nonzero)) return result;
    if (i < text.length && text.data[i] == '.') {
        ++i;
        if (!sk_decimal_digits(text, &i, &nonzero)) return result;
    }
    if (i < text.length && (text.data[i] == 'e' || text.data[i] == 'E')) {
        ++i;
        if (i < text.length && (text.data[i] == '-' || text.data[i] == '+')) ++i;
        if (!sk_decimal_digits(text, &i, NULL)) return result;
    }
    if (i != text.length || i == SIZE_MAX) return result;

    // A slice can end before more digits. Never read one byte past its end.
    char local[128];
    char *buf = i < sizeof(local) ? local : malloc(i + 1);
    if (!buf) {
        result.sk_f_error = SK_LITERAL("out of memory");
        return result;
    }
    memcpy(buf, text.data, i);
    buf[i] = 0;
    char *end;
    double value = strtod(buf, &end);
    bool complete = end == buf + i;
    if (buf != local) free(buf);
    if (!complete) return result;
    if (!sk_is_finite(value)) {
        result.sk_f_error = SK_LITERAL("Float parsing overflow");
    } else if (value == 0.0 && nonzero) {
        result.sk_f_error = SK_LITERAL("Float parsing underflow");
    } else {
        result.sk_f_ok = true;
        result.sk_f_value = value;
        result.sk_f_error = SK_LITERAL("");
    }
    return result;
}

static double sk_parse_float(sk_string text) {
    sk_float_result result = sk_try_parse_float(text);
    if (!result.sk_f_ok) sk_runtime_error(result.sk_f_error.data);
    return result.sk_f_value;
}

static sk_string sk_float_text(double value) {
    if (!sk_is_finite(value)) sk_runtime_error("float_text requires a finite Float");
    char buf[64];
    int n = snprintf(buf, sizeof(buf), "%.17g", value);
    if (n < 0 || (size_t)n >= sizeof(buf)) sk_runtime_error("number formatting failed");
    return sk_copy_text(sk_view(buf, (size_t)n));
}
