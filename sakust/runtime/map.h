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
#ifdef SK_MAP_EDITS
    uint64_t *order;
    size_t order_capacity;
    uint64_t issued;
    size_t removed;
#endif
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

static uint64_t sk_map_hash_at(const sk_map *map, size_t i) {
    return map->hashes ? ((const uint64_t *)map->hashes->data)[i]
                       : sk_key_hash(map->kind, sk_key_at(map, i));
}

#ifdef SK_MAP_EDITS
// Iterators remember insertion numbers, never addresses. Deleting a key
// leaves a hole until compaction. New keys get numbers outside the fence
// of every loop already in progress, even after clear and reinsertion.
// A map with no holes yet needs only the implicit consecutive sequence.
typedef struct { size_t at; uint64_t next, end; } sk_map_cursor;

static bool sk_map_next(const sk_map *map, sk_map_cursor *cursor, int64_t *index) {
    size_t n = map->keys->length, i = cursor->at;
    if (cursor->next >= cursor->end || !n) return false;
    if (!map->order) {
        if (i >= n || map->issued - n + i >= cursor->end) return false;
        cursor->next = map->issued - n + i + 1;
    } else {
        const uint64_t *order = map->order;
        // Compaction moves entries only to the left. Recover a displaced
        // cursor by binary search, including in nested loops and aliases.
        if (i > n || (i && (order[i - 1] >> 1) >= cursor->next)) {
            size_t lo = 0, hi = i > n ? n : i;
            while (lo < hi) {
                size_t mid = lo + (hi - lo) / 2;
                if ((order[mid] >> 1) < cursor->next) lo = mid + 1;
                else hi = mid;
            }
            i = lo;
        }
        while (i < n && (order[i] & 1)) ++i;
        if (i == n || (order[i] >> 1) >= cursor->end) return false;
        cursor->next = (order[i] >> 1) + 1;
    }
    *index = (int64_t)i;
    cursor->at = i + 1;
    return true;
}

static void sk_map_clear(sk_map *map) {
    if (!map->keys->length) return;
    memset(map->buckets, 0, map->capacity * sizeof(*map->buckets));
    sk_array_clear(map->keys);
    sk_array_clear(map->values);
    if (map->hashes) sk_array_clear(map->hashes);
    map->removed = 0;
}

static void sk_map_move(sk_array *a, size_t to, size_t from) {
    size_t width = a->element_size;
    memcpy(a->data + to * width, a->data + from * width, width);
}

// Bounded by the number of rows, even after a large reserve. Retarget
// existing buckets in place rather than clearing the whole hash table.
static void sk_map_compact(sk_map *map) {
    uint64_t *order = map->order;
    size_t kept = 0;
    for (size_t i = 0; i < map->keys->length; ++i) {
        if (order[i] & 1) continue;
        if (i != kept) {
            size_t slot = sk_map_slot(map, sk_key_at(map, i), sk_map_hash_at(map, i));
            map->buckets[slot] = kept + 1;
            sk_map_move(map->keys, kept, i);
            sk_map_move(map->values, kept, i);
            if (map->hashes) sk_map_move(map->hashes, kept, i);
            order[kept] = order[i];
        }
        ++kept;
    }
    map->keys->length = map->values->length = kept;
    if (map->hashes) map->hashes->length = kept;
    map->removed = 0;
}

// Insertion stamps have no outgoing references. Keep them in the same
// ownership domain as the bucket table, with no additional GC object.
static void sk_map_grow_order(sk_map *map, size_t capacity) {
    size_t previous = map->order_capacity * sizeof(*map->order);
    if (capacity <= map->order_capacity || capacity > (SIZE_MAX - (map->header.bytes - previous)) / sizeof(*map->order))
        sk_runtime_error("Map is too large");
    size_t bytes = capacity * sizeof(*map->order);
    uint64_t *order = realloc(map->order, bytes);
    if (!order) sk_runtime_error("out of memory");
    sk_leaf_resize(previous, bytes);
    sk_backing(&map->header, previous, bytes);
    map->order_capacity = capacity;
    map->order = order;
}

