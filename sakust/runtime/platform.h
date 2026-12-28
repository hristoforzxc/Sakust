static void sk_free_program_arguments(void) {
#ifdef _WIN32
    // POSIX and WASI borrow argv; wmain creates new UTF-8 buffers.
    for (int64_t i = 0; i < sk_program_argc; ++i) free((void *)sk_program_argv[i].data);
#endif
    free(sk_program_argv);
}

static FILE *sk_open(sk_string path, bool write) {
#ifdef _WIN32
    wchar_t *name = sk_wide_from_utf8(path);
    FILE *file = name ? _wfopen(name, write ? L"wb" : L"rb") : NULL;
#else
    // A path may be a slice without a trailing NUL.
    if (path.length == SIZE_MAX) return NULL;
    char *name = malloc(path.length + 1);
    if (!name) return NULL;
    memcpy(name, path.data, path.length);
    name[path.length] = '\0';
    FILE *file = fopen(name, write ? "wb" : "rb");
#endif
    free(name);
    return file;
}

// Check the shortest UTF-8 encoding of scalar values U+0000..U+10FFFF.
// The text reader diagnoses embedded NUL separately.
static bool sk_valid_utf8(const char *data, size_t length) {
    const unsigned char *bytes = (const unsigned char *)data;
    size_t i = 0;
    while (i < length) {
        while (length - i >= 8) {
            uint64_t chunk;
            memcpy(&chunk, bytes + i, sizeof(chunk));
            if (chunk & UINT64_C(0x8080808080808080)) break;
            i += 8;
        }
        if (i == length) break;
        unsigned char lead = bytes[i++];
        if (lead < 0x80) continue;
        if (lead < 0xc2 || lead > 0xf4) return false;
        if (lead < 0xe0) {
            if (i == length || (bytes[i++] & 0xc0) != 0x80) return false;
            continue;
        }
        size_t extra = lead < 0xf0 ? 2 : 3;
        if (length - i < extra) return false;
        if ((lead == 0xe0 && bytes[i] < 0xa0) || (lead == 0xed && bytes[i] >= 0xa0) ||
            (lead == 0xf0 && bytes[i] < 0x90) || (lead == 0xf4 && bytes[i] >= 0x90)) return false;
        for (size_t j = 0; j < extra; ++j) {
            if ((bytes[i++] & 0xc0) != 0x80) return false;
        }
    }
    return true;
}

