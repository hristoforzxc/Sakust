// Evaluate floor((v * factor + bias) / 255) exactly in 16-bit lanes.
// factor is either v or a byte constant, bias is 0..254. For p = 255*q+r
// in 0..65279 we have (p+1)*257 = 65536*q + (r+1)*257 - q. The last
// two terms together are in 2..65535, so the high half is exactly q.
// The optional byte masks reverse the input and/or output axis. The last
// addition (modulo 256) accounts for a nonzero endpoint of the output.
#if defined(SK_MAP_SSE2) && defined(SK_AVX2_FN)
SK_AVX2_FN void sk_byte_product_wide(unsigned char *out, const unsigned char *in, size_t n,
                                     bool square, uint8_t factor, uint8_t bias,
                                     uint8_t reverse, uint8_t flip, uint8_t shift) {
    __m256i zero = _mm256_setzero_si256(), mul = _mm256_set1_epi16(factor);
    __m256i add = _mm256_set1_epi16(bias + 1), div = _mm256_set1_epi16(257);
    for (size_t i = 0; i < n; i += 32) {
        __m256i v = _mm256_loadu_si256((const __m256i *)(in + i));
        v = _mm256_xor_si256(v, _mm256_set1_epi8((char)reverse));
        __m256i a = _mm256_unpacklo_epi8(v, zero), b = _mm256_unpackhi_epi8(v, zero);
        a = _mm256_add_epi16(_mm256_mullo_epi16(a, square ? a : mul), add);
        b = _mm256_add_epi16(_mm256_mullo_epi16(b, square ? b : mul), add);
        a = _mm256_mulhi_epu16(a, div);
        b = _mm256_mulhi_epu16(b, div);
        __m256i q = _mm256_xor_si256(_mm256_packus_epi16(a, b), _mm256_set1_epi8((char)flip));
        _mm256_storeu_si256((__m256i *)(out + i), _mm256_add_epi8(q, _mm256_set1_epi8((char)shift)));
    }
    _mm256_zeroupper();
}
#endif

SK_INLINE void sk_byte_product(unsigned char *out, const unsigned char *in, size_t n,
                               bool square, uint8_t factor, uint8_t bias,
                               uint8_t reverse, uint8_t flip, uint8_t shift) {
    size_t i = 0;
#ifdef SK_MAP_SSE2
#ifdef SK_AVX2_FN
    if (n >= 128 && sk_has_avx2()) {
        i = n & ~(size_t)31;
        sk_byte_product_wide(out, in, i, square, factor, bias, reverse, flip, shift);
    }
#endif
    __m128i zero = _mm_setzero_si128(), mul = _mm_set1_epi16(factor);
    __m128i add = _mm_set1_epi16(bias + 1), div = _mm_set1_epi16(257);
    for (; n - i >= 16; i += 16) {
        __m128i v = _mm_loadu_si128((const __m128i *)(in + i));
        v = _mm_xor_si128(v, _mm_set1_epi8((char)reverse));
        __m128i a = _mm_unpacklo_epi8(v, zero), b = _mm_unpackhi_epi8(v, zero);
        a = _mm_add_epi16(_mm_mullo_epi16(a, square ? a : mul), add);
        b = _mm_add_epi16(_mm_mullo_epi16(b, square ? b : mul), add);
        a = _mm_mulhi_epu16(a, div);
        b = _mm_mulhi_epu16(b, div);
        __m128i q = _mm_xor_si128(_mm_packus_epi16(a, b), _mm_set1_epi8((char)flip));
        _mm_storeu_si128((__m128i *)(out + i), _mm_add_epi8(q, _mm_set1_epi8((char)shift)));
    }
#elif defined(SK_MAP_NEON)
    uint8x16_t mul = vdupq_n_u8(factor);
    uint16x8_t add = vdupq_n_u16(bias + 1);
    for (; n - i >= 16; i += 16) {
        uint8x16_t v = veorq_u8(vld1q_u8(in + i), vdupq_n_u8(reverse)), f = square ? v : mul;
        uint16x8_t a = vmlal_u8(add, vget_low_u8(v), vget_low_u8(f));
        uint16x8_t b = vmlal_high_u8(add, v, f);
        // (t * 257) >> 16 == (t + (t >> 8)) >> 8, with t <= 65280.
        a = vsraq_n_u16(a, a, 8);
        b = vsraq_n_u16(b, b, 8);
        uint8x16_t q = vcombine_u8(vshrn_n_u16(a, 8), vshrn_n_u16(b, 8));
        vst1q_u8(out + i, vaddq_u8(veorq_u8(q, vdupq_n_u8(flip)), vdupq_n_u8(shift)));
    }
#endif
    for (; i < n; ++i) {
        unsigned v = in[i] ^ reverse;
        unsigned q = (v * (square ? v : factor) + bias) / 255;
        out[i] = (uint8_t)((q ^ flip) + shift);
    }
}
