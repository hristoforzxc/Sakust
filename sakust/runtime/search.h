#if (defined(__SSE2__) || defined(_M_X64)) && !defined(SK_SEARCH_SCALAR)
#include <emmintrin.h>
#define SK_SEARCH_VECTOR 1
static unsigned sk_search_low_bit(unsigned mask) {
#ifdef _MSC_VER
    unsigned long index;
    _BitScanForward(&index, mask);
    return (unsigned)index;
#else
    return (unsigned)__builtin_ctz(mask);
#endif
}
#endif

// Offsets are relative to the view. The start may come from an untrusted Int
// and must be checked before narrowing to size_t on wasm32.
SK_INLINE int64_t sk_search_byte(sk_string data, int64_t value, int64_t start) {
    if (value < 0 || value > 255 || start < 0 || (uint64_t)start >= data.length) return -1;
    size_t remain = data.length - (size_t)start;
#ifdef SK_SEARCH_VECTOR
    // Many field separators sit near the cursor. Avoid the out-of-line
    // memchr for a match entirely within the first 16 bytes.
    if (remain >= 16) {
        __m128i prefix = _mm_loadu_si128((const __m128i *)(data.data + (size_t)start));
        unsigned mask = (unsigned)_mm_movemask_epi8(_mm_cmpeq_epi8(prefix, _mm_set1_epi8((char)value)));
        if (mask) return start + sk_search_low_bit(mask);
        start += 16;
        remain -= 16;
    }
#endif
    const char *found = memchr(data.data + (size_t)start, (int)value, remain);
    return found ? (int64_t)((uintptr_t)found - (uintptr_t)data.data) : -1;
}

// Two overlapping loads cover 8..16 bytes. memcpy keeps both reads valid
// for unaligned slices, including the last byte before an unmapped page.
SK_INLINE bool sk_search_equal(const char *a, const char *b, size_t size) {
    if (size >= 8 && size <= 16) {
        uint64_t x, y, z, w;
        memcpy(&x, a, 8);
        memcpy(&y, b, 8);
        memcpy(&z, a + (size - 8), 8);
        memcpy(&w, b + (size - 8), 8);
        return ((x ^ y) | (z ^ w)) == 0;
    }
    return !memcmp(a, b, size);
}

// Short literals have bounded verification cost. On x86-64 check both ends
// of 16 candidates at once, without reading past either logical slice.
SK_INLINE size_t sk_search_short(const char *data, size_t count, const char *needle, size_t size) {
    size_t i = 0;
#ifdef SK_SEARCH_VECTOR
    const __m128i first = _mm_set1_epi8(needle[0]);
    const __m128i last = _mm_set1_epi8(needle[size - 1]);
    // The high half of loadl is zero. Exclude those lanes explicitly for
    // binary needles ending in NUL. The shift then leaves exactly count bits.
    if (count < 8 && count + size - 1 >= 8) {
        const char *tail = data + (count + size - 9);
        __m128i a = _mm_loadl_epi64((const __m128i *)data);
        __m128i b = _mm_loadl_epi64((const __m128i *)tail);
        unsigned begins = (unsigned)_mm_movemask_epi8(_mm_cmpeq_epi8(first, a));
        unsigned ends = (unsigned)_mm_movemask_epi8(_mm_cmpeq_epi8(last, b));
        unsigned mask = begins & ((ends & 255) >> (8 - count));
        while (mask) {
            unsigned bit = sk_search_low_bit(mask);
            if (sk_search_equal(data + bit, needle, size)) return bit;
            mask &= mask - 1;
        }
        return count;
    }
    // Fewer than 16 starts may still span a full vector of text. Align the
    // last 'count' end bits with the first 'count' start bits. The two loads
    // stay inside the supplied view, even when it ends exactly at a page.
    if (count < 16 && count + size - 1 >= 16) {
        const char *tail = data + (count + size - 17);
        __m128i a = _mm_loadu_si128((const __m128i *)data);
        __m128i b = _mm_loadu_si128((const __m128i *)tail);
        unsigned begins = (unsigned)_mm_movemask_epi8(_mm_cmpeq_epi8(first, a));
        unsigned ends = (unsigned)_mm_movemask_epi8(_mm_cmpeq_epi8(last, b));
        unsigned mask = begins & (ends >> (16 - count));
        while (mask) {
            unsigned bit = sk_search_low_bit(mask);
            if (sk_search_equal(data + bit, needle, size)) return bit;
            mask &= mask - 1;
        }
        return count;
    }
    // A missing final byte rules out all 64 starts. If it occurs, check
    // the corresponding first bytes before falling through to ordered
    // verification. The furthest read is at i + size - 1 + 63.
    for (; count - i >= 64; i += 64) {
        const char *p = data + i, *q = p + size - 1;
        __m128i a = _mm_cmpeq_epi8(last, _mm_loadu_si128((const __m128i *)q));
        __m128i b = _mm_cmpeq_epi8(last, _mm_loadu_si128((const __m128i *)(q + 16)));
        __m128i c = _mm_cmpeq_epi8(last, _mm_loadu_si128((const __m128i *)(q + 32)));
        __m128i d = _mm_cmpeq_epi8(last, _mm_loadu_si128((const __m128i *)(q + 48)));
        if (!_mm_movemask_epi8(_mm_or_si128(_mm_or_si128(a, b), _mm_or_si128(c, d)))) continue;
        a = _mm_and_si128(a, _mm_cmpeq_epi8(first, _mm_loadu_si128((const __m128i *)p)));
        b = _mm_and_si128(b, _mm_cmpeq_epi8(first, _mm_loadu_si128((const __m128i *)(p + 16))));
        c = _mm_and_si128(c, _mm_cmpeq_epi8(first, _mm_loadu_si128((const __m128i *)(p + 32))));
        d = _mm_and_si128(d, _mm_cmpeq_epi8(first, _mm_loadu_si128((const __m128i *)(p + 48))));
        if (_mm_movemask_epi8(_mm_or_si128(_mm_or_si128(a, b), _mm_or_si128(c, d)))) break;
    }
    if (i == count) return count;
    if (count >= 16 && count - i < 16) i = count - 16;
    // Cover a partial tail with the final full vector. Rechecking a few
    // rejected positions is cheaper than up to 15 scalar searches on runs.
    while (count >= 16) {
        __m128i a = _mm_loadu_si128((const __m128i *)(data + i));
        __m128i b = _mm_loadu_si128((const __m128i *)(data + i + size - 1));
        unsigned mask = (unsigned)_mm_movemask_epi8(_mm_and_si128(
            _mm_cmpeq_epi8(first, a), _mm_cmpeq_epi8(last, b)));
        while (mask) {
            unsigned bit = sk_search_low_bit(mask);
            if (sk_search_equal(data + i + bit, needle, size)) return i + bit;
            mask &= mask - 1;
        }
        if (count - i == 16) return count;
        i = count - i < 32 ? count - 16 : i + 16;
    }
#endif
    while (i < count) {
        if (data[i] == needle[0] && data[i + size - 1] == needle[size - 1] &&
                sk_search_equal(data + i, needle, size)) return i;
        ++i;
    }
    return count;
}