static bool sk_map_remove(sk_map *map, const void *key) {
    size_t slot = sk_map_slot(map, key, sk_key_hash(map->kind, key));
    if (!map->buckets[slot]) return false;
    size_t at = map->buckets[slot] - 1;
    size_t n = map->keys->length;
    if (!map->order) {
        sk_map_grow_order(map, map->keys->capacity);
        for (size_t i = 0; i < n; ++i) map->order[i] = (map->issued - n + i) << 1;
    }
    // A probe must reach every remaining entry before meeting a hole.
    // Shift only entries whose original probe sequence crossed this slot.
    size_t mask = map->capacity - 1;
    for (size_t j = (slot + 1) & mask; map->buckets[j]; j = (j + 1) & mask) {
        size_t home = (size_t)sk_map_hash_at(map, map->buckets[j] - 1) & mask;
        if (((slot - home) & mask) < ((j - home) & mask)) {
            map->buckets[slot] = map->buckets[j];
            slot = j;
        }
    }
    map->buckets[slot] = 0;
    map->order[at] |= 1;
    // A deleted managed value must stop retaining its graph immediately.
    if (map->keys->trace) memset(map->keys->data + at * map->keys->element_size, 0, map->keys->element_size);
    if (map->values->trace) memset(map->values->data + at * map->values->element_size, 0, map->values->element_size);
    ++map->removed;
    if (map->removed >= n - map->removed) sk_map_compact(map);
    return true;
}
#endif

static void sk_map_resize(sk_map *map, size_t capacity) {
    size_t old_capacity = map->capacity;
    size_t initial = map->header.bytes - old_capacity * sizeof(*map->buckets);
    if (!capacity || capacity > (SIZE_MAX - initial) / sizeof(*map->buckets)) sk_runtime_error("Map is too large");
    map->capacity = capacity;
    free(map->buckets);
    map->buckets = calloc(capacity, sizeof(*map->buckets));
    if (!map->buckets) sk_runtime_error("out of memory");
    sk_backing(&map->header, old_capacity * sizeof(*map->buckets), capacity * sizeof(*map->buckets));
    sk_leaf_resize(old_capacity * sizeof(*map->buckets), capacity * sizeof(*map->buckets));
    size_t mask = capacity - 1;
    for (size_t i = 0; i < map->keys->length; ++i) {
#ifdef SK_MAP_EDITS
        if (map->removed && (map->order[i] & 1)) continue;
#endif
        size_t slot = (size_t)sk_map_hash_at(map, i) & mask;
        while (map->buckets[slot]) slot = (slot + 1) & mask;
        map->buckets[slot] = i + 1;
    }
}

static void sk_map_reserve(sk_map *map, int64_t requested) {
    if (requested < 0 || (uint64_t)requested > SIZE_MAX / sizeof(*map->buckets))
        sk_runtime_error("Map capacity is invalid");
    size_t capacity = map->capacity;
    while ((uint64_t)requested > capacity - capacity / 4) {
        if (capacity > SIZE_MAX / 2) sk_runtime_error("Map is too large");
        capacity *= 2;
    }
    if (capacity > map->capacity) sk_map_resize(map, capacity);
    sk_array_reserve(map->keys, requested);
    sk_array_reserve(map->values, requested);
    if (map->hashes) sk_array_reserve(map->hashes, requested);
#ifdef SK_MAP_EDITS
    if (map->order && (size_t)requested > map->order_capacity) sk_map_grow_order(map, (size_t)requested);
#endif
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
    sk_map_resize(map, 8);
    return map;
}

static int64_t sk_map_len(const sk_map *map) {
#ifdef SK_MAP_EDITS
    return (int64_t)(map->keys->length - map->removed);
#else
    return sk_array_len(map->keys);
#endif
}

static void sk_map_insert(sk_map *map, const void *key, uint64_t hash, size_t slot,
                          const void *value, size_t size) {
    if (map->keys->length >= map->capacity - map->capacity / 4) {
#ifdef SK_MAP_EDITS
        if (map->removed >= map->capacity / 8) sk_map_compact(map);
        else
#endif
        sk_map_resize(map, map->capacity * 2);
        slot = sk_map_slot(map, key, hash);
    }
#ifdef SK_MAP_EDITS
    if (map->issued == (UINT64_MAX >> 1)) sk_runtime_error("Map insertion limit reached");
    if (map->order) {
        if (map->keys->length == map->order_capacity) sk_map_grow_order(map, map->order_capacity * 2);
        map->order[map->keys->length] = map->issued << 1;
    }
    ++map->issued;
#endif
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
