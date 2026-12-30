// Ordered columns keep iteration stable across rehashes. Ordinary buckets
// hold one-based row numbers. A private counter index can temporarily keep
// small totals in the buckets, materializing the value column on demand.
// Integer tags are their storage widths in bytes. A table never mixes
// signed and unsigned keys, so their bit patterns have the same hash path.
// SK_KEY_FOLDED is an internal index mode for Int. It never changes the
// width of a key in the dense array.
typedef enum {
    SK_KEY_8 = 1, SK_KEY_16 = 2, SK_KEY_32 = 4, SK_KEY_INT = 8,
    SK_KEY_BOOL, SK_KEY_STRING, SK_KEY_FOLDED
} sk_key_kind;
enum { SK_MAP_PROBE, SK_MAP_DIRECT, SK_MAP_COUNTER };
typedef struct {
    sk_header header;
    sk_key_kind kind;
    unsigned shift; // Select log2(capacity) high bits of a 32-bit product.
    uint32_t fold, upper; // A common high word makes folded Int tags exact.
    unsigned char mode;
    bool common;
    // While counting, the table has already finished sampling. Its next
    // resize or a return to ordinary buckets resets the sample threshold.
    union {
        size_t sample;
        size_t multiplier;
    };
    size_t ready;  // Upper bound on rows for the allocation-free append path.
    sk_array *keys;
    sk_array *values;
    // Only string keys need a scan to hash. Cache their hashes in insertion order.
    sk_array *hashes;
    size_t *buckets;
    size_t capacity;
#ifdef SK_MAP_EDITS
    // No storage for a FIFO prefix. Before the first loop order is a
    // deletion bitmap, afterwards it can hold stable insertion stamps.
    uint64_t *order;
    size_t order_capacity;
    uint64_t issued;
    size_t removed;
    size_t offset;
#endif
#ifdef SK_MAP_COUNTERS
    bool observed, tried;
    unsigned char rotation; // Number of low bits shared by aligned keys.
    bool compare_key; // A tag alone cannot prove a match for arbitrary Int keys.
    uint32_t row_mask; // Zero in probe mode, otherwise capacity minus one.
    uint32_t changes;  // Amortize conversion of a prefilled table over updates.
    uint64_t origin;
#endif
} sk_map;

#define SK_HASH_START UINT64_C(14695981039346656037)

static inline uint64_t sk_hash_byte(uint64_t hash, char byte) {
    return (hash ^ (unsigned char)byte) * UINT64_C(1099511628211);
}

// A tagged bucket stores a whole 32-bit key or a fingerprint of an Int
// in its upper half. Row numbers in the lower half stay one-based.
#define SK_MAP_FACTOR UINT32_C(0x9e3779b1)

SK_INLINE uint64_t sk_map_mix(uint64_t x) {
    x = (x ^ (x >> 30)) * UINT64_C(0xbf58476d1ce4e5b9);
    x = (x ^ (x >> 27)) * UINT64_C(0x94d049bb133111eb);
    return x ^ (x >> 31);
}

SK_INLINE uint64_t sk_map_int_hash(sk_key_kind kind, const void *key) {
    uint64_t x = (uint64_t)*(const int64_t *)key;
    if (kind == SK_KEY_FOLDED) return (uint32_t)x ^ ((uint32_t)(x >> 32) * SK_MAP_FACTOR);
    return sk_map_mix(x);
}

