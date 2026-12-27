#include <array>
#include <charconv>
#include <cstdint>
#include <cstdio>
#include <cstring>
#ifdef BAND_AVX2
#include <immintrin.h>
#elif defined(BAND_SSE2)
#include <emmintrin.h>
#endif
#ifdef _WIN32
#include <fcntl.h>
#include <io.h>
#endif

static bool byte(const char *s, uint8_t &out) {
    const char *end = s + std::strlen(s);
    auto r = std::from_chars(s, end, out);
    return r.ec == std::errc{} && r.ptr == end;
}

int main(int argc, char **argv) {
#ifdef _WIN32
    if (_setmode(_fileno(stdout), _O_BINARY) == -1) return 1;
#endif
    uint8_t low, high;
    if (argc != 4 || !byte(argv[2], low) || !byte(argv[3], high) || low > high) return 2;
    FILE *file = std::fopen(argv[1], "rb");
    if (!file) return 1;
    std::array<uint8_t, 65536> data;
    int64_t count = 0, sum = 0;
    for (;;) {
        auto n = std::fread(data.data(), 1, data.size(), file);
        if (std::ferror(file)) return 1;
        if (!n) break;
        count += n;
        int64_t block = 0;
        size_t i = 0;
#ifdef BAND_AVX2
        auto zero = _mm256_setzero_si256();
        auto base = _mm256_set1_epi8(static_cast<char>(low - 128));
        auto span = _mm256_set1_epi8(static_cast<char>(high - low - 128));
        auto sums = zero;
        if (low == 0 && high == 255) {
            for (; n - i >= 32; i += 32) {
                auto v = _mm256_loadu_si256(reinterpret_cast<const __m256i *>(data.data() + i));
                sums = _mm256_add_epi64(sums, _mm256_sad_epu8(v, zero));
            }
        } else {
            for (; n - i >= 32; i += 32) {
                auto v = _mm256_loadu_si256(reinterpret_cast<const __m256i *>(data.data() + i));
                auto drop = _mm256_cmpgt_epi8(_mm256_sub_epi8(v, base), span);
                sums = _mm256_add_epi64(sums, _mm256_sad_epu8(_mm256_andnot_si256(drop, v), zero));
            }
        }
        int64_t lanes[4];
        std::memcpy(lanes, &sums, sizeof(lanes));
        block = lanes[0] + lanes[1] + lanes[2] + lanes[3];
#elif defined(BAND_SSE2)
        auto zero = _mm_setzero_si128();
        auto base = _mm_set1_epi8(static_cast<char>(low - 128));
        auto span = _mm_set1_epi8(static_cast<char>(high - low - 128));
        auto sums = zero;
        for (; n - i >= 16; i += 16) {
            auto v = _mm_loadu_si128(reinterpret_cast<const __m128i *>(data.data() + i));
            auto drop = _mm_cmpgt_epi8(_mm_sub_epi8(v, base), span);
            sums = _mm_add_epi64(sums, _mm_sad_epu8(_mm_andnot_si128(drop, v), zero));
        }
        block = _mm_cvtsi128_si64(sums) + _mm_cvtsi128_si64(_mm_srli_si128(sums, 8));
#endif
        for (; i < n; ++i) {
            auto x = data[i];
            if (x >= low && x <= high) block += x;
        }
        sum += block;
    }
    if (std::fclose(file)) return 1;
    std::printf("%lld\t%lld\n", (long long)count, (long long)sum);
}
