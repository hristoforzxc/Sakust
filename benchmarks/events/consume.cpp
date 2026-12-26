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

struct Chat { uint32_t sequence, unread; };
static_assert(sizeof(Chat) == 8);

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
    int64_t received = 0, processed = 0, traffic = 0;
    bool replay = false;
    std::array<uint32_t, 16384> data;
    for (;;) {
        auto n = std::fread(data.data(), 1, sizeof(data), input);
        if (std::ferror(input) || n % 16) return 1;
        if (!n) break;
        auto before = received;
        for (size_t j = 0; j < n / 4; j += 4) {
            auto id = data[j], seq = data[j+1], kind = data[j+2], bytes = data[j+3];
            auto maximum = kind == 2 ? 0u : 16777216u;
            if (id >= count || !seq || kind > 2 || bytes > maximum) return 1;
            auto &row = chats[id];
            if (replay) {
                bool fresh = seq > row.sequence;
                auto pending = (kind == 2 ? 0 : row.unread) + (kind == 0);
                received += fresh;
                traffic += fresh ? bytes : 0;
                row.sequence = fresh ? seq : row.sequence;
                row.unread = fresh ? pending : row.unread;
            } else if (seq > row.sequence) {
                ++received;
                traffic += bytes;
                row.sequence = seq;
                row.unread = (kind == 2 ? 0 : row.unread) + (kind == 0);
            }
        }
        auto records = static_cast<int64_t>(n / 16);
        replay = records - (received - before) > records / 16;
        processed += records;
    }
    if (std::fclose(input)) return 1;
    auto skipped = processed - received;
    int64_t active = 0, unread = 0, watermark = 0;
    for (size_t i = 0; i < count; ++i) {
        auto &row = chats[i];
        active += row.sequence > 0;
        unread += row.unread;
        watermark += row.sequence * (int64_t(i) + 1);
    }
    std::printf("%lld\t%lld\t%lld\t%lld\t%lld\t%lld\n", (long long)received, (long long)skipped,
                (long long)active, (long long)unread, (long long)traffic, (long long)watermark);
    return 0;
}
