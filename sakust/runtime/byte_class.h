// A 256-bit predicate can represent any set of bytes. Test whole vectors
// without storing filtered bytes. For any/all, return on the first witness.
#if defined(SK_AVX2_FN) && defined(SK_FOLD_SSE2)
SK_AVX2_FN size_t sk_class_wide(const uint8_t *data, size_t n, const uint8_t *bits, bool first) {
    const __m256i lo = _mm256_broadcastsi128_si256(_mm_loadu_si128((const __m128i *)bits));
    const __m256i hi = _mm256_broadcastsi128_si256(_mm_loadu_si128((const __m128i *)(bits + 16)));
    const __m256i sign = _mm256_set1_epi8((char)-128);
    const __m256i low = _mm256_set1_epi8(15);
    const __m128i weights = _mm_setr_epi8(1, 2, 4, 8, 16, 32, 64, -128, 1, 2, 4, 8, 16, 32, 64, -128);
    const __m256i bit = _mm256_broadcastsi128_si256(weights);
    const __m256i zero = _mm256_setzero_si256(), ones = _mm256_set1_epi8(1);
    __m256i total = zero;
    // For an ASCII-only predicate, vpshufb already maps every high byte to
    // zero. Count misses in byte lanes, reducing before a lane can reach 256.
    if (!first && _mm256_testz_si256(hi, hi)) {
        size_t i = 0;
        while (i < n) {
            size_t stop = n - i > 255 * 32 ? i + 255 * 32 : n;
            __m256i misses = zero;
            for (; i < stop; i += 32) {
                __m256i v = _mm256_loadu_si256((const __m256i *)(data + i));
                __m256i col = _mm256_shuffle_epi8(lo, v);
                __m256i row = _mm256_shuffle_epi8(bit, _mm256_and_si256(_mm256_srli_epi16(v, 4), low));
                __m256i hit = _mm256_and_si256(col, row);
                misses = _mm256_sub_epi8(misses, _mm256_cmpeq_epi8(hit, zero));
            }
            total = _mm256_add_epi64(total, _mm256_sad_epu8(misses, zero));
        }
        uint64_t count[4];
        memcpy(count, &total, sizeof(count));
        _mm256_zeroupper();
        return n - (size_t)(count[0] + count[1] + count[2] + count[3]);
    }
    for (size_t i = 0; i < n; i += 32) {
        __m256i v = _mm256_loadu_si256((const __m256i *)(data + i));
        __m256i col = _mm256_or_si256(_mm256_shuffle_epi8(lo, v),
                                      _mm256_shuffle_epi8(hi, _mm256_xor_si256(v, sign)));
        __m256i row = _mm256_shuffle_epi8(bit, _mm256_and_si256(_mm256_srli_epi16(v, 4), low));
        __m256i hit = _mm256_and_si256(col, row);
        if (first) {
            if (!_mm256_testz_si256(hit, hit)) {
                _mm256_zeroupper();
                return 1;
            }
        } else {
            __m256i flags = _mm256_andnot_si256(_mm256_cmpeq_epi8(hit, zero), ones);
            total = _mm256_add_epi64(total, _mm256_sad_epu8(flags, zero));
        }
    }
    uint64_t lanes[4];
    memcpy(lanes, &total, sizeof(lanes));
    _mm256_zeroupper();
    return (size_t)(lanes[0] + lanes[1] + lanes[2] + lanes[3]);
}
#endif

SK_INLINE int64_t sk_class_scan(const uint8_t *data, size_t n, const uint8_t *bits,
                                const uint8_t *matches, bool first) {
    size_t i = 0, count = 0;
#if defined(SK_AVX2_FN) && defined(SK_FOLD_SSE2)
    if (n >= 64 && sk_has_avx2()) {
        i = n & ~(size_t)31;
        count = sk_class_wide(data, i, bits, first);
        if (first && count) return 1;
    }
#elif defined(SK_FOLD_NEON)
    uint8x16x2_t columns = vld1q_u8_x2(bits);
    for (; n - i >= 16; i += 16) {
        uint8x16_t v = vld1q_u8(data + i);
        uint8x16_t index = vorrq_u8(vandq_u8(v, vdupq_n_u8(15)), vandq_u8(vshrq_n_u8(v, 3), vdupq_n_u8(16)));
        uint8x16_t shift = vandq_u8(vshrq_n_u8(v, 4), vdupq_n_u8(7));
        uint8x16_t bit = vshlq_u8(vdupq_n_u8(1), vreinterpretq_s8_u8(shift));
        uint8x16_t hit = vtstq_u8(vqtbl2q_u8(columns, index), bit);
        if (first && vmaxvq_u8(hit)) return 1;
        count += vaddlvq_u8(vshrq_n_u8(hit, 7));
    }
#endif
    // Reuse the same truth table for scalar machines and the final partial vector.
    if (first) {
        for (; i < n; ++i) if (matches[data[i]]) return 1;
    } else {
        for (; i < n; ++i) count += matches[data[i]];
    }
    return (int64_t)count;
}
