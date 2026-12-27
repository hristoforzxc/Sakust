#include <array>
#include <cstdint>
#include <cstdio>
#include <cstring>
#ifdef _WIN32
#include <fcntl.h>
#include <io.h>
#endif

int main(int argc, char **argv) {
    if (argc != 3) return 2;
    int op;
    if (std::strcmp(argv[2], "lower") == 0) op = 0;
    else if (std::strcmp(argv[2], "square") == 0) op = 1;
    else if (std::strcmp(argv[2], "invert") == 0) op = 2;
    else if (std::strcmp(argv[2], "negative") == 0) op = 3;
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
        switch (op) {
        case 0:
            for (size_t i = 0; i < n; ++i) {
                unsigned x = data[i];
                data[i] = static_cast<uint8_t>(x >= 65 && x <= 90 ? x + 32 : x);
            }
            break;
        case 1:
            for (size_t i = 0; i < n; ++i) {
                unsigned x = data[i];
                data[i] = static_cast<uint8_t>(x * x / 255);
            }
            break;
        case 2:
            for (size_t i = 0; i < n; ++i) data[i] ^= 255;
            break;
        default:
            for (size_t i = 0; i < n; ++i) {
                unsigned x = data[i];
                data[i] = static_cast<uint8_t>(255 - x * x / 255);
            }
        }
        if (std::fwrite(data.data(), 1, n, stdout) != n) { status = 1; break; }
    }
    if (std::fclose(file) || std::fflush(stdout)) return 1;
    return status;
}
