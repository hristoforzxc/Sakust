// Pack all retained bytes into a single reserved allocation.
#include <algorithm>
#include <array>
#include <charconv>
#include <cstdio>
#include <cstring>
#include <vector>
#ifdef _WIN32
#include <fcntl.h>
#include <io.h>
#endif

int main(int argc, char **argv) {
    if (argc != 4) return 2;
    size_t take;
    if (std::strcmp(argv[2], "none") == 0) take = 0;
    else if (std::strcmp(argv[2], "sparse") == 0) take = 24;
    else if (std::strcmp(argv[2], "page") == 0) take = 4096;
    else if (std::strcmp(argv[2], "dense") == 0) take = 61440;
    else return 2;
    size_t size = 0;
    const char *last = argv[3] + std::strlen(argv[3]);
    const auto parsed = std::from_chars(argv[3], last, size);
    if (parsed.ec != std::errc{} || parsed.ptr != last || size > 67108864) return 2;
#ifdef _WIN32
    if (_setmode(_fileno(stdout), _O_BINARY) == -1) return 1;
#endif
    FILE *file = std::fopen(argv[1], "rb");
    if (!file) return 1;
    std::vector<unsigned char> saved;
    saved.reserve(((size + 65535) / 65536) * take);
    std::array<unsigned char, 65536> data;
    size_t total = 0, check = 0;
    for (;;) {
        size_t n = std::fread(data.data(), 1, data.size(), file);
        if (!n) break;
        total += n;
        if (total > size) break;
        const size_t first = data[0];
        check += first + data[n - 1];
        if (take) {
            const size_t start = n > 256 ? first + 1 : 0;
            const size_t stop = std::min(n, start + take);
            saved.insert(saved.end(), data.data() + start, data.data() + stop);
        }
    }
    bool failed = std::ferror(file) != 0;
    if (std::fclose(file) || failed || total != size) return 1;
    if (std::printf("%zu %zu\n", total, check) < 0) return 1;
    size_t end = saved.size();
    while (end) {
        const size_t start = ((end - 1) / take) * take;
        if (std::fwrite(saved.data() + start, 1, end - start, stdout) != end - start) return 1;
        end = start;
    }
    return std::fflush(stdout) == 0 ? 0 : 1;
}