static uint64_t sk_key_hash(sk_key_kind kind, const void *key) {
    if (kind == SK_KEY_BOOL) return *(const bool *)key;
    if (kind == SK_KEY_FOLDED || kind == SK_KEY_INT) return sk_map_int_hash(kind, key);
    if (kind == SK_KEY_32) return *(const uint32_t *)key;
    if (kind == SK_KEY_16) return sk_map_mix(*(const uint16_t *)key);
    if (kind == SK_KEY_8) return sk_map_mix(*(const uint8_t *)key);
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

// Shifting a FIFO prefix can move every row at once. Keep the bucket
// indices relative to a circular origin and leave the hash table in place.
SK_INLINE size_t sk_map_row(const sk_map *map, size_t entry) {
#ifdef SK_MAP_EDITS
    return (entry - 1 - map->offset) & (map->capacity - 1);
#else
    return (entry - 1) & (map->capacity - 1);
#endif
}

SK_INLINE bool sk_map_uses_product(const sk_map *map) {
    return map->capacity <= UINT32_MAX && (map->kind == SK_KEY_32 ||
           (sizeof(size_t) == 8 && (map->kind == SK_KEY_INT || map->kind == SK_KEY_FOLDED)));
}

SK_INLINE bool sk_map_tagged(const sk_map *map) {
    return sizeof(size_t) == 8 && sk_map_uses_product(map);
}

SK_INLINE size_t sk_map_position(const sk_map *map, size_t row) {
#ifdef SK_MAP_EDITS
    return ((row + map->offset) & (map->capacity - 1)) + 1;
#else
    return row + 1;
#endif
}

SK_INLINE size_t sk_map_tag(const sk_map *map, size_t row, uint64_t hash) {
    return sk_map_position(map, row) | (size_t)(hash << 32);
}

SK_INLINE size_t sk_map_entry(const sk_map *map, size_t row, uint64_t hash) {
    return sk_map_tagged(map) ? sk_map_tag(map, row, hash) : sk_map_position(map, row);
}

// Direct mode selects low bits after an optional XOR fold. Probing
// uses high bits of a 32-bit product to spread keys with a common suffix.
SK_INLINE size_t sk_map_home32(const sk_map *map, uint32_t hash) {
    if (map->mode != SK_MAP_PROBE) return (hash ^ ((hash >> 16) & map->fold)) & (map->capacity - 1);
    return (hash * SK_MAP_FACTOR) >> map->shift;
}

SK_INLINE size_t sk_map_home(const sk_map *map, uint64_t hash) {
    if (sk_map_uses_product(map))
        return sk_map_home32(map, (uint32_t)hash);
    return (size_t)hash & (map->capacity - 1);
}

SK_INLINE size_t sk_map_slot32(const sk_map *map, uint32_t hash) {
    size_t mask = map->capacity - 1, slot = sk_map_home32(map, hash);
    if (map->mode != SK_MAP_PROBE) {
        // A different tag proves absence until the next insertion.
        size_t e = map->buckets[slot];
        return !e || ((uint64_t)e >> 32) == hash ? slot : SIZE_MAX;
    }
    while (map->buckets[slot] && ((uint64_t)map->buckets[slot] >> 32) != hash) {
        slot = (slot + 1) & mask;
    }
    return slot;
}

SK_INLINE size_t sk_map_resident(const sk_map *map, size_t slot) {
    return slot == SIZE_MAX ? 0 : map->buckets[slot];
}

// A matching fingerprint is only a candidate. Two distinct Int keys
// with the same folded tag cannot already coexist in folded mode: the
// insertion of the second always rebuilds with full mixing. In mixed
// mode they can coexist, so continue probing until the entire key matches.
SK_INLINE size_t sk_map_slot64(const sk_map *map, int64_t key, uint32_t hash) {
    if (map->common) {
        if ((uint32_t)((uint64_t)key >> 32) != map->upper) return SIZE_MAX;
        return sk_map_slot32(map, hash);
    }
    if (map->kind == SK_KEY_FOLDED) {
        size_t pos = sk_map_slot32(map, hash);
        size_t entry = sk_map_resident(map, pos);
        if (!entry || ((const int64_t *)map->keys->data)[sk_map_row(map, entry)] == key) return pos;
        return SIZE_MAX;
    }
    size_t slot = sk_map_home32(map, hash), mask = map->capacity - 1;
    while (map->buckets[slot]) {
        size_t entry = map->buckets[slot];
        if ((uint32_t)((uint64_t)entry >> 32) == hash) {
            if (((const int64_t *)map->keys->data)[sk_map_row(map, entry)] == key) return slot;
        }
        slot = (slot + 1) & mask;
    }
    return slot;
}

static size_t sk_map_slot(const sk_map *map, const void *key, uint64_t hash) {
    if (sk_map_tagged(map)) {
        if (map->kind != SK_KEY_32) return sk_map_slot64(map, *(const int64_t *)key, (uint32_t)hash);
        return sk_map_slot32(map, (uint32_t)hash);
    }
    size_t mask = map->capacity - 1;
    size_t slot = sk_map_home(map, hash);
    while (map->buckets[slot]) {
        size_t index = sk_map_row(map, map->buckets[slot]);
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

#ifdef SK_MAP_COUNTERS
static void sk_map_counter_end(sk_map *map);
static void sk_map_choose(sk_map *map);
static void sk_map_fallback(sk_map *map);
#endif

#ifdef SK_MAP_EDITS
// Iterators remember insertion numbers, never addresses. Deleting a key
// leaves a hole until compaction. New keys get numbers outside the fence
// of every loop already in progress, even after clear and reinsertion.
// FIFO erasures keep a contiguous suffix with implicit insertion numbers.
typedef struct { size_t at; uint64_t next, end; } sk_map_cursor;

static void sk_map_observe(sk_map *map);

static bool sk_map_next(sk_map *map, sk_map_cursor *cursor, int64_t *index) {
    size_t n = map->keys->length, i = cursor->at;
    if (cursor->next >= cursor->end || !n) return false;
    if (!map->observed) {
        sk_map_observe(map);
        n = map->keys->length;
    }
    if (!map->order) {
        uint64_t base = map->issued - n;
        i = cursor->next > base ? (size_t)(cursor->next - base) : 0;
        if (i < map->removed) i = map->removed;
        if (i >= n || base + i >= cursor->end) return false;
        cursor->next = base + i + 1;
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

// Before the first traversal, no cursor can refer to the old insertion
// numbers. Track arbitrary holes with a single bit per physical row.
static size_t sk_map_words(size_t n) { return n / 64 + (n % 64 != 0); }

static bool sk_map_deleted(const sk_map *map, size_t i) {
    if (!map->order) return i < map->removed;
    if (map->observed) return (map->order[i] & 1) != 0;
    return (map->order[i / 64] >> (i % 64)) & 1;
}

static void sk_map_reset_bits(sk_map *map) {
    if (!map->observed && map->order)
        memset(map->order, 0, sk_map_words(map->keys->length) * sizeof(*map->order));
}

static void sk_map_clear(sk_map *map) {
    if (!map->keys->length) return;
    memset(map->buckets, 0, map->capacity * sizeof(*map->buckets));
    sk_map_reset_bits(map);
    sk_array_clear(map->keys);
    sk_array_clear(map->values);
    if (map->hashes) sk_array_clear(map->hashes);
    map->offset = 0;
    map->removed = 0;
}

static void sk_map_move(sk_array *a, size_t to, size_t from) {
    size_t width = a->element_size;
    memcpy(a->data + to * width, a->data + from * width, width);
}

static void sk_map_slide(sk_array *a, size_t prefix) {
    a->length -= prefix;
    memmove(a->data, a->data + prefix * a->element_size, a->length * a->element_size);
}

// Move live rows to the left in insertion order. No search is needed for
// the cursor metadata, and the bucket probe never crosses a new hole.
SK_INLINE void sk_map_relocate(sk_map *map, size_t to, size_t from, bool narrow) {
    if (to == from) return;
    if (narrow) {
        uint32_t *keys = (uint32_t *)map->keys->data;
        unsigned char *values = map->values->data;
        uint32_t hash = keys[from];
        size_t slot = sk_map_slot32(map, hash);
        map->buckets[slot] = sk_map_tag(map, to, hash);
        keys[to] = keys[from];
        memcpy(values + to * 8, values + from * 8, 8);
    } else {
        uint64_t hash = sk_map_hash_at(map, from);
        size_t slot = sk_map_slot(map, sk_key_at(map, from), hash);
        map->buckets[slot] = sk_map_entry(map, to, hash);
        sk_map_move(map->keys, to, from);
        sk_map_move(map->values, to, from);
        if (map->hashes) sk_map_move(map->hashes, to, from);
    }
}

// Only called with a nonzero word, including the masked last word.
SK_INLINE unsigned sk_map_first(uint64_t bits) {
#if defined(_MSC_VER) && !defined(__clang__)
    unsigned long bit;
#if defined(_M_X64) || defined(_M_ARM64)
    _BitScanForward64(&bit, bits);
#else
    if (_BitScanForward(&bit, (unsigned long)bits)) return (unsigned)bit;
    _BitScanForward(&bit, (unsigned long)(bits >> 32));
    bit += 32;
#endif
    return (unsigned)bit;
#else
    return (unsigned)__builtin_ctzll(bits);
#endif
}

SK_INLINE size_t sk_map_pack(sk_map *map, bool narrow) {
    size_t kept = 0, n = map->keys->length;
    if (map->observed) {
        for (size_t i = 0; i < n; ++i) {
            if (map->order[i] & 1) continue;
            sk_map_relocate(map, kept, i, narrow);
            map->order[kept++] = map->order[i];
        }
    } else {
        for (size_t base = 0; base < n; base += 64) {
            uint64_t live = ~map->order[base / 64];
            map->order[base / 64] = 0;
            if (n - base < 64) live &= (UINT64_C(1) << (n - base)) - 1;
            for (; live; live &= live - 1) {
                size_t i = base + sk_map_first(live);
                sk_map_relocate(map, kept++, i, narrow);
            }
        }
    }
    return kept;
}

// Bounded by the number of rows, even after a large reserve. Retarget
// existing buckets in place rather than clearing the whole hash table.
static void sk_map_compact(sk_map *map) {
    if (!map->order) {
        map->offset = (map->offset + map->removed) & (map->capacity - 1);
        sk_map_slide(map->keys, map->removed);
        sk_map_slide(map->values, map->removed);
        if (map->hashes) sk_map_slide(map->hashes, map->removed);
    } else {
        size_t kept = map->kind == SK_KEY_32 && sk_map_tagged(map) && map->values->element_size == 8
            ? sk_map_pack(map, true) : sk_map_pack(map, false);
        map->keys->length = map->values->length = kept;
        if (map->hashes) map->hashes->length = kept;
    }
    map->removed = 0;
}

// The first loop can safely pack away earlier holes. From this point on,
// any nested function may have a live iterator, even through an alias.
static void sk_map_observe(sk_map *map) {
    if (map->mode == SK_MAP_COUNTER) sk_map_counter_end(map);
    if (map->order) {
        if (map->removed) sk_map_compact(map);
        size_t bytes = sk_map_words(map->order_capacity) * sizeof(*map->order);
        sk_leaf_resize(bytes, 0);
        sk_backing(&map->header, bytes, 0);
        free(map->order);
        map->order = NULL;
        map->order_capacity = 0;
    }
    map->observed = true;
}

// Insertion stamps have no outgoing references. Keep them in the same
// ownership domain as the bucket table, with no additional GC object.
static void sk_map_grow_order(sk_map *map, size_t capacity) {
    size_t before = map->observed ? map->order_capacity : sk_map_words(map->order_capacity);
    size_t after = map->observed ? capacity : sk_map_words(capacity);
    size_t previous = before * sizeof(*map->order);
    if (capacity <= map->order_capacity ||
        after > (SIZE_MAX - (map->header.bytes - previous)) / sizeof(*map->order))
        sk_runtime_error("Map is too large");
    size_t bytes = after * sizeof(*map->order);
    if (before == after) { map->order_capacity = capacity; return; }
    uint64_t *order = realloc(map->order, bytes);
    if (!order) sk_runtime_error("out of memory");
    sk_leaf_resize(previous, bytes);
    sk_backing(&map->header, previous, bytes);
    if (!map->observed && bytes > previous) memset(order + before, 0, bytes - previous);
    map->order_capacity = capacity;
    map->order = order;
}

// Allocate deletion metadata only when a deletion breaks FIFO order. Include
// the still-uncompacted prefix, which is already absent from the buckets.
static void sk_map_track_holes(sk_map *map) {
    size_t n = map->keys->length;
    sk_map_grow_order(map, map->keys->capacity);
    if (!map->observed) {
        size_t words = map->removed / 64;
        memset(map->order, 255, words * sizeof(*map->order));
        map->order[words] = (UINT64_C(1) << (map->removed % 64)) - 1;
        return;
    }
    for (size_t i = 0; i < n; ++i)
        map->order[i] = ((map->issued - n + i) << 1) | (i < map->removed);
}

#elif defined(SK_MAP_COUNTERS)
// A plain counted loop reads both columns directly. Once it has started,
// a callback can insert keys through an alias while that loop is live.
static void sk_map_observe(sk_map *map) {
    if (map->mode == SK_MAP_COUNTER) sk_map_counter_end(map);
    map->observed = true;
}

SK_INLINE bool sk_map_deleted(const sk_map *map, size_t i) {
    (void)map;
    (void)i;
    return false;
}
#endif

#ifdef SK_MAP_COUNTERS
// An eight-byte bucket holds a biased total above a projected key. Zero
// in the upper word means empty. In direct mode the slot determines the
// low key bits, so those bits store the row. Probing needs the full tag.
// In that case the existing value column can hold one uint32_t row per
// bucket. The original totals are restored from tags, never from rows.
SK_INLINE uint64_t sk_map_project(const sk_map *map, int64_t key) {
    uint64_t delta = (uint64_t)key - map->origin;
    if (!map->multiplier) return delta;
    delta *= map->multiplier;
    unsigned bits = map->rotation;
    // Rotation puts any mismatch in the shared low bits into the high
    // word. A successful range check therefore proves the entire key.
    delta = (delta >> bits) | (delta << ((64 - bits) & 63));
    return map->compare_key ? (uint32_t)delta : delta;
}

SK_INLINE uint32_t sk_map_counter_tag(const sk_map *map, size_t i) {
    return map->kind == SK_KEY_32 ? ((const uint32_t *)map->keys->data)[i]
        : (uint32_t)sk_map_project(map, ((const int64_t *)map->keys->data)[i]);
}

SK_INLINE size_t sk_map_counter_slot(const sk_map *map, uint32_t hash) {
    size_t mask = map->capacity - 1;
    if (map->row_mask) return (hash ^ ((hash >> 16) & map->fold)) & mask;
    size_t slot = (hash * SK_MAP_FACTOR) >> map->shift;
    while (map->buckets[slot] && (uint32_t)map->buckets[slot] != hash)
        slot = (slot + 1) & mask;
    return slot;
}

SK_INLINE uint32_t sk_map_counter_saved_row(const sk_map *map, size_t slot) {
    uint32_t row;
    memcpy(&row, map->values->data + slot * sizeof(row), sizeof(row));
    return row;
}

SK_INLINE void sk_map_counter_set_row(sk_map *map, size_t slot, size_t pos) {
#ifndef SK_MAP_EDITS
    if (!map->compare_key) return;
#endif
    uint32_t row = (uint32_t)pos;
    memcpy(map->values->data + slot * sizeof(row), &row, sizeof(row));
}

static bool sk_map_counter_place(sk_map *map, uint32_t fold, bool probing) {
    size_t n = map->keys->length;
    const int64_t *values = (const int64_t *)map->values->data;
    map->fold = fold;
    map->row_mask = probing ? 0 : (uint32_t)(map->capacity - 1);
    memset(map->buckets, 0, map->capacity * sizeof(*map->buckets));
    for (size_t i = 0; i < n; ++i) {
        if (sk_map_deleted(map, i)) continue;
        uint32_t hash = sk_map_counter_tag(map, i);
        size_t slot = sk_map_counter_slot(map, hash);
        if (map->buckets[slot]) return false;
        size_t value = (size_t)((uint64_t)(values[i] + INT64_C(2147483648)) << 32);
        map->buckets[slot] = value | (hash & ~map->row_mask) | (i & map->row_mask);
    }
    if (!probing) return true;
#ifndef SK_MAP_EDITS
    if (!map->compare_key) return true;
#endif
    // All totals have been copied. Only now can rows replace them.
    for (size_t i = 0; i < n; ++i) {
        if (sk_map_deleted(map, i)) continue;
        sk_map_counter_set_row(map, sk_map_counter_slot(map, sk_map_counter_tag(map, i)), i);
    }
    return true;
}

// Timestamps and regularly spaced identifiers can use a stride with
// odd factors too. Find a common step only if it can fit the full span.
// For an odd d, multiplication by its inverse restores the quotient
// of a multiple of d and permutes all 64-bit inputs without aliasing.
static void sk_map_stride(sk_map *map, int64_t lo, int64_t hi, unsigned bits) {
    uint64_t span = (uint64_t)hi - (uint64_t)lo, step = span;
    const int64_t *keys = (const int64_t *)map->keys->data;
    for (size_t i = 0; i < map->keys->length; ++i) {
        if (sk_map_deleted(map, i)) continue;
        uint64_t gap = (uint64_t)keys[i] - (uint64_t)lo;
        while (gap) {
            uint64_t rem = step % gap;
            step = gap;
            gap = rem;
        }
        if (step <= (span >> 32)) {
            map->compare_key = true;
            return;
        }
    }
    uint64_t odd = step >> bits, inv = odd;
    // An odd square is 1 mod 8. Each step doubles the correct bits.
    for (int i = 0; i < 5; ++i) inv *= 2 - odd * inv;
    map->multiplier = (size_t)inv;
    uint64_t start = (uint64_t)lo;
    if (lo > 0) {
        // Leave room below the sample, preferring a small origin.
        uint64_t near_zero = start % step;
        if (near_zero > step / 2) near_zero -= step;
        if (((uint64_t)hi - near_zero) / step <= UINT32_MAX) start = near_zero;
    }
    map->origin = start;
}

// Try a translated 32-bit window, skipping any shared alignment bits
// for wider ranges. Arbitrary keys still require a full comparison.
// There is at most one resident for each projected key even during probing.
static void sk_map_counter_begin(sk_map *map) {
    size_t n = map->keys->length;
    const int64_t *values = (const int64_t *)map->values->data;
    const int64_t *keys = (const int64_t *)map->keys->data;
    int64_t lo = INT64_MAX, hi = INT64_MIN;
    // At most one attempt per table size, always before the first loop.
    // A failed placement rebuilds an ordinary checked index.
    map->tried = true;
    map->origin = 0;
    map->rotation = 0;
    map->compare_key = false;
    for (size_t i = 0; i < n; ++i) {
        if (sk_map_deleted(map, i)) continue;
        if (values[i] <= INT32_MIN || values[i] > INT32_MAX) return;
        if (map->kind != SK_KEY_32) {
            if (keys[i] < lo) lo = keys[i];
            if (keys[i] > hi) hi = keys[i];
        }
    }
    map->multiplier = 0;
    if (map->kind != SK_KEY_32) {
        if ((uint64_t)hi - (uint64_t)lo > UINT32_MAX) {
            uint32_t varied = 0;
            for (size_t i = 0; i < n; ++i)
                if (!sk_map_deleted(map, i)) varied |= (uint32_t)keys[i] ^ (uint32_t)lo;
            unsigned bits = 0;
            while (bits < 32 && !(varied & (UINT32_C(1) << bits))) ++bits;
            map->rotation = (unsigned char)bits;
            map->multiplier = 1;
            if (((uint64_t)hi - (uint64_t)lo) >> bits > UINT32_MAX) {
                sk_map_stride(map, lo, hi, bits);
            } else {
                uint64_t mask = (uint64_t)UINT32_MAX << bits;
                uint64_t start = (uint64_t)lo & ~mask;
                map->origin = ((uint64_t)hi & ~mask) == start ? start : (uint64_t)lo;
            }
        } else if (((uint64_t)hi >> 32) == ((uint64_t)lo >> 32)) {
            map->origin = (uint64_t)lo & ~UINT64_C(0xffffffff);
        } else if (lo >= INT32_MIN && hi <= INT32_MAX) {
            map->origin = (uint64_t)INT32_MIN;
        } else {
            map->origin = (uint64_t)lo;
        }
    }
    map->mode = SK_MAP_COUNTER;
    if (!sk_map_counter_place(map, 0, false) && !sk_map_counter_place(map, UINT32_MAX, false) &&
        !sk_map_counter_place(map, 0, true)) {
        map->sample = SIZE_MAX;
        if (map->kind == SK_KEY_INT) sk_map_fallback(map);
        else sk_map_choose(map);
        return;
    }
#ifdef SK_MAP_EDITS
    map->offset = 0;
#endif
    map->values->length = 0;
}

SK_INLINE int64_t sk_map_counter_value(size_t entry) {
    return (int64_t)((uint64_t)entry >> 32) - INT64_C(2147483648);
}

static void sk_map_counter_end(sk_map *map) {
    // No iterator can have observed these rows. Restore just the live
    // totals, moving keys left in order while their tags are still valid.
    // Once conversion starts the old slot-to-row table is never read again.
    size_t n = map->keys->length, kept = 0, live = n;
#ifdef SK_MAP_EDITS
    live -= map->removed;
#endif
    sk_array_reserve(map->values, (int64_t)live);
    if (map->ready > map->values->capacity) map->ready = map->values->capacity;
    int64_t *values = (int64_t *)map->values->data;
    for (size_t i = 0; i < n; ++i) {
        if (sk_map_deleted(map, i)) continue;
        uint32_t hash = sk_map_counter_tag(map, i);
        values[kept] = sk_map_counter_value(map->buckets[sk_map_counter_slot(map, hash)]);
#ifdef SK_MAP_EDITS
        if (i != kept) sk_map_move(map->keys, kept, i);
#endif
        ++kept;
    }
#ifdef SK_MAP_EDITS
    sk_map_reset_bits(map);
    map->offset = map->removed = 0;
#endif
    map->keys->length = map->values->length = kept;
    // The temporary projection can distinguish keys with equal folded
    // fingerprints. Only a common high word proves the old tags unique.
    if (map->kind != SK_KEY_32 && !map->common) {
        map->kind = SK_KEY_INT;
        map->sample = SIZE_MAX;
        sk_map_fallback(map);
    } else {
        sk_map_choose(map);
    }
}

#ifdef SK_MAP_EDITS
static void sk_map_counter_pack(sk_map *map) {
    size_t n = map->keys->length, kept = 0, mask = map->capacity - 1;
    if (!map->order) {
        map->offset = (map->offset + map->removed) & mask;
        sk_map_slide(map->keys, map->removed);
    } else {
        unsigned char *keys = map->keys->data;
        const bool wide = map->kind != SK_KEY_32;
        for (size_t base = 0; base < n; base += 64) {
            uint64_t live = ~map->order[base / 64];
            map->order[base / 64] = 0;
            if (n - base < 64) live &= (UINT64_C(1) << (n - base)) - 1;
            for (; live; live &= live - 1) {
                size_t i = base + sk_map_first(live);
                uint32_t hash;
                if (wide) {
                    int64_t key = ((int64_t *)keys)[i];
                    ((int64_t *)keys)[kept] = key;
                    hash = (uint32_t)sk_map_project(map, key);
                } else {
                    hash = ((uint32_t *)keys)[i];
                    ((uint32_t *)keys)[kept] = hash;
                }
                size_t slot = sk_map_counter_slot(map, hash);
                if (map->row_mask) map->buckets[slot] = (map->buckets[slot] & ~mask) | kept;
                else sk_map_counter_set_row(map, slot, kept);
                ++kept;
            }
        }
        map->keys->length = kept;
        map->offset = 0;
    }
    map->removed = 0;
}

#endif

static bool sk_map_counter_room(sk_map *map) {
    size_t limit = map->capacity - map->capacity / 4;
#ifdef SK_MAP_EDITS
    if (map->removed >= map->capacity / 8) {
        sk_map_counter_pack(map);
        return true;
    }
    if (map->order && map->order_capacity < limit) sk_map_grow_order(map, limit);
#endif
    if (map->ready >= limit) return false;
    sk_array_reserve(map->keys, (int64_t)limit);
    map->ready = limit;
    return true;
}

SK_INLINE size_t sk_map_counter_row(const sk_map *map, size_t slot) {
    size_t pos = map->row_mask ? map->buckets[slot] : sk_map_counter_saved_row(map, slot);
    return sk_map_row(map, pos + 1);
}

SK_INLINE bool sk_map_counter_key(const sk_map *map, size_t slot, int64_t key) {
    return !map->compare_key || ((const int64_t *)map->keys->data)[sk_map_counter_row(map, slot)] == key;
}

SK_INLINE size_t sk_map_counter_find(const sk_map *map, const void *key, bool wide) {
    uint64_t tag = wide ? sk_map_project(map, *(const int64_t *)key) : *(const uint32_t *)key;
    if (tag > UINT32_MAX) return SIZE_MAX;
    size_t slot = sk_map_counter_slot(map, (uint32_t)tag);
    size_t entry = map->buckets[slot];
    if (!entry || (((uint32_t)entry ^ tag) & ~map->row_mask)) return SIZE_MAX;
    if (wide && !sk_map_counter_key(map, slot, *(const int64_t *)key)) return SIZE_MAX;
    return slot;
}

// A reserve or resize can leave fewer rows than buckets. Each Int in
// the value allocation has enough space for two saved row numbers.
SK_INLINE bool sk_map_can_count(const sk_map *map) {
    return !map->tried && !map->observed && map->capacity >= 2048 && sk_map_tagged(map) &&
           map->sample == SIZE_MAX && map->ready >= map->capacity / 2;
}

SK_INLINE bool sk_map_counter_add(sk_map *map, uint32_t hash, int64_t fallback,
                                  int64_t amount, int64_t key, bool wide) {
    size_t slot = sk_map_counter_slot(map, hash);
    size_t entry = map->buckets[slot];
    if (entry) {
        if (((uint32_t)entry ^ hash) & ~map->row_mask) return false;
        if (wide && !sk_map_counter_key(map, slot, key)) return false;
        // A biased total in [1, UINT32_MAX] is exact. Larger changes and
        // the reserved zero return to checked full-width addition.
        uint64_t total = ((uint64_t)entry >> 32) + (uint64_t)amount;
        if (total - 1 >= UINT32_MAX) return false;
        map->buckets[slot] = (uint32_t)entry | (size_t)(total << 32);
        return true;
    }
    int64_t value = sk_add(fallback, amount);
    if (value <= INT32_MIN || value > INT32_MAX) return false;
#ifdef SK_MAP_EDITS
    if (map->issued == (UINT64_MAX >> 1)) return false;
#endif
    if (map->keys->length >= map->ready && !sk_map_counter_room(map)) return false;
    size_t n = map->keys->length;
#ifdef SK_MAP_EDITS
    ++map->issued;
#endif
    if (wide) ((int64_t *)map->keys->data)[n] = key;
    else ((uint32_t *)map->keys->data)[n] = hash;
    map->keys->length = n + 1;
    size_t tag = (size_t)((uint64_t)(value + INT64_C(2147483648)) << 32);
    size_t pos = sk_map_position(map, n) - 1;
    map->buckets[slot] = tag | (hash & ~map->row_mask) | (pos & map->row_mask);
    if (!map->row_mask) sk_map_counter_set_row(map, slot, pos);
    return true;
}

#endif

#ifdef SK_MAP_EDITS
SK_INLINE bool sk_map_counter_remove(sk_map *map, uint32_t hash, int64_t key, bool wide) {
    size_t slot = sk_map_counter_slot(map, hash);
    size_t entry = map->buckets[slot];
    if (!entry || (((uint32_t)entry ^ hash) & ~map->row_mask)) return false;
    if (wide && !sk_map_counter_key(map, slot, key)) return false;
    size_t at = sk_map_counter_row(map, slot);
    if (!map->order && at != map->removed) sk_map_track_holes(map);
    if (!map->row_mask) {
        size_t mask = map->capacity - 1;
        for (size_t j = (slot + 1) & mask; map->buckets[j]; j = (j + 1) & mask) {
            size_t home = ((uint32_t)map->buckets[j] * SK_MAP_FACTOR) >> map->shift;
            if (((slot - home) & mask) < ((j - home) & mask)) {
                sk_map_counter_set_row(map, slot, sk_map_counter_saved_row(map, j));
                map->buckets[slot] = map->buckets[j];
                slot = j;
            }
        }
    }
    map->buckets[slot] = 0;
    if (map->order) map->order[at / 64] |= UINT64_C(1) << (at % 64);
    ++map->removed;
    if (map->removed >= map->keys->length - map->removed) sk_map_counter_pack(map);
    return true;
}

SK_INLINE bool sk_map_erase(sk_map *map, size_t slot, bool tagged) {
    if (!sk_map_resident(map, slot)) return false;
    size_t at = sk_map_row(map, map->buckets[slot]);
    size_t n = map->keys->length;
    if (!map->order && at != map->removed) sk_map_track_holes(map);
    // Direct tables never have displaced entries to repair.
    if (map->mode == SK_MAP_PROBE) {
        // A probe must reach every remaining entry before meeting a hole.
        // Shift only entries whose original probe sequence crossed this slot.
        size_t mask = map->capacity - 1;
        for (size_t j = (slot + 1) & mask; map->buckets[j]; j = (j + 1) & mask) {
            size_t entry = map->buckets[j];
            uint64_t hash = tagged ? (uint64_t)entry >> 32 : sk_map_hash_at(map, sk_map_row(map, entry));
            size_t home = tagged ? sk_map_home32(map, (uint32_t)hash) : sk_map_home(map, hash);
            if (((slot - home) & mask) < ((j - home) & mask)) {
                map->buckets[slot] = map->buckets[j];
                slot = j;
            }
        }
    }
    map->buckets[slot] = 0;
    if (map->order) {
        if (map->observed) map->order[at] |= 1;
        else map->order[at / 64] |= UINT64_C(1) << (at % 64);
    }
    // A deleted managed value must stop retaining its graph immediately.
    if (map->keys->trace) memset(map->keys->data + at * map->keys->element_size, 0, map->keys->element_size);
    if (map->values->trace) memset(map->values->data + at * map->values->element_size, 0, map->values->element_size);
    ++map->removed;
    if (map->removed >= n - map->removed) sk_map_compact(map);
    return true;
}

static bool sk_map_remove(sk_map *map, const void *key) {
    if (map->mode == SK_MAP_COUNTER) sk_map_counter_end(map);
    size_t slot = sk_map_slot(map, key, sk_key_hash(map->kind, key));
    return sk_map_erase(map, slot, sk_map_tagged(map));
}

SK_INLINE bool sk_map_remove32(sk_map *map, const void *key) {
    if (map->mode == SK_MAP_COUNTER) return sk_map_counter_remove(map, *(const uint32_t *)key, 0, false);
    if (sizeof(size_t) != 8 || map->capacity > UINT32_MAX) return sk_map_remove(map, key);
    size_t slot = sk_map_slot32(map, *(const uint32_t *)key);
    return sk_map_erase(map, slot, true);
}

SK_INLINE bool sk_map_remove64(sk_map *map, const void *key) {
    if (map->mode == SK_MAP_COUNTER) {
        uint64_t tag = sk_map_project(map, *(const int64_t *)key);
        return tag <= UINT32_MAX && sk_map_counter_remove(map, (uint32_t)tag, *(const int64_t *)key, true);
    }
    if (sizeof(size_t) != 8 || map->capacity > UINT32_MAX) return sk_map_remove(map, key);
    uint32_t hash = (uint32_t)sk_map_int_hash(map->kind, key);
    return sk_map_erase(map, sk_map_slot64(map, *(const int64_t *)key, hash), true);
}
#endif

static void sk_map_reindex(sk_map *map) {
    size_t mask = map->capacity - 1;
    for (size_t i = 0; i < map->keys->length; ++i) {
#ifdef SK_MAP_EDITS
        if (sk_map_deleted(map, i)) continue;
#endif
        uint64_t hash = sk_map_hash_at(map, i);
        size_t slot = sk_map_home(map, hash);
        while (map->buckets[slot]) slot = (slot + 1) & mask;
        map->buckets[slot] = sk_map_entry(map, i, hash);
    }
}

static void sk_map_fallback(sk_map *map) {
    map->mode = SK_MAP_PROBE;
    map->fold = 0;
    memset(map->buckets, 0, map->capacity * sizeof(*map->buckets));
    sk_map_reindex(map);
}

// Try all live keys, never just a prefix. Changing buckets leaves row
// numbers, insertion order and any active iterators intact. A partial
// result is discarded by the next placement or the fallback rebuild.
static bool sk_map_place(sk_map *map, uint32_t fold) {
    map->fold = fold;
    memset(map->buckets, 0, map->capacity * sizeof(*map->buckets));
    for (size_t i = 0; i < map->keys->length; ++i) {
#ifdef SK_MAP_EDITS
        if (sk_map_deleted(map, i)) continue;
#endif
        uint32_t tag = (uint32_t)sk_map_hash_at(map, i);
        size_t slot = sk_map_home32(map, tag);
        if (map->buckets[slot]) return false;
        map->buckets[slot] = sk_map_entry(map, i, tag);
    }
    return true;
}

// At most two attempts and one return to probing per table size. Delay
// the attempts after a large reserve so clearing the buckets takes work
// proportional to the number of rows already inserted.
static void sk_map_choose(sk_map *map) {
    map->sample = SIZE_MAX;
    map->mode = SK_MAP_DIRECT;
    if (!sk_map_place(map, 0) && !sk_map_place(map, UINT32_MAX)) sk_map_fallback(map);
}

static void sk_map_resize(sk_map *map, size_t capacity) {
    size_t old_capacity = map->capacity;
#ifdef SK_MAP_COUNTERS
    map->tried = false;
    map->changes = 0;
#endif
    size_t initial = map->header.bytes - old_capacity * sizeof(*map->buckets);
    if (!capacity || capacity > (SIZE_MAX - initial) / sizeof(*map->buckets)) sk_runtime_error("Map is too large");
    map->capacity = capacity;
    if (map->kind == SK_KEY_FOLDED && capacity > UINT32_MAX) {
        map->common = false;
        map->kind = SK_KEY_INT;
    }
    if (sk_map_uses_product(map)) {
        map->shift = 32;
        for (size_t n = capacity; n > 1 && map->shift; n >>= 1) --map->shift;
    }
#ifdef SK_MAP_EDITS
    map->offset = 0;
#endif
    free(map->buckets);
    map->buckets = calloc(capacity, sizeof(*map->buckets));
    if (!map->buckets) sk_runtime_error("out of memory");
    sk_backing(&map->header, old_capacity * sizeof(*map->buckets), capacity * sizeof(*map->buckets));
    sk_leaf_resize(old_capacity * sizeof(*map->buckets), capacity * sizeof(*map->buckets));
    map->mode = SK_MAP_PROBE;
    map->fold = 0;
    map->sample = SIZE_MAX;
    if (map->kind != SK_KEY_INT && sk_map_tagged(map) && capacity >= 2048)
        map->sample = capacity / 16 > 512 ? capacity / 16 : 512;
    if (map->keys->length >= map->sample) sk_map_choose(map);
    else sk_map_reindex(map);
}

// Recompute after any reserve or slow insertion. Compaction and clear
// cannot shrink the columns. A newly created deletion bitmap or stamp
// array always covers the entire key capacity.
static void sk_map_room(sk_map *map) {
    size_t room = map->capacity - map->capacity / 4;
    if (room > map->keys->capacity) room = map->keys->capacity;
    if (room > map->values->capacity) room = map->values->capacity;
    if (room > map->sample) room = map->sample;
#ifdef SK_MAP_EDITS
    if (map->order && room > map->order_capacity) room = map->order_capacity;
#endif
    map->ready = room;
}

static void sk_map_reserve(sk_map *map, int64_t requested) {
#ifdef SK_MAP_COUNTERS
    if (map->mode == SK_MAP_COUNTER) sk_map_counter_end(map);
#endif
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
    sk_map_room(map);
}

static sk_map *sk_map_make(sk_key_kind kind, size_t value_size, sk_trace trace) {
    sk_map *map = calloc(1, sizeof(*map));
    if (!map) sk_runtime_error("out of memory");
    sk_track(&map->header, SK_MAP, sizeof(*map));
    map->kind = kind;
    if (sizeof(size_t) == 8 && kind == SK_KEY_INT) {
        map->kind = SK_KEY_FOLDED;
        map->common = true;
    }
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
    // A high-word mismatch is a cheap miss on reads. At insertion only,
    // record the first range or permanently enable full key comparisons.
    if (map->common && slot == SIZE_MAX) {
        uint32_t upper = (uint32_t)((uint64_t)*(const int64_t *)key >> 32);
        if (!map->keys->length) map->upper = upper;
        else if (map->upper != upper) map->common = false;
        slot = sk_map_slot(map, key, hash);
    }
    if (map->keys->length >= map->capacity - map->capacity / 4) {
#ifdef SK_MAP_EDITS
        if (map->removed >= map->capacity / 8) sk_map_compact(map);
        else
#endif
        {
            sk_key_kind kind = map->kind;
            sk_map_resize(map, map->capacity * 2);
            if (map->kind != kind) hash = sk_key_hash(map->kind, key);
        }
        slot = sk_map_slot(map, key, hash);
    }
    if (map->keys->length >= map->sample) {
        sk_map_choose(map);
        slot = sk_map_slot(map, key, hash);
    }
    if (slot == SIZE_MAX) {
        // Two different tags in a direct slot need probing. Only an
        // actual tag collision needs full mixing and a new hash for key.
        if (map->kind == SK_KEY_FOLDED && (map->mode == SK_MAP_PROBE ||
            (uint32_t)((uint64_t)map->buckets[sk_map_home32(map, (uint32_t)hash)] >> 32) == (uint32_t)hash)) {
            map->common = false;
            map->kind = SK_KEY_INT;
            map->sample = SIZE_MAX;
            hash = sk_key_hash(map->kind, key);
        }
        sk_map_fallback(map);
        slot = sk_map_slot(map, key, hash);
    }
    // Never allocate rows that cannot fit before the next rehash. This
    // matters when a reserved table fills with live and deleted entries.
    size_t limit = map->capacity - map->capacity / 4;
    if (map->keys->length == map->keys->capacity && map->keys->length > limit / 2) {
        sk_array_reserve(map->keys, (int64_t)limit);
        if (map->hashes) sk_array_reserve(map->hashes, (int64_t)limit);
    }
    // Counter mode can leave the two columns at different capacities.
    if (map->values->length == map->values->capacity && map->values->length > limit / 2)
        sk_array_reserve(map->values, (int64_t)limit);
#ifdef SK_MAP_EDITS
    if (map->issued == (UINT64_MAX >> 1)) sk_runtime_error("Map insertion limit reached");
    if (map->order) {
        if (map->keys->length == map->order_capacity)
            sk_map_grow_order(map, map->order_capacity > limit / 2 ? limit : map->order_capacity * 2);
        if (map->observed) map->order[map->keys->length] = map->issued << 1;
    }
    ++map->issued;
#endif
    sk_array_push(map->keys, key, map->keys->element_size);
    sk_array_push(map->values, value, size);
    if (map->hashes) sk_array_push(map->hashes, &hash, sizeof(hash));
    map->buckets[slot] = sk_map_entry(map, map->keys->length - 1, hash);
    sk_map_room(map);
}

static void sk_map_set(sk_map *map, const void *key, const void *value, size_t size) {
#ifdef SK_MAP_COUNTERS
    if (map->mode == SK_MAP_COUNTER) sk_map_counter_end(map);
#endif
    uint64_t hash = sk_key_hash(map->kind, key);
    size_t slot = sk_map_slot(map, key, hash);
    size_t entry = sk_map_resident(map, slot);
    if (entry) sk_array_set(map->values, (int64_t)sk_map_row(map, entry), value, size);
    else sk_map_insert(map, key, hash, slot, value, size);
}

static inline void sk_map_add_hashed(sk_map *map, const void *key, uint64_t hash,
                                     int64_t fallback, int64_t amount) {
    size_t slot = sk_map_slot(map, key, hash);
    size_t entry = sk_map_resident(map, slot);
    if (entry) {
        int64_t *value = (int64_t *)map->values->data + sk_map_row(map, entry);
        *value = sk_add(*value, amount);
    } else {
        int64_t value = sk_add(fallback, amount);
        sk_map_insert(map, key, hash, slot, &value, sizeof(value));
    }
}

static void sk_map_add_int(sk_map *map, const void *key, int64_t fallback, int64_t amount) {
#ifdef SK_MAP_COUNTERS
    if (map->mode == SK_MAP_COUNTER) sk_map_counter_end(map);
#endif
    sk_map_add_hashed(map, key, sk_key_hash(map->kind, key), fallback, amount);
}

SK_INLINE void sk_map_accumulate(sk_map *map, const void *key, int64_t fallback, int64_t amount,
                                 uint64_t hash, size_t width) {
    size_t slot = width == sizeof(uint32_t)
        ? sk_map_slot32(map, (uint32_t)hash) : sk_map_slot64(map, *(const int64_t *)key, (uint32_t)hash);
    size_t entry = sk_map_resident(map, slot);
    if (entry) {
        int64_t *value = (int64_t *)map->values->data + sk_map_row(map, entry);
        *value = sk_add(*value, amount);
        return;
    }
    int64_t total = sk_add(fallback, amount);
    size_t n = map->keys->length;
    if (n >= map->ready || slot == SIZE_MAX
#ifdef SK_MAP_EDITS
        || map->issued == (UINT64_MAX >> 1)
#endif
    ) {
        sk_map_insert(map, key, hash, slot, &total, sizeof(total));
#ifdef SK_MAP_COUNTERS
        // Only the specialized Int accumulation helpers reach this path.
        if (sk_map_can_count(map)) sk_map_counter_begin(map);
#endif
        return;
    }
#ifdef SK_MAP_EDITS
    if (map->order && map->observed) map->order[n] = map->issued << 1;
    ++map->issued;
#endif
    memcpy(map->keys->data + n * width, key, width);
    memcpy(map->values->data + n * sizeof(total), &total, sizeof(total));
    map->keys->length = map->values->length = n + 1;
    map->buckets[slot] = sk_map_tag(map, n, hash);
}

SK_INLINE void sk_map_add32(sk_map *map, const void *key, int64_t fallback, int64_t amount) {
    if (sizeof(size_t) != 8 || map->capacity > UINT32_MAX) {
        sk_map_add_int(map, key, fallback, amount);
        return;
    }
#ifdef SK_MAP_COUNTERS
    if (map->mode == SK_MAP_COUNTER) {
        if (sk_map_counter_add(map, *(const uint32_t *)key, fallback, amount, 0, false)) return;
        sk_map_counter_end(map);
    }
#endif
    sk_map_accumulate(map, key, fallback, amount, *(const uint32_t *)key, sizeof(uint32_t));
}

#ifdef SK_MAP_COUNTERS
static bool sk_map_widen(sk_map *map, uint32_t tag, int64_t fallback, int64_t amount, int64_t key) {
#ifndef SK_MAP_EDITS
    // A probing index without deletion may not have stored the rows.
    if (!map->row_mask) return false;
#endif
    if (!map->multiplier) map->multiplier = 1;
    map->compare_key = true;
    map->common = false;
    return sk_map_counter_add(map, tag, fallback, amount, key, true);
}
#endif

SK_INLINE void sk_map_add64(sk_map *map, const void *key, int64_t fallback, int64_t amount) {
    if (sizeof(size_t) != 8 || map->capacity > UINT32_MAX) {
        sk_map_add_int(map, key, fallback, amount);
        return;
    }
#ifdef SK_MAP_COUNTERS
    if (map->mode == SK_MAP_COUNTER) {
        int64_t value = *(const int64_t *)key;
        uint64_t tag = sk_map_project(map, value);
        if (tag <= UINT32_MAX) {
            if (sk_map_counter_add(map, (uint32_t)tag, fallback, amount, value, true)) return;
        } else if (sk_map_widen(map, (uint32_t)tag, fallback, amount, value)) return;
        sk_map_counter_end(map);
    }
#endif
    sk_map_accumulate(map, key, fallback, amount, sk_map_int_hash(map->kind, key), sizeof(int64_t));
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
#ifdef SK_MAP_COUNTERS
    if (map->mode == SK_MAP_COUNTER) {
        size_t slot = sk_map_counter_find(map, key, map->kind != SK_KEY_32);
        if (slot == SIZE_MAX) return false;
        if (result) {
            sk_array_check_element_size(map->values, size);
            int64_t value = sk_map_counter_value(map->buckets[slot]);
            memcpy(result, &value, sizeof(value));
        }
        return true;
    }
#endif
    size_t slot = sk_map_slot(map, key, sk_key_hash(map->kind, key));
    size_t entry = sk_map_resident(map, slot);
    if (!entry) return false;
    if (result) sk_array_get(map->values, (int64_t)sk_map_row(map, entry), result, size);
    return true;
}

static size_t sk_map_index(sk_map *map, const void *key) {
#ifdef SK_MAP_COUNTERS
    if (map->mode == SK_MAP_COUNTER) sk_map_counter_end(map);
#endif
    size_t slot = sk_map_slot(map, key, sk_key_hash(map->kind, key));
    size_t entry = sk_map_resident(map, slot);
    if (!entry) sk_runtime_error("Map key not found");
    return sk_map_row(map, entry);
}

#ifdef SK_MAP_COUNTERS
// Compound updates require an existing key. Only effect-free right-hand
// sides use this helper. Calls must keep the read and the write separate.
SK_INLINE void sk_map_change(sk_map *map, const void *key, int64_t amount, bool subtract, bool wide) {
    if (map->mode == SK_MAP_COUNTER) {
        size_t slot = sk_map_counter_find(map, key, wide);
        if (slot == SIZE_MAX) sk_runtime_error("Map key not found");
        size_t entry = map->buckets[slot];
        uint64_t old = (uint64_t)entry >> 32;
        uint64_t total = subtract ? old - (uint64_t)amount : old + (uint64_t)amount;
        if (total - 1 < UINT32_MAX) {
            map->buckets[slot] = (uint32_t)entry | (size_t)(total << 32);
            return;
        }
        // Restore full-width values before retrying a wider result, including
        // overflow. No intermediate negation is needed for INT64_MIN.
    }
    size_t row = sk_map_index(map, key);
    int64_t *value = (int64_t *)map->values->data + row;
    *value = subtract ? sk_sub(*value, amount) : sk_add(*value, amount);
    if (sk_map_can_count(map) && ++map->changes >= map->capacity / 4) sk_map_counter_begin(map);
}
#endif

static void sk_map_get(const sk_map *map, const void *key, void *result, size_t size) {
    if (!sk_map_lookup(map, key, result, size)) sk_runtime_error("Map key not found");
}
