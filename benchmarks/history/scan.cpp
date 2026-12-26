// C++17 comparison. Read bounded blocks and copy only split records and saved matches.
#include <charconv>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <string_view>
#ifdef _WIN32
#include <fcntl.h>
#include <io.h>
#include <windows.h>
#endif

using std::string_view;
using i64 = std::int64_t;
constexpr size_t limit = 1048576;

static void require(bool condition) {
    if (!condition) {
        std::fputs("invalid input\n", stderr);
        std::exit(1);
    }
}

static bool valid(string_view text) {
    auto bytes = reinterpret_cast<const unsigned char*>(text.data());
    size_t i = 0;
    while (i < text.size()) {
        unsigned c = bytes[i++];
        if (c == 0) return false;
        if (c <= 127) continue;
        if (c < 0xc2 || c > 0xf4) return false;
        unsigned extra = c < 0xe0 ? 1 : c < 0xf0 ? 2 : 3;
        if (extra > text.size() - i) return false;
        if ((c == 0xe0 && bytes[i] < 0xa0) || (c == 0xed && bytes[i] >= 0xa0) ||
            (c == 0xf0 && bytes[i] < 0x90) || (c == 0xf4 && bytes[i] >= 0x90)) return false;
        while (extra--) if ((bytes[i++] & 0xc0) != 0x80) return false;
    }
    return true;
}

static i64 positive(string_view s) {
    if (!s.empty() && s.front() == '+') s.remove_prefix(1);
    i64 value = 0;
    const auto end = s.data() + s.size();
    const auto r = std::from_chars(s.data(), end, value);
    require(r.ec == std::errc{} && r.ptr == end && value > 0);
    return value;
}

struct Summary {
    i64 rows = 0, unread = 0, hits = 0, unread_hits = 0, last_chat = 0, last_id = 0;
    std::string last_text;

    void record(string_view line, string_view query) {
        require(line.size() <= limit && valid(line));
        auto a = line.find('\t');
        require(a != line.npos);
        auto b = line.find('\t', a + 1);
        require(b != line.npos && b + 3 <= line.size() && line[b + 2] == '\t');
        auto chat = positive(line.substr(0, a));
        auto id = positive(line.substr(a + 1, b - a - 1));
        int flag = line[b + 1] - '0';
        require(flag == 0 || flag == 1);
        auto body = line.substr(b + 3);
        ++rows;
        unread += flag;
        if (body.find(query) != body.npos) {
            ++hits;
            unread_hits += flag;
            last_chat = chat;
            last_id = id;
            last_text.assign(body);
        }
    }
};

#ifdef _WIN32
int wmain(int argc, wchar_t** argv) {
    require(argc == 3);
    _setmode(_fileno(stdout), _O_BINARY);
    FILE* file = nullptr;
    require(_wfopen_s(&file, argv[1], L"rb") == 0);
    int n = WideCharToMultiByte(CP_UTF8, WC_ERR_INVALID_CHARS, argv[2], -1, nullptr, 0, nullptr, nullptr);
    require(n > 0);
    std::string query(n, 0);
    require(WideCharToMultiByte(CP_UTF8, WC_ERR_INVALID_CHARS, argv[2], -1, query.data(), n, nullptr, nullptr) == n);
    query.pop_back();
#else
int main(int argc, char** argv) {
    require(argc == 3);
    FILE* file = std::fopen(argv[1], "rb");
    require(file != nullptr);
    string_view query(argv[2]);
#endif
    char buf[65536];
    Summary totals;
    std::string saved;
    while (size_t n = std::fread(buf, 1, sizeof(buf), file)) {
        string_view block(buf, n);
        for (;;) {
            auto end = block.find('\n');
            if (end == block.npos) break;
            auto line = block.substr(0, end);
            if (!saved.empty()) {
                saved.append(line);
                line = saved;
            }
            if (!line.empty() && line.back() == '\r') line.remove_suffix(1);
            totals.record(line, query);
            saved.clear();
            block.remove_prefix(end + 1);
        }
        saved.append(block);
        require(saved.size() <= limit + 1);
    }
    require(!std::ferror(file) && std::fclose(file) == 0);
    if (!saved.empty()) totals.record(saved, query);
    std::printf("%lld\t%lld\t%lld\t%lld\n", (long long)totals.rows, (long long)totals.unread,
                (long long)totals.hits, (long long)totals.unread_hits);
    if (totals.hits) std::printf("%lld\t%lld\t%s\n", (long long)totals.last_chat, (long long)totals.last_id,
                                 totals.last_text.c_str());
    return 0;
}
