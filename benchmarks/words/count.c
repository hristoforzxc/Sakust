#include "input.h"

typedef struct { char *word; uint64_t hash; int64_t count; } Entry;

static size_t slot(const Entry *entries, const size_t *table, size_t capacity,
                   const char *word, uint64_t hash) {
    size_t i = hash & (capacity - 1);
    while (table[i]) {
        const Entry *item = &entries[table[i] - 1];
        if (item->hash == hash && !strcmp(word, item->word)) break;
        i = (i + 1) & (capacity - 1);
    }
    return i;
}

int wmain(int argc, wchar_t **argv) {
    if (argc != 2) return 2;
    char *text = load(argv[1]);
    size_t capacity = 16, count = 0;
    Entry *entries = malloc(capacity * sizeof(Entry));
    size_t *table = calloc(capacity, sizeof(size_t));
    if (!entries || !table) return 1;
    for (char *p = text; *p;) {
        while (space(*p)) ++p;
        if (!*p) break;
        char *start = p;
        uint64_t hash = UINT64_C(14695981039346656037);
        while (*p && !space(*p)) hash = (hash ^ (unsigned char)*p++) * UINT64_C(1099511628211);
        if (*p) *p++ = 0;
        if (count >= capacity * 3 / 4) {
            capacity *= 2;
            free(table);
            table = calloc(capacity, sizeof(size_t));
            entries = realloc(entries, capacity * sizeof(Entry));
            if (!entries || !table) return 1;
            for (size_t i = 0; i < count; ++i) {
                table[slot(entries, table, capacity, entries[i].word, entries[i].hash)] = i + 1;
            }
        }
        size_t index = slot(entries, table, capacity, start, hash);
        if (!table[index]) {
            Entry entry = {start, hash, 0};
            entries[count] = entry;
            table[index] = ++count;
        }
        ++entries[table[index] - 1].count;
    }
    for (size_t i = 0; i < count; ++i) printf("%s\t%lld\n", entries[i].word, entries[i].count);
    free(entries);
    free(table);
    free(text);
    return fflush(stdout) == 0 ? 0 : 1;
}
