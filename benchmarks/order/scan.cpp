// Direct i64 input and output on the benchmark's little-endian x86-64 hosts.
#include <algorithm>
#include <charconv>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <numeric>
#include <vector>
#ifdef _WIN32
#include <fcntl.h>
#include <io.h>
#endif

int main(int argc, char **argv) {
    if (argc != 4) return 2;
    const bool indices = std::strcmp(argv[2], "indices") == 0;
    if (!indices && std::strcmp(argv[2], "sort") != 0) return 2;
    std::size_t count = 0;
    const char *end = argv[3] + std::strlen(argv[3]);
    auto parsed = std::from_chars(argv[3], end, count);
    if (parsed.ec != std::errc{} || parsed.ptr != end || count > 4194304) return 2;
#ifdef _WIN32
    if (_setmode(_fileno(stdout), _O_BINARY) == -1) return 1;
#endif
    std::FILE *input = std::fopen(argv[1], "rb");
    if (!input) return 1;
    std::vector<std::int64_t> values(count);
    const bool ok = (!count || std::fread(values.data(), 8, count, input) == count) &&
        std::fgetc(input) == EOF && !std::ferror(input);
    if (std::fclose(input) || !ok) return 1;
    if (indices) {
        std::vector<std::int64_t> order(count);
        std::iota(order.begin(), order.end(), std::int64_t(0));
        std::stable_sort(order.begin(), order.end(), [&](std::int64_t a, std::int64_t b) {
            return values[a] < values[b];
        });
        values.swap(order);
    } else {
        std::sort(values.begin(), values.end());
    }
    return (count && std::fwrite(values.data(), 8, count, stdout) != count) || std::fflush(stdout) != 0;
}
