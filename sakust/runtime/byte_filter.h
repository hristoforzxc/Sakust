// Stable byte compaction. Input/output may be identical or disjoint.
// A whole vector is loaded before any stores. Even the last overlapping
// store ends at or before the end of that vector's input.
#if !defined(SK_FILTER_SCALAR) && defined(SK_AVX2_FN)
#define SK_FILTER_AVX2 1
#elif !defined(SK_FILTER_SCALAR) && defined(__aarch64__) && defined(__ARM_NEON)
#include <arm_neon.h>
#define SK_FILTER_NEON 1
#endif

#if defined(SK_FILTER_AVX2) || defined(SK_FILTER_NEON)
// For each eight-bit selection, list the source lanes in increasing order.
// Padding is overwritten by the next group or excluded by the final length.
/* SK_FILTER_SHUFFLES */
#endif

typedef enum { SK_FILTER_COPY, SK_FILTER_ADD, SK_FILTER_XOR, SK_FILTER_FILL, SK_FILTER_NORMALIZE } sk_filter_op;
// NORMALIZE sets the bits in first and clears those in delta *before*
// checking the interval. The other maps operate on selected bytes only.
typedef struct {
    sk_filter_op op;
    uint8_t first, span, delta;
} sk_filter_map;

#ifdef SK_FILTER_AVX2
// The AVX2 and POPCNT flags are separate, including on virtual machines.
// Only this kernel needs both. Other AVX2 operations retain their own probe.
static bool sk_filter_supported(void) {
    static SK_LOCAL int cached;
    if (!cached) {
#if defined(_MSC_VER) && !defined(__clang__)
        int regs[4];
        __cpuidex(regs, 1, 0);
        unsigned features = (unsigned)regs[2];
#else
        unsigned a, b, features, d;
        __cpuid_count(1, 0, a, b, features, d);
#endif
        cached = (features & (1u << 23)) && sk_has_avx2() ? 1 : -1;
    }
    return cached == 1;
}

// After the first shuffle, each eight-byte group starts with its kept
// bytes. Close the gap between adjacent groups with a second shuffle.
static const uint8_t sk_filter_merge[9][16] = {
    {8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23},
    {0, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22},
    {0, 1, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21},
    {0, 1, 2, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20},
    {0, 1, 2, 3, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19},
    {0, 1, 2, 3, 4, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18},
    {0, 1, 2, 3, 4, 5, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17},
    {0, 1, 2, 3, 4, 5, 6, 8, 9, 10, 11, 12, 13, 14, 15, 16},
    {0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15},
};

