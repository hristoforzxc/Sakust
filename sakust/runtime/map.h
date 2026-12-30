// Insertion order lives in two dense arrays. Buckets hold one-based indices,
// so rehashing does not change the sequence observed by a running loop.
// Integer tags are their storage widths in bytes. A table never mixes
// signed and unsigned keys, so their bit patterns have the same hash path.
typedef enum {
    SK_KEY_8 = 1, SK_KEY_16 = 2, SK_KEY_32 = 4, SK_KEY_INT = 8, SK_KEY_BOOL, SK_KEY_STRING
} sk_key_kind;
typedef struct {
    sk_header header;
    sk_key_kind kind;
    sk_array *keys;
    sk_array *values;
    // Only string keys need a scan to hash. Cache their hashes in insertion order.
    sk_array *hashes;
    size_t *buckets;
    size_t capacity;
} sk_map;

#define SK_HASH_START UINT64_C(14695981039346656037)

static inline uint64_t sk_hash_byte(uint64_t hash, char byte) {
    return (hash ^ (unsigned char)byte) * UINT64_C(1099511628211);
}

static uint64_t sk_key_hash(sk_key_kind kind, const void *key) {
    if (kind == SK_KEY_BOOL) return *(const bool *)key;
    if (kind != SK_KEY_STRING) {
        uint64_t x;
        if (kind == SK_KEY_INT) x = (uint64_t)*(const int64_t *)key;
        else if (kind == SK_KEY_32) x = *(const uint32_t *)key;
        else if (kind == SK_KEY_16) x = *(const uint16_t *)key;
        else x = *(const uint8_t *)key;
        x = (x ^ (x >> 30)) * UINT64_C(0xbf58476d1ce4e5b9);
        x = (x ^ (x >> 27)) * UINT64_C(0x94d049bb133111eb);
        return x ^ (x >> 31);
    }
    const sk_string text = *(const sk_string *)key;
    uint64_t hash = SK_HASH_START;
    for (size_t i = 0; i < text.length; ++i) {
        hash = sk_hash_byte(hash, text.data[i]);
    }
    return hash;
}

static const void *sk_key_at(const sk_map *map, size_t i) {
    return map->keys->data + i * map->keys->element_size;
}

static size_t sk_map_slot(const sk_map *map, const void *key, uint64_t hash) {
    size_t mask = map->capacity - 1;
    size_t slot = (size_t)hash & mask;
    while (map->buckets[slot]) {
        size_t index = map->buckets[slot] - 1;
        const void *candidate = sk_key_at(map, index);
        if (map->kind == SK_KEY_STRING
            ? ((const uint64_t *)map->hashes->data)[index] == hash &&
              sk_equal(*(const sk_string *)key, *(const sk_string *)candidate)
            : memcmp(key, candidate, map->keys->element_size) == 0) break;
        slot = (slot + 1) & mask;
    }
    return slot;
}

static void sk_map_grow(sk_map *map) {
    if (map->capacity > SIZE_MAX / sizeof(size_t) / 2) sk_runtime_error("Map is too large");
    size_t old_capacity = map->capacity;
    map->capacity = map->capacity ? map->capacity * 2 : 8;
    free(map->buckets);
    map->buckets = calloc(map->capacity, sizeof(size_t));
    if (!map->buckets) sk_runtime_error("out of memory");
    sk_backing(&map->header, old_capacity * sizeof(size_t), map->capacity * sizeof(size_t));
    size_t mask = map->capacity - 1;
    for (size_t i = 0; i < map->keys->length; ++i) {
        uint64_t hash = map->hashes ? ((const uint64_t *)map->hashes->data)[i]
                                    : sk_key_hash(map->kind, sk_key_at(map, i));
        // Keys are already distinct: only probe for empty space when rebuilding.
        size_t slot = (size_t)hash & mask;
        while (map->buckets[slot]) slot = (slot + 1) & mask;
        map->buckets[slot] = i + 1;
    }
}

