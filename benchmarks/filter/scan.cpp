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

// Hand-written reference compiled only in the explicit AVX2 build.
struct Order {
    uint8_t lanes[256][8]{};
    uint8_t length[256]{};
    constexpr Order() {
        for (unsigned m = 0; m < 256; ++m) {
            for (unsigned j = 0; j < 8; ++j) {
                if (m & (1u << j)) lanes[m][length[m]++] = static_cast<uint8_t>(j);
            }
        }
    }
};
static constexpr Order order{};

static inline __m128i control(unsigned m) {
    __m128i left = _mm_loadl_epi64(reinterpret_cast<const __m128i *>(order.lanes[m & 255]));
    __m128i right = _mm_loadl_epi64(reinterpret_cast<const __m128i *>(order.lanes[m >> 8]));
    return _mm_unpacklo_epi64(left, _mm_add_epi8(right, _mm_set1_epi8(8)));
}

static size_t wide(uint8_t *p, size_t n, int op) {
    size_t used = 0;
    int lo = op == 0 ? 32 : op == 1 ? 1 : op == 2 ? 48 : 97;
    int span = op == 0 ? 94 : op == 1 ? 254 : op == 2 ? 9 : 25;
    auto first = _mm256_set1_epi8(static_cast<char>(lo - 128));
    auto width = _mm256_set1_epi8(static_cast<char>(span - 128));
    auto lower = _mm256_set1_epi8(op == 3 ? 32 : 0);
    auto adjust = _mm256_set1_epi8(op == 2 ? 48 : 0);
    for (size_t i = 0; i < n; i += 32) {
        auto v = _mm256_loadu_si256(reinterpret_cast<const __m256i *>(p + i));
        v = _mm256_or_si256(v, lower);
        auto drop = _mm256_cmpgt_epi8(_mm256_sub_epi8(v, first), width);
        unsigned m = ~static_cast<unsigned>(_mm256_movemask_epi8(drop));
        if (!m) continue;
        v = _mm256_sub_epi8(v, adjust);
        if (m == UINT32_MAX) {
            _mm256_storeu_si256(reinterpret_cast<__m256i *>(p + used), v);
            used += 32;
            continue;
        }
        auto idx = _mm256_set_m128i(control(m >> 16), control(m & 65535));
        auto pack = _mm256_shuffle_epi8(v, idx);
        auto a = _mm256_castsi256_si128(pack), b = _mm256_extracti128_si256(pack, 1);
        _mm_storel_epi64(reinterpret_cast<__m128i *>(p + used), a);
        used += order.length[m & 255];
        _mm_storel_epi64(reinterpret_cast<__m128i *>(p + used), _mm_srli_si128(a, 8));
        used += order.length[(m >> 8) & 255];
        _mm_storel_epi64(reinterpret_cast<__m128i *>(p + used), b);
        used += order.length[(m >> 16) & 255];
        _mm_storel_epi64(reinterpret_cast<__m128i *>(p + used), _mm_srli_si128(b, 8));
        used += order.length[m >> 24];
    }
    return used;
}
#endif

// Compact to the start of the same buffer. A rejected byte is overwritten
// by the next candidate. The output cursor never passes the input cursor.
static size_t compact(uint8_t *data, size_t n, int op) {
    size_t used = 0;
#ifdef BAND_AVX2
    size_t prefix = n & ~size_t(31);
    used = wide(data, prefix, op);
#else
    size_t prefix = 0;
#endif
    switch (op) {
    case 0:
        for (size_t i = prefix; i < n; ++i) {
            unsigned x = data[i];
            data[used] = static_cast<uint8_t>(x);
            used += x - 32 < 95;
        }
        break;
    case 1:
        for (size_t i = prefix; i < n; ++i) {
            uint8_t x = data[i];
            data[used] = x;
            used += x != 0;
        }
        break;
    case 2:
        for (size_t i = prefix; i < n; ++i) {
            unsigned x = data[i] - 48u;
            data[used] = static_cast<uint8_t>(x);
            used += x < 10;
        }
        break;
    default:
        for (size_t i = prefix; i < n; ++i) {
            unsigned x = data[i] | 32u;
            data[used] = static_cast<uint8_t>(x);
            used += x - 97 < 26;
        }
    }
    return used;
}

int main(int argc, char **argv) {
    if (argc != 3) return 2;
    int op;
    if (std::strcmp(argv[2], "printable") == 0) op = 0;
    else if (std::strcmp(argv[2], "nonzero") == 0) op = 1;
    else if (std::strcmp(argv[2], "digits") == 0) op = 2;
    else if (std::strcmp(argv[2], "letters") == 0) op = 3;
    else return 2;
#ifdef _WIN32
    if (_setmode(_fileno(stdout), _O_BINARY) == -1) return 1;
#endif
    FILE *file = std::fopen(argv[1], "rb");
    if (!file) return 1;
    std::array<uint8_t, 65536> data;
    int status = 0;
    for (;;) {
        size_t n = std::fread(data.data(), 1, data.size(), file);
        if (std::ferror(file)) { status = 1; break; }
        if (!n) break;
        size_t used = compact(data.data(), n, op);
        if (std::fwrite(data.data(), 1, used, stdout) != used) { status = 1; break; }
    }
    if (std::fclose(file) || std::fflush(stdout)) return 1;
    return status;
}