// Check a complete span in one pass. Sakust text cannot contain NUL.
static bool sk_valid_text(const char *s, size_t n) {
    size_t i = 0;
#ifdef SK_TEXT_SSE2
    // Skip a run of nonzero ASCII. No pending scalar crosses this prefix.
    while (n - i >= 64) {
        __m128i a = _mm_loadu_si128((const __m128i *)(s + i));
        __m128i b = _mm_loadu_si128((const __m128i *)(s + i + 16));
        __m128i c = _mm_loadu_si128((const __m128i *)(s + i + 32));
        __m128i d = _mm_loadu_si128((const __m128i *)(s + i + 48));
        __m128i lo = _mm_min_epu8(_mm_min_epu8(a, b), _mm_min_epu8(c, d));
        __m128i hi = _mm_or_si128(_mm_or_si128(a, b), _mm_or_si128(c, d));
        if (_mm_movemask_epi8(_mm_or_si128(hi, _mm_cmpeq_epi8(lo, _mm_setzero_si128())))) break;
        i += 64;
    }
    unsigned carry = 0;
    while (n - i >= 16) {
        __m128i v = _mm_loadu_si128((const __m128i *)(s + i));
        unsigned multi = (unsigned)_mm_movemask_epi8(v);
        if (_mm_movemask_epi8(_mm_cmpeq_epi8(v, _mm_setzero_si128()))) return false;
        if (multi || carry) {
            // Signed comparisons on bytes with the high bit set. Every lead
            // requests one, two or three continuation bytes, including those
            // due at the beginning of the next vector.
            unsigned cont = (unsigned)_mm_movemask_epi8(_mm_cmpgt_epi8(_mm_set1_epi8(-64), v));
            unsigned lead = multi ^ cont;
            unsigned three = multi & (unsigned)_mm_movemask_epi8(_mm_cmpgt_epi8(v, _mm_set1_epi8(-33)));
            unsigned four = multi & (unsigned)_mm_movemask_epi8(_mm_cmpgt_epi8(v, _mm_set1_epi8(-17)));
            unsigned want = carry | (lead << 1) | (three << 2) | (four << 3);
            if ((want & 65535) != cont) return false;
            carry = want >> 16;
            // Legal leads are C2..F4. E0, ED, F0 and F4 also restrict the
            // second byte to exclude overlong forms, surrogates and > U+10FFFF.
            __m128i bad = _mm_or_si128(_mm_cmpgt_epi8(_mm_set1_epi8(-62), v),
                                       _mm_cmpgt_epi8(v, _mm_set1_epi8(-12)));
            if (lead & (unsigned)_mm_movemask_epi8(bad)) return false;
            __m128i special = _mm_or_si128(
                _mm_or_si128(_mm_cmpeq_epi8(v, _mm_set1_epi8(-32)), _mm_cmpeq_epi8(v, _mm_set1_epi8(-19))),
                _mm_or_si128(_mm_cmpeq_epi8(v, _mm_set1_epi8(-16)), _mm_cmpeq_epi8(v, _mm_set1_epi8(-12))));
            unsigned constrained = (unsigned)_mm_movemask_epi8(special);
            while (constrained) {
                size_t at = i + sk_text_first_bit(constrained);
                if (at + 1 == n) return false;
                unsigned first = (unsigned char)s[at], next = (unsigned char)s[at + 1];
                if ((first == 0xe0 && next < 0xa0) || (first == 0xed && next >= 0xa0) ||
                    (first == 0xf0 && next < 0x90) || (first == 0xf4 && next >= 0x90)) return false;
                constrained &= constrained - 1;
            }
        }
        i += 16;
    }
    while (carry) {
        if (i == n || (s[i] & 0xc0) != 0x80) return false;
        ++i;
        carry >>= 1;
    }
#elif defined(SK_TEXT_NEON)
    const uint8x16_t zero = vdupq_n_u8(0), one = vdupq_n_u8(1);
    const uint8x16_t c0 = vdupq_n_u8(0xc0), e0 = vdupq_n_u8(0xe0), f0 = vdupq_n_u8(0xf0);
    const uint8x16_t f4 = vdupq_n_u8(0xf4), a0 = vdupq_n_u8(0xa0), x90 = vdupq_n_u8(0x90);
    uint8x16_t prev = zero;
    for (; n - i >= 16; i += 16) {
        uint8x16_t v = vld1q_u8((const uint8_t *)s + i);
        // v | (v - 1) has a high bit for NUL or non-ASCII. Also check
        // prev so a truncated sequence cannot be followed by plain ASCII.
        if (vmaxvq_u8(vorrq_u8(prev, vorrq_u8(v, vsubq_u8(v, one)))) >= 128) {
            uint8x16_t p1 = vextq_u8(prev, v, 15);
            uint8x16_t p2 = vextq_u8(prev, v, 14);
            uint8x16_t p3 = vextq_u8(prev, v, 13);
            uint8x16_t required = vorrq_u8(vcgeq_u8(p1, c0), vorrq_u8(vcgeq_u8(p2, e0), vcgeq_u8(p3, f0)));
            uint8x16_t actual = vceqq_u8(vandq_u8(v, c0), vdupq_n_u8(0x80));
            uint8x16_t bad = vorrq_u8(veorq_u8(required, actual), vceqq_u8(v, zero));
            bad = vorrq_u8(bad, vorrq_u8(vcgtq_u8(v, f4), vcltq_u8(vsubq_u8(v, c0), vdupq_n_u8(2))));
            bad = vorrq_u8(bad, vandq_u8(vceqq_u8(p1, e0), vcltq_u8(v, a0)));
            bad = vorrq_u8(bad, vandq_u8(vceqq_u8(p1, vdupq_n_u8(0xed)), vcgeq_u8(v, a0)));
            bad = vorrq_u8(bad, vandq_u8(vceqq_u8(p1, f0), vcltq_u8(v, x90)));
            bad = vorrq_u8(bad, vandq_u8(vceqq_u8(p1, f4), vcgeq_u8(v, x90)));
            if (vmaxvq_u8(bad)) return false;
        }
        prev = v;
    }
    // Repeat the last multibyte scalar in the scalar tail. This also
    // catches missing continuations for inputs ending on a vector boundary.
    if (i && (unsigned char)s[i - 1] >= 0x80) {
        do { --i; } while (i && (s[i] & 0xc0) == 0x80);
    }
#endif
    return i == n || (!memchr(s + i, 0, n - i) && sk_valid_utf8(s + i, n - i));
}
