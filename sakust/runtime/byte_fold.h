// The caller proved every signed prefix is representable, including the
// seed. Compute the grouped sums in the ring of unsigned 64-bit integers.
// Neither the sum of unscaled readings nor a partial product needs to fit
// in signed arithmetic. Decode the result without an out-of-range cast.
#if !defined(SK_FOLD_SCALAR) && (defined(_M_X64) || defined(__SSE2__))
#include <emmintrin.h>
#define SK_FOLD_SSE2 1
#elif !defined(SK_FOLD_SCALAR) && defined(__aarch64__) && defined(__ARM_NEON)
#include <arm_neon.h>
#define SK_FOLD_NEON 1
#endif

#if defined(SK_AVX2_FN) && defined(SK_FOLD_SSE2)
// n is a multiple of 32. Rebase the unsigned interval to start at
// signed -128. A single signed comparison then identifies excluded bytes.
SK_AVX2_FN void sk_fold_wide(const unsigned char *data, size_t n, uint8_t first, uint8_t span,
                             bool sum_values, bool count_values, uint64_t *sum, uint64_t *count) {
    __m256i zero = _mm256_setzero_si256(), sums = zero, counts = zero;
    __m256i base = _mm256_set1_epi8((char)(first - 128));
    __m256i width = _mm256_set1_epi8((char)(span - 128));
    __m256i ones = _mm256_set1_epi8(1);
    if (span == 255) {
        if (sum_values) {
            for (size_t i = 0; i < n; i += 32) {
                __m256i v = _mm256_loadu_si256((const __m256i *)(data + i));
                sums = _mm256_add_epi64(sums, _mm256_sad_epu8(v, zero));
            }
        }
        *count = n;
    } else {
        for (size_t i = 0; i < n; i += 32) {
            __m256i v = _mm256_loadu_si256((const __m256i *)(data + i));
            __m256i drop = _mm256_cmpgt_epi8(_mm256_sub_epi8(v, base), width);
            if (sum_values)
                sums = _mm256_add_epi64(sums, _mm256_sad_epu8(_mm256_andnot_si256(drop, v), zero));
            if (count_values)
                counts = _mm256_add_epi64(counts, _mm256_sad_epu8(_mm256_andnot_si256(drop, ones), zero));
        }
        uint64_t lanes[4];
        memcpy(lanes, &counts, sizeof(lanes));
        *count = lanes[0] + lanes[1] + lanes[2] + lanes[3];
    }
    uint64_t lanes[4];
    memcpy(lanes, &sums, sizeof(lanes));
    *sum = lanes[0] + lanes[1] + lanes[2] + lanes[3];
    _mm256_zeroupper();
}
#endif

// Clip before changing an inclusive limit to a strict one. Both sentinels
// are outside the byte domain, even when the original value was INT64_MIN.
SK_INLINE int64_t sk_byte_bound(int64_t x) {
    return x < -1 ? -1 : x > 256 ? 256 : x;
}

SK_INLINE int64_t sk_byte_fold(const unsigned char *data, size_t n, int64_t seed,
                               int64_t lo, int64_t hi, int64_t scale, int64_t offset) {
    if (lo > hi || !n) return seed;
    // Here 0 <= lo <= hi <= 255. In modulo-256 arithmetic values below lo
    // wrap to a number larger than hi - lo. A single unsigned test suffices.
    uint8_t first = (uint8_t)lo, span = (uint8_t)(hi - lo);
    uint64_t sum = 0, count = 0;
    size_t i = 0;
#ifdef SK_FOLD_SSE2
#ifdef SK_AVX2_FN
    if (n >= 128 && sk_has_avx2()) {
        i = n & ~(size_t)31;
        sk_fold_wide(data, i, first, span, scale != 0, offset != 0, &sum, &count);
    }
#endif
    __m128i base = _mm_set1_epi8((char)(first - 128)), width = _mm_set1_epi8((char)(span - 128));
    __m128i zero = _mm_setzero_si128(), ones = _mm_set1_epi8(1);
    __m128i sums = zero, counts = zero;
    for (; n - i >= 16; i += 16) {
        __m128i v = _mm_loadu_si128((const __m128i *)(data + i));
        __m128i drop = _mm_cmpgt_epi8(_mm_sub_epi8(v, base), width);
        if (scale) sums = _mm_add_epi64(sums, _mm_sad_epu8(_mm_andnot_si128(drop, v), zero));
        if (offset) counts = _mm_add_epi64(counts, _mm_sad_epu8(_mm_andnot_si128(drop, ones), zero));
    }
    uint64_t lanes[2];
    if (scale) { memcpy(lanes, &sums, sizeof(lanes)); sum += lanes[0] + lanes[1]; }
    if (offset) { memcpy(lanes, &counts, sizeof(lanes)); count += lanes[0] + lanes[1]; }
#elif defined(SK_FOLD_NEON)
    uint8x16_t base = vdupq_n_u8(first), width = vdupq_n_u8(span);
    for (; n - i >= 16; i += 16) {
        uint8x16_t v = vld1q_u8(data + i);
        uint8x16_t keep = vcleq_u8(vsubq_u8(v, base), width);
        if (scale) sum += vaddlvq_u8(vandq_u8(keep, v));
        if (offset) count += vaddlvq_u8(vshrq_n_u8(keep, 7));
    }
#endif
    for (; i < n; ++i) {
        uint8_t v = data[i];
        unsigned match = (uint8_t)(v - first) <= span;
        if (scale) sum += match * v;
        if (offset) count += match;
    }
    uint64_t bits = (uint64_t)seed + sum * (uint64_t)scale + count * (uint64_t)offset;
    return bits <= INT64_MAX ? (int64_t)bits : -1 - (int64_t)~bits;
}
