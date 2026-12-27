// Report whether any byte falls inside (or outside) an inclusive band.
// The emitter may negate the result for array_all. The empty case never
// dereferences data and a match never requires reading another block.
#if defined(SK_AVX2_FN) && defined(SK_FOLD_SSE2)
SK_AVX2_FN bool sk_byte_match_wide(const unsigned char *data, size_t n,
                                    uint8_t first, uint8_t span, bool inside) {
    __m256i base = _mm256_set1_epi8((char)(first - 128));
    __m256i width = _mm256_set1_epi8((char)(span - 128));
    unsigned miss = inside ? UINT32_MAX : 0;
    for (size_t i = 0; i < n; i += 32) {
        __m256i v = _mm256_loadu_si256((const __m256i *)(data + i));
        __m256i drop = _mm256_cmpgt_epi8(_mm256_sub_epi8(v, base), width);
        if ((unsigned)_mm256_movemask_epi8(drop) != miss) {
            _mm256_zeroupper();
            return true;
        }
    }
    _mm256_zeroupper();
    return false;
}
#endif

SK_INLINE bool sk_byte_match(const unsigned char *data, size_t n, int64_t lo, int64_t hi, bool inside) {
    if (!n) return false;
    if (lo > hi) return !inside;
    if (lo == 0 && hi == 255) return inside;
    if (inside && lo == hi) return memchr(data, (int)lo, n) != NULL;
    uint8_t first = (uint8_t)lo, span = (uint8_t)(hi - lo);
    if (((uint8_t)(data[0] - first) <= span) == inside) return true;
    size_t i = 0;
#ifdef SK_FOLD_SSE2
#ifdef SK_AVX2_FN
    if (n >= 128 && sk_has_avx2()) {
        i = n & ~(size_t)31;
        if (sk_byte_match_wide(data, i, first, span, inside)) return true;
    }
#endif
    __m128i base = _mm_set1_epi8((char)(first - 128)), width = _mm_set1_epi8((char)(span - 128));
    unsigned miss = inside ? 65535u : 0;
    for (; n - i >= 16; i += 16) {
        __m128i v = _mm_loadu_si128((const __m128i *)(data + i));
        __m128i drop = _mm_cmpgt_epi8(_mm_sub_epi8(v, base), width);
        if ((unsigned)_mm_movemask_epi8(drop) != miss) return true;
    }
#elif defined(SK_FOLD_NEON)
    uint8x16_t base = vdupq_n_u8(first), width = vdupq_n_u8(span);
    for (; n - i >= 16; i += 16) {
        uint8x16_t keep = vcleq_u8(vsubq_u8(vld1q_u8(data + i), base), width);
        if (inside ? vmaxvq_u8(keep) != 0 : vminvq_u8(keep) == 0) return true;
    }
#endif
    for (; i < n; ++i) if (((uint8_t)(data[i] - first) <= span) == inside) return true;
    return false;
}
