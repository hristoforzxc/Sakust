// A byte map has an exactly known output size. The emitter has verified
// every possible input and all intermediate operations before using this
// path. Both pointers are either identical or disjoint. Never read padding.
#if !defined(SK_MAP_SCALAR) && (defined(_M_X64) || defined(__SSE2__))
#include <emmintrin.h>
#define SK_MAP_SSE2 1
#elif !defined(SK_MAP_SCALAR) && defined(__aarch64__) && defined(__ARM_NEON)
#include <arm_neon.h>
#define SK_MAP_NEON 1
#endif

#if defined(SK_MAP_SSE2) && defined(SK_AVX2_FN)
SK_AVX2_FN void sk_translate_wide(unsigned char *out, const unsigned char *in, size_t n,
                                  uint8_t first, uint8_t span, uint8_t value, bool use_xor) {
    __m256i base = _mm256_set1_epi8((char)(first - 128));
    __m256i width = _mm256_set1_epi8((char)(span - 128));
    __m256i delta = _mm256_set1_epi8((char)value);
    if (span == 255) {
        for (size_t i = 0; i < n; i += 32) {
            __m256i v = _mm256_loadu_si256((const __m256i *)(in + i));
            __m256i result = use_xor ? _mm256_xor_si256(v, delta) : _mm256_add_epi8(v, delta);
            _mm256_storeu_si256((__m256i *)(out + i), result);
        }
        _mm256_zeroupper();
        return;
    }
    for (size_t i = 0; i < n; i += 32) {
        __m256i v = _mm256_loadu_si256((const __m256i *)(in + i));
        __m256i mask = _mm256_cmpgt_epi8(_mm256_sub_epi8(v, base), width);
        __m256i change = _mm256_andnot_si256(mask, delta);
        __m256i result = use_xor ? _mm256_xor_si256(v, change) : _mm256_add_epi8(v, change);
        _mm256_storeu_si256((__m256i *)(out + i), result);
    }
    _mm256_zeroupper();
}
#endif

SK_INLINE void sk_translate(unsigned char *out, const unsigned char *in, size_t n,
                            uint8_t first, uint8_t span, uint8_t value, bool use_xor) {
    size_t i = 0;
#ifdef SK_MAP_SSE2
#ifdef SK_AVX2_FN
    if (n >= 128 && sk_has_avx2()) {
        i = n & ~(size_t)31;
        sk_translate_wide(out, in, i, first, span, value, use_xor);
    }
#endif
    __m128i base = _mm_set1_epi8((char)(first - 128));
    __m128i width = _mm_set1_epi8((char)(span - 128));
    __m128i delta = _mm_set1_epi8((char)value);
    for (; n - i >= 16; i += 16) {
        __m128i v = _mm_loadu_si128((const __m128i *)(in + i));
        __m128i mask = _mm_cmpgt_epi8(_mm_sub_epi8(v, base), width);
        __m128i change = _mm_andnot_si128(mask, delta);
        __m128i result = use_xor ? _mm_xor_si128(v, change) : _mm_add_epi8(v, change);
        _mm_storeu_si128((__m128i *)(out + i), result);
    }
#elif defined(SK_MAP_NEON)
    uint8x16_t base = vdupq_n_u8(first), width = vdupq_n_u8(span), delta = vdupq_n_u8(value);
    for (; n - i >= 16; i += 16) {
        uint8x16_t v = vld1q_u8(in + i);
        uint8x16_t change = vandq_u8(vcleq_u8(vsubq_u8(v, base), width), delta);
        vst1q_u8(out + i, use_xor ? veorq_u8(v, change) : vaddq_u8(v, change));
    }
#endif
    for (; i < n; ++i) {
        uint8_t v = in[i];
        uint8_t change = (uint8_t)(v - first) <= span ? value : 0;
        out[i] = (uint8_t)(use_xor ? v ^ change : v + change);
    }
}

SK_INLINE void sk_translate_table(unsigned char *out, const unsigned char *in, size_t n,
                                  const uint8_t *table) {
    size_t i = 0;
    for (; n - i >= 8; i += 8) {
        for (size_t k = 0; k < 8; ++k) out[i + k] = table[in[i + k]];
    }
    for (; i < n; ++i) out[i] = table[in[i]];
}
