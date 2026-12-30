// Defer restoring insertion order until the final snapshot, as in scan.rs.
#include <algorithm>
#include <array>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <unordered_map>
#include <vector>
#ifdef _WIN32
#include <fcntl.h>
#include <io.h>
#endif

struct Session { uint32_t arrival; uint64_t total; };
struct Row { uint32_t arrival, id; uint64_t total; };

// The measurement driver runs on little-endian x86-64 only.
static uint32_t read32(const uint8_t *p) {
    uint32_t value;
    std::memcpy(&value, p, sizeof(value));
    return value;
}

int main(int argc, char **argv) {
    if (argc != 2) return 2;
#ifdef _WIN32
    if (_setmode(_fileno(stdout), _O_BINARY) == -1) return 1;
#endif
    FILE *file = std::fopen(argv[1], "rb");
    if (!file) return 1;
    std::unordered_map<uint32_t, Session> sessions;
    sessions.reserve(16384);
    uint32_t seen = 0, removed = 0, resets = 0;
    std::array<uint8_t, 65536> data;
    for (;;) {
        size_t n = std::fread(data.data(), 1, data.size(), file);
        if (std::ferror(file) || n % 8 || n / 8 > UINT32_MAX - seen) return 1;
        if (n == 0) break;
        for (size_t i = 0; i < n; i += 8) {
            uint32_t id = read32(data.data() + i), amount = read32(data.data() + i + 4);
            if (!amount) {
                removed += static_cast<uint32_t>(sessions.erase(id));
            } else if (amount <= 1048576) {
                auto entry = sessions.try_emplace(id, Session{seen, 0});
                entry.first->second.total += amount;
                if (sessions.size() > 16384) return 1;
            } else if (id == 0 && amount == UINT32_MAX) {
                sessions.clear();
                ++resets;
            } else return 1;
            ++seen;
        }
    }
    std::fclose(file);
    std::vector<Row> rows;
    rows.reserve(sessions.size());
    for (auto &[id, entry] : sessions) rows.push_back({entry.arrival, id, entry.total});
    std::sort(rows.begin(), rows.end(), [](auto &a, auto &b) { return a.arrival < b.arrival; });
    std::vector<uint8_t> result(16 + rows.size() * 12);
    uint32_t header[] = {seen, removed, resets, static_cast<uint32_t>(rows.size())};
    std::memcpy(result.data(), header, sizeof(header));
    size_t at = 16;
    for (auto &row : rows) {
        std::memcpy(result.data() + at, &row.id, 4);
        std::memcpy(result.data() + at + 4, &row.total, 8);
        at += 12;
    }
    return std::fwrite(result.data(), 1, result.size(), stdout) == result.size() && !std::fflush(stdout) ? 0 : 1;
}
