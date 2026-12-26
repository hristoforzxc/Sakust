// All shifts use unsigned operands and counts strictly below 64. Reinterpret
// the result by copying its representation, including the sign bit.
SK_INLINE int64_t sk_bits_int(uint64_t value) {
    int64_t result;
    memcpy(&result, &value, sizeof(result));
    return result;
}

SK_INLINE int64_t sk_bits_and(int64_t a, int64_t b) { return a & b; }
SK_INLINE int64_t sk_bits_or(int64_t a, int64_t b) { return a | b; }
SK_INLINE int64_t sk_bits_xor(int64_t a, int64_t b) { return a ^ b; }
SK_INLINE int64_t sk_bits_not(int64_t value) { return ~value; }

SK_INLINE unsigned sk_bits_count(int64_t n) {
    if ((uint64_t)n >= 64) sk_runtime_error("bit count must be in 0..63");
    return (unsigned)n;
}

SK_INLINE int64_t sk_bits_shl(int64_t value, int64_t n) {
    return sk_bits_int((uint64_t)value << sk_bits_count(n));
}

SK_INLINE int64_t sk_bits_shr(int64_t value, int64_t n) {
    return sk_bits_int((uint64_t)value >> sk_bits_count(n));
}

SK_INLINE int64_t sk_bits_sar(int64_t value, int64_t n) {
    uint64_t sign = UINT64_C(0) - (uint64_t)(value < 0);
    return sk_bits_int((((uint64_t)value ^ sign) >> sk_bits_count(n)) ^ sign);
}

SK_INLINE int64_t sk_bits_rotl(int64_t value, int64_t n) {
    unsigned k = sk_bits_count(n);
    uint64_t bits = (uint64_t)value;
    return sk_bits_int((bits << k) | (bits >> ((64u - k) & 63u)));
}

SK_INLINE int64_t sk_bits_rotr(int64_t value, int64_t n) {
    unsigned k = sk_bits_count(n);
    uint64_t bits = (uint64_t)value;
    return sk_bits_int((bits >> k) | (bits << ((64u - k) & 63u)));
}

SK_INLINE int64_t sk_bits_popcount(int64_t value) {
#if (defined(__GNUC__) || defined(__clang__)) && !defined(SK_BITS_PORTABLE)
    return __builtin_popcountll((uint64_t)value);
#else
    uint64_t x = (uint64_t)value;
    x -= (x >> 1) & UINT64_C(0x5555555555555555);
    x = (x & UINT64_C(0x3333333333333333)) + ((x >> 2) & UINT64_C(0x3333333333333333));
    x = (x + (x >> 4)) & UINT64_C(0x0f0f0f0f0f0f0f0f);
    return (int64_t)((x * UINT64_C(0x0101010101010101)) >> 56);
#endif
}

SK_INLINE int64_t sk_bits_leading_zeros(int64_t value) {
    uint64_t x = (uint64_t)value;
#if (defined(__GNUC__) || defined(__clang__)) && !defined(SK_BITS_PORTABLE)
    return x ? __builtin_clzll(x) : 64;
#else
    x |= x >> 1;
    x |= x >> 2;
    x |= x >> 4;
    x |= x >> 8;
    x |= x >> 16;
    x |= x >> 32;
    return sk_bits_popcount(sk_bits_int(~x));
#endif
}

SK_INLINE int64_t sk_bits_trailing_zeros(int64_t value) {
    uint64_t x = (uint64_t)value;
#if (defined(__GNUC__) || defined(__clang__)) && !defined(SK_BITS_PORTABLE)
    return x ? __builtin_ctzll(x) : 64;
#else
    return sk_bits_popcount(sk_bits_int(~x & (x - 1)));
#endif
}

SK_INLINE int64_t sk_bits_pack32(int64_t high, int64_t low) {
    if (((uint64_t)high | (uint64_t)low) > UINT32_MAX)
        sk_runtime_error("pack32 fields must be in 0..4294967295");
    return sk_bits_int(((uint64_t)high << 32) | (uint64_t)low);
}

SK_INLINE int64_t sk_bits_high32(int64_t value) { return (int64_t)((uint64_t)value >> 32); }
SK_INLINE int64_t sk_bits_low32(int64_t value) { return (uint32_t)value; }