static sk_map *sk_map_make(sk_key_kind kind, size_t value_size, sk_trace trace) {
    sk_map *map = calloc(1, sizeof(*map));
    if (!map) sk_runtime_error("out of memory");
    sk_track(&map->header, SK_MAP, sizeof(*map));
    map->kind = kind;
    size_t key_size = kind == SK_KEY_STRING ? sizeof(sk_string) :
                      kind == SK_KEY_BOOL ? sizeof(bool) : (size_t)kind;
    map->keys = sk_array_make(key_size, kind == SK_KEY_STRING ? sk_trace_string : NULL, 0);
    map->values = sk_array_make(value_size, trace, 0);
    if (kind == SK_KEY_STRING) map->hashes = sk_array_make(sizeof(uint64_t), NULL, 0);
    sk_map_grow(map);
    return map;
}

static int64_t sk_map_len(const sk_map *map) { return sk_array_len(map->keys); }

static void sk_map_insert(sk_map *map, const void *key, uint64_t hash, size_t slot,
                          const void *value, size_t size) {
    if (map->keys->length >= map->capacity - map->capacity / 4) {
        sk_map_grow(map);
        slot = sk_map_slot(map, key, hash);
    }
    sk_array_push(map->keys, key, map->keys->element_size);
    sk_array_push(map->values, value, size);
    if (map->hashes) sk_array_push(map->hashes, &hash, sizeof(hash));
    map->buckets[slot] = map->keys->length;
}

static void sk_map_set(sk_map *map, const void *key, const void *value, size_t size) {
    uint64_t hash = sk_key_hash(map->kind, key);
    size_t slot = sk_map_slot(map, key, hash);
    size_t entry = map->buckets[slot];
    if (entry) sk_array_set(map->values, (int64_t)(entry - 1), value, size);
    else sk_map_insert(map, key, hash, slot, value, size);
}

static inline void sk_map_add_hashed(sk_map *map, const void *key, uint64_t hash,
                                     int64_t fallback, int64_t amount) {
    size_t slot = sk_map_slot(map, key, hash);
    size_t entry = map->buckets[slot];
    if (entry) {
        int64_t *value = (int64_t *)map->values->data + (entry - 1);
        *value = sk_add(*value, amount);
    } else {
        int64_t value = sk_add(fallback, amount);
        sk_map_insert(map, key, hash, slot, &value, sizeof(value));
    }
}

static void sk_map_add_int(sk_map *map, const void *key, int64_t fallback, int64_t amount) {
    sk_map_add_hashed(map, key, sk_key_hash(map->kind, key), fallback, amount);
}

static void sk_map_add_words(sk_map *map, sk_string text, int64_t fallback, int64_t amount) {
    const char *p = text.data, *end = p + text.length;
    while (p != end) {
        if (sk_space(*p)) { ++p; continue; }
        const char *start = p;
        uint64_t hash = SK_HASH_START;
        do { hash = sk_hash_byte(hash, *p++); } while (p != end && !sk_space(*p));
        sk_string key = {start, (size_t)(p - start), {text.owner}};
        sk_map_add_hashed(map, &key, hash, fallback, amount);
        if (p != end) ++p;
    }
}

// A missing key leaves the caller's fallback untouched.
static bool sk_map_lookup(const sk_map *map, const void *key, void *result, size_t size) {
    size_t entry = map->buckets[sk_map_slot(map, key, sk_key_hash(map->kind, key))];
    if (!entry) return false;
    if (result) sk_array_get(map->values, (int64_t)(entry - 1), result, size);
    return true;
}

static size_t sk_map_index(const sk_map *map, const void *key) {
    size_t entry = map->buckets[sk_map_slot(map, key, sk_key_hash(map->kind, key))];
    if (!entry) sk_runtime_error("Map key not found");
    return entry - 1;
}

static void sk_map_get(const sk_map *map, const void *key, void *result, size_t size) {
    sk_array_get(map->values, (int64_t)sk_map_index(map, key), result, size);
}
