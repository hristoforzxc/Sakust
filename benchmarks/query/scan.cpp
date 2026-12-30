#include <array>
#include <cstdint>
#include <cstdio>
#include <cstring>
#ifdef _WIN32
#include <fcntl.h>
#include <io.h>
#endif
#ifdef BAND_AVX2
#include <immintrin.h>
#endif

struct Query {
    int op;
    uint8_t table[256]{};
    uint8_t columns[16]{};

    explicit Query(int mode) : op(mode) {
        for (unsigned x = 0; x < 128; ++x) {
            bool space = x == 9 || x == 10 || x == 13;
            if (op == 0) table[x] = space || x == 44 || x == 58 || x == 59 || x == 124;
            if (op == 1) table[x] = (x | 32u) - 97 < 26 || x - 48 < 10 || x == 45 || x == 46 || x == 95 || x == 126;
            if (op == 2) table[x] = x == 0;
            if (op == 3) table[x] = space || x - 32 < 95;
            columns[x % 16] |= static_cast<uint8_t>(table[x] << (x / 16));
        }
    }

    uint64_t inspect(const uint8_t *p, size_t n) const {
        if (op == 2) return std::memchr(p, 0, n) != nullptr;
        uint64_t count = 0;
        size_t i = 0;
#ifdef BAND_AVX2
        const auto cols = _mm256_broadcastsi128_si256(_mm_loadu_si128(reinterpret_cast<const __m128i *>(columns)));
        const auto bits = _mm256_broadcastsi128_si256(_mm_setr_epi8(1,2,4,8,16,32,64,-128,0,0,0,0,0,0,0,0));
        const auto zero = _mm256_setzero_si256();
        auto sum = zero;
        for (; n - i >= 32; i += 32) {
            auto x = _mm256_loadu_si256(reinterpret_cast<const __m256i *>(p + i));
            auto indices = _mm256_and_si256(_mm256_srli_epi16(x, 4), _mm256_set1_epi8(15));
            auto matches = _mm256_and_si256(_mm256_shuffle_epi8(cols, x), _mm256_shuffle_epi8(bits, indices));
            auto miss = _mm256_cmpeq_epi8(matches, zero);
            if (op == 3) {
                if (_mm256_movemask_epi8(miss)) return 0;
            } else {
                auto flags = _mm256_andnot_si256(miss, _mm256_set1_epi8(1));
                sum = _mm256_add_epi64(sum, _mm256_sad_epu8(flags, zero));
            }
        }
        uint64_t lanes[4];
        std::memcpy(lanes, &sum, sizeof(lanes));
        count = lanes[0] + lanes[1] + lanes[2] + lanes[3];
#endif
        if (op == 3) {
            for (; i < n; ++i) if (!table[p[i]]) return 0;
            return 1;
        }
        for (; i < n; ++i) count += table[p[i]];
        return count;
    }
};

int main(int argc, char **argv) {
    if (argc != 3) return 2;
    int op;
    if (std::strcmp(argv[2], "separators") == 0) op = 0;
    else if (std::strcmp(argv[2], "unreserved") == 0) op = 1;
    else if (std::strcmp(argv[2], "any") == 0) op = 2;
    else if (std::strcmp(argv[2], "all") == 0) op = 3;
    else return 2;
#ifdef _WIN32
    if (_setmode(_fileno(stdout), _O_BINARY) == -1) return 1;
#endif
    FILE *file = std::fopen(argv[1], "rb");
    if (!file) return 1;
    const Query query(op);
    std::array<uint8_t, 65536> data;
    unsigned long long blocks = 0, total = 0, weighted = 0;
    for (;;) {
        size_t n = std::fread(data.data(), 1, data.size(), file);
        if (std::ferror(file)) { std::fclose(file); return 1; }
        if (!n) break;
        auto value = query.inspect(data.data(), n);
        ++blocks;
        total += value;
        weighted += value * blocks;
    }
    if (std::fclose(file)) return 1;
    if (std::printf("%llu\t%llu\t%llu\n", blocks, total, weighted) < 0 || std::fflush(stdout)) return 1;
    return 0;
}