#if defined(_MSC_VER) && !defined(__clang__)
#define SK_FILTER_POPCOUNT(x) __popcnt(x)
SK_AVX2_FN
#else
#define SK_FILTER_POPCOUNT(x) __builtin_popcount(x)
static __attribute__((target("avx2,popcnt"), noinline))
#endif
size_t sk_filter_wide(uint8_t *out, const uint8_t *in, size_t n, uint8_t first,
                                 uint8_t span, const uint8_t *bits, sk_filter_map map) {
    const __m256i base = _mm256_set1_epi8((char)(first - 128));
    const __m256i width = _mm256_set1_epi8((char)(span - 128));
    const __m256i low = _mm256_set1_epi8(15);
    const __m256i sign = _mm256_set1_epi8((char)-128);
    const __m128i rows = _mm_setr_epi8(1, 2, 4, 8, 16, 32, 64, -128, 1, 2, 4, 8, 16, 32, 64, -128);
    const __m256i bit = _mm256_broadcastsi128_si256(rows);
    __m256i a = _mm256_setzero_si256(), b = a;
    if (bits) {
        a = _mm256_broadcastsi128_si256(_mm_loadu_si128((const __m128i *)bits));
        b = _mm256_broadcastsi128_si256(_mm_loadu_si128((const __m128i *)(bits + 16)));
    }
    const __m256i start = _mm256_set1_epi8((char)(map.first - 128));
    const __m256i extent = _mm256_set1_epi8((char)(map.span - 128));
    const __m256i delta = _mm256_set1_epi8((char)map.delta);
    const __m256i offsets = _mm256_set_epi64x(INT64_C(0x0808080808080808), 0,
                                              INT64_C(0x0808080808080808), 0);
    const __m256i set = _mm256_set1_epi8((char)(map.op == SK_FILTER_NORMALIZE ? map.first : 0));
    const __m256i clear = _mm256_set1_epi8((char)(map.op == SK_FILTER_NORMALIZE ? map.delta : 0));
    size_t i = 0;
    // A private, already valid prefix needs no stores. Test four vectors
    // at once and restart at the first group containing a rejected byte.
    if (out == in && !bits && map.op == SK_FILTER_COPY) {
        for (; n - i >= 128; i += 128) {
            __m256i a0 = _mm256_sub_epi8(_mm256_loadu_si256((const __m256i *)(in + i)), base);
            __m256i a1 = _mm256_sub_epi8(_mm256_loadu_si256((const __m256i *)(in + i + 32)), base);
            __m256i a2 = _mm256_sub_epi8(_mm256_loadu_si256((const __m256i *)(in + i + 64)), base);
            __m256i a3 = _mm256_sub_epi8(_mm256_loadu_si256((const __m256i *)(in + i + 96)), base);
            __m256i top = _mm256_max_epi8(_mm256_max_epi8(a0, a1), _mm256_max_epi8(a2, a3));
            if (_mm256_movemask_epi8(_mm256_cmpgt_epi8(top, width))) break;
        }
    }
    size_t used = i;
    for (; i < n; i += 32) {
        __m256i v = _mm256_loadu_si256((const __m256i *)(in + i));
        v = _mm256_or_si256(_mm256_andnot_si256(clear, v), set);
        __m256i drop;
        if (bits) {
            // PSHUFB zeros lanes with the high bit set. Exactly one half
            // contributes. The high nibble names one bit in its column.
            __m256i column = _mm256_or_si256(_mm256_shuffle_epi8(a, v),
                                               _mm256_shuffle_epi8(b, _mm256_xor_si256(v, sign)));
            __m256i row = _mm256_shuffle_epi8(bit, _mm256_and_si256(_mm256_srli_epi16(v, 4), low));
            drop = _mm256_cmpeq_epi8(_mm256_and_si256(column, row), _mm256_setzero_si256());
        } else {
            drop = _mm256_cmpgt_epi8(_mm256_sub_epi8(v, base), width);
        }
        uint32_t mask = ~(uint32_t)_mm256_movemask_epi8(drop);
        if (!mask) continue;
        if (mask == UINT32_MAX && map.op == SK_FILTER_COPY) {
            _mm256_storeu_si256((__m256i *)(out + used), v);
            used += 32;
            continue;
        }
        if (map.op == SK_FILTER_FILL) v = delta;
        else if (map.op == SK_FILTER_ADD || map.op == SK_FILTER_XOR) {
            __m256i change = delta;
            if (map.span != 255) {
                __m256i skip = _mm256_cmpgt_epi8(_mm256_sub_epi8(v, start), extent);
                change = _mm256_andnot_si256(skip, delta);
            }
            v = map.op == SK_FILTER_ADD ? _mm256_add_epi8(v, change) : _mm256_xor_si256(v, change);
        }
        if (mask == UINT32_MAX) {
            _mm256_storeu_si256((__m256i *)(out + used), v);
            used += 32;
            continue;
        }
        unsigned m0 = mask & 255, m1 = (mask >> 8) & 255, m2 = (mask >> 16) & 255, m3 = mask >> 24;
        __m128i i0 = _mm_loadl_epi64((const __m128i *)sk_filter_order[m0]);
        __m128i i1 = _mm_loadl_epi64((const __m128i *)sk_filter_order[m1]);
        __m128i i2 = _mm_loadl_epi64((const __m128i *)sk_filter_order[m2]);
        __m128i i3 = _mm_loadl_epi64((const __m128i *)sk_filter_order[m3]);
        __m256i order = _mm256_set_m128i(_mm_unpacklo_epi64(i2, i3), _mm_unpacklo_epi64(i0, i1));
        __m256i packed = _mm256_shuffle_epi8(v, _mm256_add_epi8(order, offsets));
        __m128i left = _mm_loadu_si128((const __m128i *)sk_filter_merge[sk_filter_count[m0]]);
        __m128i right = _mm_loadu_si128((const __m128i *)sk_filter_merge[sk_filter_count[m2]]);
        __m256i both = _mm256_shuffle_epi8(packed, _mm256_set_m128i(right, left));
        // Both store addresses depend only on the original mask. The next
        // vector needs a single running count, independent of the stores.
        size_t half = (size_t)SK_FILTER_POPCOUNT(mask & 65535u);
        _mm_storeu_si128((__m128i *)(out + used), _mm256_castsi256_si128(both));
        _mm_storeu_si128((__m128i *)(out + used + half), _mm256_extracti128_si256(both, 1));
        used += (size_t)SK_FILTER_POPCOUNT(mask);
    }
    _mm256_zeroupper();
    return used;
}
#endif

