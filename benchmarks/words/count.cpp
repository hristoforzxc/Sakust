#include "input.h"
#include <string_view>
#include <unordered_map>
#include <vector>

int wmain(int argc, wchar_t **argv) {
    if (argc != 2) return 2;
    char *text = load(argv[1]);
    {
        std::unordered_map<std::string_view, int64_t> counts;
        std::vector<decltype(counts)::value_type *> order;
        for (auto p = text; *p;) {
            while (space(*p)) ++p;
            auto start = p;
            while (*p && !space(*p)) ++p;
            if (p == start) break;
            auto [entry, added] = counts.try_emplace(std::string_view(start, p - start), 0);
            if (added) order.push_back(&*entry);
            ++entry->second;
        }
        for (const auto *item : order) {
            printf("%.*s\t%lld\n", (int)item->first.size(), item->first.data(), item->second);
        }
    }
    free(text);
    return fflush(stdout) == 0 ? 0 : 1;
}