// Critical factorization for Crochemore and Perrin's Two-Way algorithm.
// 'cut' is the start of the maximal suffix, avoiding a -1 size_t sentinel.
static size_t sk_search_suffix(const unsigned char *p, size_t n, bool reverse, size_t *period) {
    size_t cut = 0, next = 1, equal = 0, step = 1;
    while (equal < n - next) {
        unsigned a = p[cut + equal], b = p[next + equal];
        if (a == b) {
            if (++equal == step) {
                next += step;
                equal = 0;
            }
        } else if ((b > a) != reverse) {
            cut = next++;
            step = 1;
            equal = 0;
        } else {
            next += equal + 1;
            step = next - cut;
            equal = 0;
        }
    }
    *period = step;
    return cut;
}

static size_t sk_search_long(const char *data, size_t count, const char *needle, size_t size) {
    size_t period, other_period;
    const unsigned char *p = (const unsigned char *)needle;
    size_t cut = sk_search_suffix(p, size, false, &period);
    size_t other = sk_search_suffix(p, size, true, &other_period);
    if (other > cut) {
        cut = other;
        period = other_period;
    }
    size_t overlap = 0;
    if (period <= size - cut && !memcmp(needle, needle + period, cut)) {
        overlap = size - period;
    } else {
        period = cut > size - cut ? cut : size - cut;
    }
    size_t pos = 0, known = 0;
    while (pos < count) {
        size_t j = cut > known ? cut : known;
        while (j < size && data[pos + j] == needle[j]) ++j;
        if (j < size) {
            pos += j - cut + 1;
            known = 0;
            continue;
        }
        j = cut;
        while (j > known && data[pos + j - 1] == needle[j - 1]) --j;
        if (j <= known) return pos;
        pos += period;
        known = overlap;
    }
    return count;
}

SK_INLINE int64_t sk_search_find_bytes(sk_string data, sk_string needle, int64_t start) {
    if (start < 0 || (uint64_t)start > data.length) return -1;
    if (!needle.length) return start;
    if (needle.length == 1) return sk_search_byte(data, (unsigned char)needle.data[0], start);
    size_t available = data.length - (size_t)start;
    if (needle.length > available) return -1;
    size_t count = available - needle.length + 1;
    const char *begin = data.data + (size_t)start;
    size_t offset = needle.length <= 32
        ? sk_search_short(begin, count, needle.data, needle.length)
        : sk_search_long(begin, count, needle.data, needle.length);
    return offset == count ? -1 : start + (int64_t)offset;
}