// A complement is a single wrapping interval in unsigned byte arithmetic.
// Clipping the endpoints first also covers extreme signed captured bounds.
SK_INLINE size_t sk_filter_bytes(uint8_t *out, const uint8_t *in, size_t n, int64_t lo,
                                  int64_t hi, bool inside, const uint8_t *bits, sk_filter_map map) {
    if (!n) return 0;
    if (lo > hi) {
        if (inside) return 0;
        lo = 0; hi = 255; inside = true;
    }
    if (!inside && lo == 0 && hi == 255) return 0;
    uint8_t first = (uint8_t)(inside ? lo : hi + 1);
    uint8_t span = (uint8_t)(inside ? hi - lo : 254 - (hi - lo));
    size_t i = 0, used = 0;
#ifdef SK_FILTER_AVX2
    if (n >= 64 && sk_filter_supported()) {
        i = n & ~(size_t)31;
        used = sk_filter_wide(out, in, i, first, span, bits, map);
    }
#elif defined(SK_FILTER_NEON)
    static const uint8_t weights[8] = {1, 2, 4, 8, 16, 32, 64, 128};
    uint8x8_t row = vld1_u8(weights);
    uint8x16x2_t columns = {{vdupq_n_u8(0), vdupq_n_u8(0)}};
    if (bits) columns = vld1q_u8_x2(bits);
    for (; n - i >= 16; i += 16) {
        uint8x16_t v = vld1q_u8(in + i), keep;
        if (map.op == SK_FILTER_NORMALIZE)
            v = vorrq_u8(vbicq_u8(v, vdupq_n_u8(map.delta)), vdupq_n_u8(map.first));
        if (bits) {
            uint8x16_t index = vorrq_u8(vandq_u8(v, vdupq_n_u8(15)),
                                         vandq_u8(vshrq_n_u8(v, 3), vdupq_n_u8(16)));
            uint8x16_t shift = vandq_u8(vshrq_n_u8(v, 4), vdupq_n_u8(7));
            keep = vtstq_u8(vqtbl2q_u8(columns, index), vshlq_u8(vdupq_n_u8(1), vreinterpretq_s8_u8(shift)));
        } else {
            keep = vcleq_u8(vsubq_u8(v, vdupq_n_u8(first)), vdupq_n_u8(span));
        }
        uint8_t a = vaddv_u8(vand_u8(vget_low_u8(keep), row));
        uint8_t b = vaddv_u8(vand_u8(vget_high_u8(keep), row));
        if (!(a | b)) continue;
        if (map.op == SK_FILTER_FILL) v = vdupq_n_u8(map.delta);
        else if (map.op == SK_FILTER_ADD || map.op == SK_FILTER_XOR) {
            uint8x16_t change = vdupq_n_u8(map.delta);
            if (map.span != 255) {
                uint8x16_t offset = vsubq_u8(v, vdupq_n_u8(map.first));
                change = vandq_u8(change, vcleq_u8(offset, vdupq_n_u8(map.span)));
            }
            v = map.op == SK_FILTER_ADD ? vaddq_u8(v, change) : veorq_u8(v, change);
        }
        if ((a & b) == 255) {
            vst1q_u8(out + used, v);
            used += 16;
            continue;
        }
        vst1_u8(out + used, vtbl1_u8(vget_low_u8(v), vld1_u8(sk_filter_order[a])));
        used += sk_filter_count[a];
        vst1_u8(out + used, vtbl1_u8(vget_high_u8(v), vld1_u8(sk_filter_order[b])));
        used += sk_filter_count[b];
    }
#endif
    for (; i < n; ++i) {
        uint8_t x = in[i];
        if (map.op == SK_FILTER_NORMALIZE) x = (uint8_t)((x & ~map.delta) | map.first);
        unsigned keep = bits ? (bits[(x & 15) | ((x & 128) >> 3)] >> ((x >> 4) & 7)) & 1
                             : (uint8_t)(x - first) <= span;
        uint8_t delta = (uint8_t)(x - map.first) <= map.span ? map.delta : 0;
        out[used] = map.op == SK_FILTER_FILL ? map.delta : map.op == SK_FILTER_ADD ?
                    (uint8_t)(x + delta) : map.op == SK_FILTER_XOR ? (uint8_t)(x ^ delta) : x;
        used += keep;
    }
    return used;
}

// Arbitrary non-affine maps use two small tables and no unpredictable branch.
SK_INLINE size_t sk_filter_table(uint8_t *out, const uint8_t *in, size_t n,
                                  const uint8_t *keep, const uint8_t *values) {
    size_t used = 0;
    for (size_t i = 0; i < n; ++i) {
        uint8_t x = in[i];
        out[used] = values[x];
        used += keep[x];
    }
    return used;
}
