// C++17 reference with one reserved string and no per-line allocations.
#include <charconv>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <memory>
#include <string>
#include <string_view>
#ifdef _WIN32
#include <fcntl.h>
#include <io.h>
#endif

// Match the text contract, including embedded NUL and Unicode scalar checks.
static bool valid(std::string_view text) {
    const auto *data = reinterpret_cast<const unsigned char *>(text.data());
    const auto size = text.size();
    size_t i = 0;
    while (i < size) {
        while (size - i >= 8) {
            uint64_t word;
            std::memcpy(&word, data + i, sizeof(word));
            if ((word | (word - UINT64_C(0x0101010101010101))) & UINT64_C(0x8080808080808080)) break;
            i += 8;
        }
        if (i == size) break;
        const unsigned c = data[i++];
        if (!c) return false;
        if (c < 128) continue;
        if (c < 0xc2 || c > 0xf4) return false;
        const size_t more = c < 0xe0 ? 1 : c < 0xf0 ? 2 : 3;
        if (more > size - i || (c == 0xe0 && data[i] < 0xa0) || (c == 0xed && data[i] >= 0xa0) ||
            (c == 0xf0 && data[i] < 0x90) || (c == 0xf4 && data[i] >= 0x90)) return false;
        for (size_t k = 0; k < more; ++k) if ((data[i++] & 0xc0) != 0x80) return false;
    }
    return true;
}

static std::string numbered(std::string_view data) {
    std::string out;
    out.reserve(data.size() + data.size() / 4 + 32);
    unsigned number = 0;
    for (size_t i = 0; i < data.size();) {
        const size_t start = i;
        while (i < data.size() && data[i] != '\r' && data[i] != '\n') ++i;
        char buf[16];
        const auto end = std::to_chars(buf, buf + sizeof buf, number++).ptr;
        *end = '\t';
        out.append(buf, end + 1 - buf);
        out.append(data.data() + start, i - start);
        out.push_back('\n');
        if (i < data.size() && data[i++] == '\r' && i < data.size() && data[i] == '\n') ++i;
    }
    return out;
}

static std::string reversed(std::string_view data) {
    std::string out;
    out.reserve(data.size() + data.size() / 8 + 16);
    size_t i = data.size();
    while (i) {
        if (data[i - 1] == '\n') {
            --i;
            if (i && data[i - 1] == '\r') --i;
        } else if (data[i - 1] == '\r') --i;
        const size_t end = i;
        while (i && data[i - 1] != '\n' && data[i - 1] != '\r') --i;
        out.append("> ");
        out.append(data.data() + i, end - i);
        out.push_back('\n');
    }
    return out;
}

static std::string framed(std::string_view data) {
    std::string out;
    out.reserve(data.size() + 2 * ((data.size() + 31) / 32));
    for (size_t i = 0; i < data.size(); i += 32) {
        const size_t width = data.size() - i < 32 ? data.size() - i : 32;
        out.push_back(static_cast<char>(width));
        out.push_back(0);
        out.append(data.data() + i, width);
    }
    return out;
}

int main(int argc, char **argv) {
    if (argc != 4) return 2;
    const std::string_view mode(argv[2]);
    if (mode != "numbered" && mode != "reverse" && mode != "frames") return 2;
    size_t size = 0;
    const char *last = argv[3] + std::strlen(argv[3]);
    const auto parsed = std::from_chars(argv[3], last, size);
    if (parsed.ec != std::errc{} || parsed.ptr != last || size > 16777216) return 2;
#ifdef _WIN32
    if (_setmode(_fileno(stdout), _O_BINARY) == -1) return 1;
#endif
    FILE *file = std::fopen(argv[1], "rb");
    if (!file) return 1;
    std::unique_ptr<char[]> buffer(new char[size + 1]);
    const size_t count = std::fread(buffer.get(), 1, size + 1, file);
    const bool failed = std::ferror(file) != 0;
    if (std::fclose(file) || failed || count != size) return 1;
    const std::string_view data(buffer.get(), count);
    if (mode != "frames" && !valid(data)) return 1;
    const std::string out = mode == "frames" ? framed(data) : mode == "reverse" ? reversed(data) : numbered(data);
    if (std::fwrite(out.data(), 1, out.size(), stdout) != out.size()) return 1;
    return std::fflush(stdout) ? 1 : 0;
}
