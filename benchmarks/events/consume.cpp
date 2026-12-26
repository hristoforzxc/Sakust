// x86-64, little endian. Read the same 64 KiB blocks with stdio.
#include <array>
#include <charconv>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <vector>
#ifdef _WIN32
#include <fcntl.h>
#include <io.h>
#endif

struct Chat { int64_t sequence, unread, bytes; };

int main(int argc, char **argv) {
    if (argc != 3) return 2;
#ifdef _WIN32
    if (_setmode(_fileno(stdout), _O_BINARY) == -1) return 1;
#endif
    size_t count = 0;
    auto end = argv[2] + std::strlen(argv[2]);
    auto converted = std::from_chars(argv[2], end, count);
    if (converted.ec != std::errc{} || converted.ptr != end || !count || count > 32768) return 2;
    FILE *input = std::fopen(argv[1], "rb");
    if (!input) return 1;
    std::vector<Chat> chats(count);
    int64_t received = 0, skipped = 0;
    std::array<uint32_t, 16384> data;
    for (;;) {
        auto n = std::fread(data.data(), 1, sizeof(data), input);
        if (std::ferror(input) || n % 16) return 1;
        if (!n) break;
        for (size_t j = 0; j < n / 4; j += 4) {
            auto id = data[j], seq = data[j+1], kind = data[j+2], bytes = data[j+3];
            if (id >= count || !seq || kind > 2 || bytes > 16777216 || (kind == 2 && bytes)) return 1;
            auto &row = chats[id];
            if (seq <= row.sequence) {
                ++skipped;
                continue;
            }
            ++received;
            row.sequence = seq;
            row.bytes += bytes;
            if (kind == 0) ++row.unread;
            else if (kind == 2) row.unread = 0;
        }
    }
    if (std::fclose(input)) return 1;
    int64_t active = 0, unread = 0, traffic = 0, watermark = 0;
    for (size_t i = 0; i < count; ++i) {
        auto &row = chats[i];
        active += row.sequence > 0;
        unread += row.unread;
        traffic += row.bytes;
        watermark += row.sequence * (int64_t(i) + 1);
    }
    std::printf("%lld\t%lld\t%lld\t%lld\t%lld\t%lld\n", (long long)received, (long long)skipped,
                (long long)active, (long long)unread, (long long)traffic, (long long)watermark);
    return 0;
}
