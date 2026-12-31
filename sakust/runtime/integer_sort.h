// Specialize for each requested integer type. Copy between byte-addressed
// array storage and locals without imposing alignment or aliasing rules.
// The algorithm never invokes user code or reaches a GC safe point.
typedef SK_SORT_TYPE sk_ord_value;
typedef SK_SORT_UNSIGNED sk_ord_bits;

SK_INLINE sk_ord_bits sk_ord_key(const unsigned char *data, size_t i) {
    sk_ord_bits bits;
    memcpy(&bits, data + i * sizeof(bits), sizeof(bits));
    return (sk_ord_bits)(bits ^ SK_SORT_BIAS);
}

SK_INLINE void sk_ord_store(unsigned char *data, size_t i, sk_ord_bits key) {
    sk_ord_bits bits = (sk_ord_bits)(key ^ SK_SORT_BIAS);
    memcpy(data + i * sizeof(bits), &bits, sizeof(bits));
}

SK_INLINE void sk_ord_place(unsigned char *data, size_t i, size_t position) {
    int64_t index = (int64_t)position;
    memcpy(data + i * sizeof(index), &index, sizeof(index));
}

static void sk_ord_small(const unsigned char *src, unsigned char *dest, size_t n, bool positions) {
    for (size_t i = 0; i < n; ++i) {
        sk_ord_bits key = sk_ord_key(src, i);
        size_t j = i;
        if (positions) {
            while (j) {
                int64_t prev;
                memcpy(&prev, dest + (j - 1) * sizeof(prev), sizeof(prev));
                if (sk_ord_key(src, (size_t)prev) <= key) break;
                sk_ord_place(dest, j--, (size_t)prev);
            }
            sk_ord_place(dest, j, i);
        } else {
            while (j) {
                sk_ord_bits prev = sk_ord_key(dest, j - 1);
                if (prev <= key) break;
                sk_ord_store(dest, j--, prev);
            }
            sk_ord_store(dest, j, key);
        }
    }
}

// Reverse equal-key groups as units to preserve the order within each group.
static void sk_ord_reverse(const unsigned char *src, unsigned char *dest, size_t n, bool positions) {
    if (positions) {
        for (size_t end = n; end;) {
            size_t first = end - 1;
            sk_ord_bits same = sk_ord_key(src, first);
            while (first && sk_ord_key(src, first - 1) == same) --first;
            size_t out = n - end;
            for (size_t i = first; i < end; ++i) sk_ord_place(dest, out++, i);
            end = first;
        }
    } else {
        for (size_t i = 0; i < n / 2; ++i) {
            size_t j = n - 1 - i;
            sk_ord_bits left = sk_ord_key(src, i);
            sk_ord_store(dest, i, sk_ord_key(src, j));
            sk_ord_store(dest, j, left);
        }
        if (n & 1) sk_ord_store(dest, n / 2, sk_ord_key(src, n / 2));
    }
}

static bool sk_ord_count(const unsigned char *src, unsigned char *dest, size_t n, bool positions,
                         sk_ord_bits low, size_t span) {
    uint32_t *counts = (uint32_t *)calloc(span + 1, sizeof(uint32_t));
    if (!counts) return false;
    for (size_t i = 0; i < n; ++i) ++counts[sk_ord_key(src, i) - low];
    size_t out = 0;
    if (positions) {
        for (size_t k = 0; k <= span; ++k) {
            uint32_t amount = counts[k];
            counts[k] = (uint32_t)out;
            out += amount;
        }
        for (size_t i = 0; i < n; ++i) sk_ord_place(dest, counts[sk_ord_key(src, i) - low]++, i);
    } else {
        for (size_t k = 0; k <= span; ++k) {
            size_t end = out + counts[k];
            while (out < end) sk_ord_store(dest, out++, (sk_ord_bits)(low + k));
        }
    }
    free(counts);
    return true;
}

// A mask describes the bits that can vary inside a bucket. An entire
// constant gap can be skipped. If fewer than eight bits remain the final
// digit can overlap its predecessor, whose ordering takes precedence.
SK_INLINE unsigned sk_ord_width(uint64_t value) {
#if defined(__GNUC__) || defined(__clang__)
    return value ? 64u - (unsigned)__builtin_clzll(value) : 0u;
#else
    unsigned bits = 0;
    while (value) { ++bits; value >>= 1; }
    return bits;
#endif
}

SK_INLINE unsigned sk_ord_digit(sk_ord_bits key, sk_ord_bits low, unsigned shift, unsigned mask) {
    return (unsigned)((uint64_t)(key - low) >> shift) & mask;
}

typedef struct sk_ord_plan {
    uint32_t rows[8][256];
    unsigned shifts[8], count;
} sk_ord_plan;

// The caller guarantees n <= UINT32_MAX. Scan the common two and three
// digit cases once, then prefix-sum counters in place. Omit uniform digits.
static bool sk_ord_plan_digits(sk_ord_plan *plan, const unsigned char *src, size_t n,
                               sk_ord_bits low, uint64_t mask, unsigned limit) {
    unsigned count = 0;
    while (mask && count < limit) {
        unsigned width = sk_ord_width(mask);
        unsigned shift = width > 8 ? width - 8 : 0;
        plan->shifts[count++] = shift;
        mask &= (UINT64_C(1) << shift) - 1;
    }
    memset(plan->rows, 0, count * sizeof(*plan->rows));
    if (count == 2 || count == 3) {
        unsigned a = plan->shifts[0], b = plan->shifts[1];
        unsigned c = count == 3 ? plan->shifts[2] : 0;
        for (size_t i = 0; i < n; ++i) {
            uint64_t v = (uint64_t)(sk_ord_key(src, i) - low);
            ++plan->rows[0][(v >> a) & 255];
            ++plan->rows[1][(v >> b) & 255];
            if (count == 3) ++plan->rows[2][(v >> c) & 255];
        }
    } else {
        for (size_t i = 0; i < n; ++i) {
            uint64_t v = (uint64_t)(sk_ord_key(src, i) - low);
            for (unsigned p = 0; p < count; ++p) ++plan->rows[p][(v >> plan->shifts[p]) & 255];
        }
    }
    plan->count = count;
    for (unsigned p = 0; p < count; ++p) {
        uint32_t *row = plan->rows[p];
        uint32_t sum = 0;
        for (unsigned k = 0; k < 256; ++k) {
            uint32_t amount = row[k];
            if (amount == n) { plan->shifts[p] = 64; break; }
            row[k] = sum;
            sum += amount;
        }
    }
    return !mask;
}

// Expand backwards. When using a prefix, insert into the already expanded
// suffix, preserving ties. If the work budget runs out the next attempt
// regenerates the entire permutation from the untouched source.
static bool sk_ord_expand(const unsigned char *src, unsigned char *dest, size_t n, bool exact) {
    size_t budget = n;
    sk_ord_bits prior = (sk_ord_bits)-1;
    for (size_t i = n; i-- > 0;) {
        uint32_t index;
        memcpy(&index, dest + i * sizeof(index), sizeof(index));
        size_t j = i;
        if (!exact) {
            sk_ord_bits key = sk_ord_key(src, index);
            if (key > prior) {
                while (j + 1 < n) {
                    int64_t prev;
                    memcpy(&prev, dest + (j + 1) * sizeof(prev), sizeof(prev));
                    if (sk_ord_key(src, (size_t)prev) >= key) break;
                    sk_ord_place(dest, j++, (size_t)prev);
                }
                if (j - i > budget) return false;
                budget -= j - i;
            } else prior = key;
        }
        sk_ord_place(dest, j, index);
    }
    return true;
}

// Convert histogram counts to starting offsets. Dividing the sum of squares
// by n gives the mean bucket size seen by one element. Correlated digits can
// fool this estimate, so partial passes still check every complete key.
static uint64_t sk_ord_ranges(uint32_t *row, unsigned bins) {
    uint64_t squares = 0;
    uint32_t sum = 0;
    for (unsigned i = 0; i < bins; ++i) {
        uint32_t amount = row[i];
        squares += (uint64_t)amount * amount;
        row[i] = sum;
        sum += amount;
    }
    return squares;
}

// Use otherwise unused bits of a position to carry the high digit through
// the first scatter. The second pass needs no random access to the keys.
static bool sk_ord_packed(const unsigned char *src, unsigned char *dest, size_t n,
                          sk_ord_bits low, uint64_t mask) {
    enum { width = 11, bins = 1 << width, shift = 32 - width };
    if (n > (UINT32_C(1) << shift) || n < 16384) return false;
    unsigned bits = sk_ord_width(mask);
    if (bits <= width) return false;
    unsigned high = bits - width;
    uint64_t rest = mask & ((UINT64_C(1) << high) - 1);
    if (!rest) return false;
    unsigned remain = sk_ord_width(rest);
    unsigned lower = remain > width ? remain - width : 0;
    bool exact = !(rest & ((UINT64_C(1) << lower) - 1));
    uint32_t first[bins] = {0}, second[bins] = {0};
    for (size_t i = 0; i < n; ++i) {
        uint64_t v = (uint64_t)(sk_ord_key(src, i) - low);
        ++first[(v >> lower) & (bins - 1)];
        ++second[(v >> high) & (bins - 1)];
    }
    uint64_t f = sk_ord_ranges(first, bins), s = sk_ord_ranges(second, bins);
    if (!exact && (f / n) * (s / n) > n) return false;
    unsigned char *other = dest + n * sizeof(uint32_t);
    for (uint32_t i = 0; i < n; ++i) {
        uint64_t v = (uint64_t)(sk_ord_key(src, i) - low);
        size_t at = first[(v >> lower) & (bins - 1)]++;
        uint32_t pair = i | ((uint32_t)(v >> high) << shift);
        memcpy(other + at * sizeof(pair), &pair, sizeof(pair));
    }
    for (size_t i = 0; i < n; ++i) {
        uint32_t pair;
        memcpy(&pair, other + i * sizeof(pair), sizeof(pair));
        size_t at = second[pair >> shift]++;
        uint32_t index = pair & ((UINT32_C(1) << shift) - 1);
        memcpy(dest + at * sizeof(index), &index, sizeof(index));
    }
    return sk_ord_expand(src, dest, n, exact);
}

// Both 32-bit permutations share the space of the final Array<Int>.
static void sk_ord_positions(const unsigned char *src, unsigned char *dest, size_t n,
                             sk_ord_bits low, uint64_t mask) {
    if (sk_ord_packed(src, dest, n, low, mask)) return;
    // A gap or a very thin leading digit reduces the effective prefix.
    // Cover another byte in that case to avoid dense runs of equal prefixes.
    unsigned limit = n < 4096 ? 2 : n < 2097152 ? 3 : 4;
    unsigned bits = sk_ord_width(mask);
    if (bits > limit * 8) {
        uint64_t top = mask >> (bits - limit * 8);
        if (top & (top + 1)) ++limit;
    }
    unsigned char *other = dest + n * sizeof(uint32_t);
    sk_ord_plan plan;
    for (;;) {
        bool exact = sk_ord_plan_digits(&plan, src, n, low, mask, limit);
        unsigned active = 0;
        for (unsigned p = 0; p < plan.count; ++p) active += plan.shifts[p] < 64;
        unsigned char *read = NULL;
        for (unsigned p = plan.count; p-- > 0;) {
            unsigned shift = plan.shifts[p];
            if (shift == 64) continue;
            unsigned char *write = (--active & 1) ? other : dest;
            uint32_t *next = plan.rows[p];
            for (size_t i = 0; i < n; ++i) {
                uint32_t index = (uint32_t)i;
                if (read) memcpy(&index, read + i * sizeof(index), sizeof(index));
                unsigned digit = sk_ord_digit(sk_ord_key(src, index), low, shift, 255);
                size_t at = next[digit]++;
                memcpy(write + at * sizeof(index), &index, sizeof(index));
            }
            read = write;
        }
        if (sk_ord_expand(src, dest, n, exact)) return;
        limit = 8;
    }
}

// Finish partial ordering only while the number of moves stays linear.
// If a cluster is too dense, the array still holds a full permutation.
static bool sk_ord_repair(unsigned char *data, size_t n) {
    size_t budget = n;
    // prior is the maximum already inserted into the sorted prefix.
    sk_ord_bits prior = sk_ord_key(data, 0);
    for (size_t i = 1; i < n; ++i) {
        sk_ord_bits key = sk_ord_key(data, i);
        if (key >= prior) { prior = key; continue; }
        size_t j = i;
        do {
            sk_ord_store(data, j, sk_ord_key(data, j - 1));
            --j;
        } while (j && sk_ord_key(data, j - 1) > key);
        sk_ord_store(data, j, key);
        if (i - j > budget) return false;
        budget -= i - j;
    }
    return true;
}

static void sk_ord_local(unsigned char *data, size_t n, unsigned char *scratch,
                         sk_ord_bits low, uint64_t mask) {
    if (n <= 32) { sk_ord_small(data, data, n, false); return; }
    unsigned bits = sk_ord_width(mask);
    unsigned limit = bits > 16 && (mask >> (bits - 16)) != 65535 ? 3 : 2;
    sk_ord_plan plan;
    for (;;) {
        bool exact = sk_ord_plan_digits(&plan, data, n, low, mask, limit);
        unsigned char *read = data, *write = scratch;
        for (unsigned p = plan.count; p-- > 0;) {
            unsigned shift = plan.shifts[p];
            if (shift == 64) continue;
            uint32_t *next = plan.rows[p];
            for (size_t i = 0; i < n; ++i) {
                sk_ord_bits key = sk_ord_key(read, i);
                unsigned digit = sk_ord_digit(key, low, shift, 255);
                sk_ord_store(write, next[digit]++, key);
            }
            unsigned char *tmp = read;
            read = write;
            write = tmp;
        }
        if (read != data) memcpy(data, read, n * sizeof(sk_ord_bits));
        if (exact || sk_ord_repair(data, n)) return;
        limit = 8;
    }
}

SK_INLINE void sk_ord_cycle(unsigned char *data, size_t *next, sk_ord_bits low, unsigned shift,
                            unsigned mask, unsigned bin, size_t start, sk_ord_bits key) {
    unsigned tag = sk_ord_digit(key, low, shift, mask);
    while (tag != bin) {
        size_t to = next[tag]++;
        sk_ord_bits other = sk_ord_key(data, to);
        sk_ord_store(data, to, key);
        key = other;
        tag = sk_ord_digit(key, low, shift, mask);
    }
    sk_ord_store(data, start, key);
}

static void sk_ord_permute(unsigned char *data, size_t *next, const size_t *end,
                           sk_ord_bits low, unsigned shift, unsigned bins) {
    unsigned mask = bins - 1;
    for (unsigned k = 0; k < bins; ++k) {
        size_t stop = end[k];
        // Hold four tail entries outside the array. Each round can consume
        // at most four more entries from this bin. Other bins cannot overflow
        // because each write places one of their remaining keys permanently.
        if (stop - next[k] >= 8) {
            stop -= 4;
            sk_ord_bits lane[4];
            for (unsigned i = 0; i < 4; ++i) lane[i] = sk_ord_key(data, stop + i);
            do {
                size_t to[4];
                for (unsigned i = 0; i < 4; ++i) to[i] = next[sk_ord_digit(lane[i], low, shift, mask)]++;
                for (unsigned i = 0; i < 4; ++i) {
                    sk_ord_bits other = sk_ord_key(data, to[i]);
                    sk_ord_store(data, to[i], lane[i]);
                    lane[i] = other;
                }
            } while (stop - next[k] >= 4);
            for (unsigned i = 0; i < 4; ++i)
                sk_ord_cycle(data, next, low, shift, mask, k, stop + i, lane[i]);
        }
        while (next[k] < stop) {
            size_t at = next[k]++;
            sk_ord_cycle(data, next, low, shift, mask, k, at, sk_ord_key(data, at));
        }
    }
}

// No recursion level owns a large stack object. A level consumes at least
// four bits, so at most sixteen disjoint rows of bin boundaries are live.
enum { sk_ord_block = 8192 };
typedef struct sk_ord_workspace {
    size_t end[2 * sizeof(sk_ord_bits)][256];
    size_t next[256];
    unsigned char scratch[sk_ord_block * sizeof(sk_ord_bits)];
} sk_ord_workspace;

static void sk_ord_split(const unsigned char *src, unsigned char *data, size_t n,
                         sk_ord_workspace *w, sk_ord_bits low, uint64_t mask, unsigned depth) {
    if (n <= sk_ord_block) {
        if (src != data) memcpy(data, src, n * sizeof(sk_ord_bits));
        sk_ord_local(data, n, w->scratch, low, mask);
        return;
    }
    unsigned step = n < 65536 ? 4 : n < 262144 ? 6 : 8;
    unsigned bits = sk_ord_width(mask);
    unsigned shift = bits > step ? bits - step : 0;
    uint64_t rest = mask & ((UINT64_C(1) << shift) - 1);
    unsigned bins = 1u << step;
    size_t *next = w->next, *end = w->end[depth];
    memset(end, 0, bins * sizeof(*end));
    for (size_t i = 0; i < n; ++i) ++end[sk_ord_digit(sk_ord_key(src, i), low, shift, bins - 1)];
    size_t sum = 0;
    for (unsigned k = 0; k < bins; ++k) {
        if (end[k] == n) {
            if (rest) sk_ord_split(src, data, n, w, low, rest, depth + 1);
            else if (src != data) memcpy(data, src, n * sizeof(sk_ord_bits));
            return;
        }
        next[k] = sum;
        end[k] = sum += end[k];
    }
    if (src != data) {
        for (size_t i = 0; i < n; ++i) {
            sk_ord_bits key = sk_ord_key(src, i);
            sk_ord_store(data, next[sk_ord_digit(key, low, shift, bins - 1)]++, key);
        }
    } else {
        sk_ord_permute(data, next, end, low, shift, bins);
    }
    if (rest) {
        size_t start = 0;
        for (unsigned k = 0; k < bins; ++k) {
            size_t size = end[k] - start;
            unsigned char *p = data + start * sizeof(sk_ord_bits);
            if (size > 1) sk_ord_split(p, p, size, w, low, rest, depth + 1);
            start = end[k];
        }
    }
}

// Sorting values can finish even when a temporary allocation fails. Keep a
// max heap inside the destination. Equal integer values are interchangeable.
// Indices never use this path: their two working lists fit inside the result.
static void sk_ord_sift(unsigned char *data, size_t root, size_t n) {
    sk_ord_bits key = sk_ord_key(data, root);
    while (root < n / 2) {
        size_t child = 2 * root + 1;
        if (child + 1 < n && sk_ord_key(data, child) < sk_ord_key(data, child + 1)) ++child;
        sk_ord_bits larger = sk_ord_key(data, child);
        if (key >= larger) break;
        sk_ord_store(data, root, larger);
        root = child;
    }
    sk_ord_store(data, root, key);
}

static void sk_ord_no_scratch(const unsigned char *src, unsigned char *data, size_t n) {
    if (src != data) memcpy(data, src, n * sizeof(sk_ord_bits));
    for (size_t i = n / 2; i-- > 0;) sk_ord_sift(data, i, n);
    while (n > 1) {
        --n;
        sk_ord_bits last = sk_ord_key(data, n);
        sk_ord_store(data, n, sk_ord_key(data, 0));
        sk_ord_store(data, 0, last);
        sk_ord_sift(data, 0, n);
    }
}

static void sk_ord_values(const unsigned char *src, unsigned char *dest, size_t n,
                          sk_ord_bits low, uint64_t mask) {
    if (n <= sk_ord_block) {
        size_t bytes = n * sizeof(sk_ord_bits);
        unsigned char *scratch = (unsigned char *)malloc(bytes);
        if (!scratch) { sk_ord_no_scratch(src, dest, n); return; }
        if (src != dest) memcpy(dest, src, bytes);
        sk_ord_local(dest, n, scratch, low, mask);
        free(scratch);
    } else {
        sk_ord_workspace *w = (sk_ord_workspace *)malloc(sizeof(*w));
        if (!w) { sk_ord_no_scratch(src, dest, n); return; }
        sk_ord_split(src, dest, n, w, low, mask, 0);
        free(w);
    }
}

// Keep the long ordered subsequence. Only a bounded number of displacements
// can use this path. No input is changed until that bound has been verified.
typedef struct sk_ord_gap {
    sk_ord_bits key;
    size_t position;
} sk_ord_gap;

static int sk_ord_compare(const void *a, const void *b) {
    const sk_ord_gap *x = (const sk_ord_gap *)a;
    const sk_ord_gap *y = (const sk_ord_gap *)b;
    if (x->key != y->key) return x->key < y->key ? -1 : 1;
    return (x->position > y->position) - (x->position < y->position);
}

static bool sk_ord_sparse(const unsigned char *src, unsigned char *dest, size_t n,
                          bool positions, size_t drops) {
    size_t limit = n / 64;
    if (limit > 8192) limit = 8192;
    if (drops * 2 < limit) limit = drops * 2;
    sk_ord_gap *gaps = (sk_ord_gap *)malloc(limit * sizeof(sk_ord_gap));
    if (!gaps) return false;
    sk_ord_bits last = sk_ord_key(src, 0), previous = 0;
    size_t count = 0, tail = 0, before = 0;
    for (size_t i = 1; i < n; ++i) {
        sk_ord_bits key = sk_ord_key(src, i);
        if (key < last) {
            if (count == limit) {
                free(gaps);
                return false;
            }
            if (key < previous) {
                gaps[count].key = key;
                gaps[count++].position = i;
                continue;
            }
            // Replace the previous tail. All later skips shift at most once.
            if (count > before) memmove(gaps + before + 1, gaps + before, (count - before) * sizeof(*gaps));
            gaps[before].key = last;
            gaps[before].position = tail;
            ++count;
        } else {
            previous = last;
        }
        before = count;
        last = key;
        tail = i;
    }
    size_t begin = 0;
    for (size_t i = 0; i <= count; ++i) {
        size_t end = i < count ? gaps[i].position : n;
        if (positions) {
            for (size_t j = begin; j < end; ++j) sk_ord_place(dest, j - i, j);
        } else if (begin != end && (src != dest || i)) {
            memmove(dest + (begin - i) * sizeof(sk_ord_bits), src + begin * sizeof(sk_ord_bits),
                    (end - begin) * sizeof(sk_ord_bits));
        }
        begin = end + 1;
    }
    qsort(gaps, count, sizeof(*gaps), sk_ord_compare);
    // Merge from the back. When ordering indices, break ties by source position.
    size_t right = count, left = n - count;
    if (positions) {
        while (right) {
            sk_ord_gap gap = gaps[right - 1];
            while (left) {
                int64_t at;
                memcpy(&at, dest + (left - 1) * sizeof(at), sizeof(at));
                sk_ord_bits key = sk_ord_key(src, (size_t)at);
                if (key < gap.key || (key == gap.key && (size_t)at < gap.position)) break;
                sk_ord_place(dest, left + right - 1, (size_t)at);
                --left;
            }
            sk_ord_place(dest, left + --right, gap.position);
        }
    } else {
        while (right) {
            sk_ord_bits key = gaps[right - 1].key;
            while (left && sk_ord_key(dest, left - 1) > key) {
                sk_ord_store(dest, left + right - 1, sk_ord_key(dest, left - 1));
                --left;
            }
            sk_ord_store(dest, left + --right, key);
        }
    }
    free(gaps);
    return true;
}

// Few distinct keys can occupy the entire integer range. Limit the table,
// probe length and ordering work. A failed trial leaves both arrays intact.
SK_INLINE unsigned sk_ord_hash(sk_ord_bits key) {
    return (unsigned)(((uint64_t)key * UINT64_C(11400714819323198485)) >> 54);
}

static bool sk_ord_few(const unsigned char *src, unsigned char *dest, size_t n, bool positions) {
    sk_ord_bits keys[1024];
    size_t counts[1024] = {0};
    unsigned used[256], count = 0;
    for (size_t i = 0; i < n; ++i) {
        sk_ord_bits key = sk_ord_key(src, i);
        unsigned k = sk_ord_hash(key);
        for (unsigned step = 0; counts[k] && keys[k] != key; ++step) {
            if (step == 4) return false;
            k = (k + 1) & 1023;
        }
        if (!counts[k]) {
            if (count == 256) return false;
            used[count++] = k;
            keys[k] = key;
        }
        ++counts[k];
    }
    for (unsigned i = 1; i < count; ++i) {
        unsigned k = used[i], j = i;
        while (j && keys[used[j - 1]] > keys[k]) {
            used[j] = used[j - 1];
            --j;
        }
        used[j] = k;
    }
    size_t out = 0;
    for (unsigned i = 0; i < count; ++i) {
        unsigned k = used[i];
        size_t end = out + counts[k];
        if (positions) {
            counts[k] = out;
            out = end;
        } else {
            while (out < end) sk_ord_store(dest, out++, keys[k]);
        }
    }
    if (positions) {
        for (size_t i = 0; i < n; ++i) {
            sk_ord_bits key = sk_ord_key(src, i);
            unsigned k = sk_ord_hash(key);
            // The insertion pass found every key without crossing a hole.
            while (keys[k] != key) k = (k + 1) & 1023;
            sk_ord_place(dest, counts[k]++, i);
        }
    }
    return true;
}

// A single wrap with disjoint key ranges is a rotation. Find the split
// by binary search. Equal keys cannot straddle this strict boundary.
static void sk_ord_rotate(const unsigned char *src, unsigned char *dest, size_t n, bool positions) {
    sk_ord_bits first = sk_ord_key(src, 0);
    size_t lo = 1, hi = n - 1;
    while (lo < hi) {
        size_t mid = lo + (hi - lo) / 2;
        if (sk_ord_key(src, mid) < first) hi = mid;
        else lo = mid + 1;
    }
    size_t back = n - lo;
    if (positions) {
        for (size_t i = 0; i < back; ++i) sk_ord_place(dest, i, lo + i);
        for (size_t i = 0; i < lo; ++i) sk_ord_place(dest, back + i, i);
    } else if (src != dest) {
        memcpy(dest, src + lo * sizeof(sk_ord_bits), back * sizeof(sk_ord_bits));
        memcpy(dest + back * sizeof(sk_ord_bits), src, lo * sizeof(sk_ord_bits));
    } else {
        unsigned char *second = dest + lo * sizeof(sk_ord_bits);
        sk_ord_reverse(dest, dest, lo, false);
        sk_ord_reverse(second, second, back, false);
        sk_ord_reverse(dest, dest, n, false);
    }
}

// Pack 64-bit keys into one half of the result and sort between its halves.
// Remove at most one constant gap. Bias the high part without borrowing from
// the suffix, so that the transformation preserves the integer order.
static bool sk_ord_compact(const unsigned char *src, unsigned char *dest, size_t n,
                           uint64_t low, uint64_t high, uint64_t mask) {
    if (sizeof(sk_ord_bits) != 8 || n < sk_ord_block || n > UINT32_MAX) return false;
    // keep selects the low bits below the gap. With a small span, subtract
    // the true minimum and keep the entire difference in one 32-bit word.
    uint32_t keep = 0;
    unsigned gap = 0, bits = sk_ord_width(high - low);
    if (bits > 32) {
        unsigned start = 0, best = 0;
        for (unsigned i = 0; i < 64; ++i) {
            if ((mask >> i) & 1) {
                if (i - start > gap) { best = start; gap = i - start; }
                start = i + 1;
            }
        }
        if (!gap || best > 31) return false;
        keep = (UINT32_C(1) << best) - 1;
        low &= ~(uint64_t)keep;
        unsigned extent = sk_ord_width(high - low);
        if (extent <= gap) return false;
        bits = extent - gap;
        if (bits > 32) return false;
    }
    enum { digit = 11, bins = 1 << digit };
    unsigned a = bits > digit * 2 ? bits - digit * 2 : 0;
    unsigned b = bits > digit ? bits - digit : 0;
    uint32_t hist[3][bins];
    memset(hist[1], 0, sizeof(hist[1]));
    memset(hist[2], 0, sizeof(hist[2]));
    for (size_t i = 0; i < n; ++i) {
        uint64_t key = sk_ord_key(src, i) - low;
        uint32_t v = ((uint32_t)key & keep) | ((uint32_t)(key >> gap) & ~keep);
        ++hist[1][(v >> a) & (bins - 1)];
        ++hist[2][v >> b];
        memcpy(dest + i * sizeof(v), &v, sizeof(v));
    }
    unsigned char *read = dest, *write = dest + n * sizeof(uint32_t);
    unsigned shifts[3] = {0, a, b};
    // Sort on the two leading digits first if they separate enough keys.
    // Otherwise count the final digit and include it from the first pass.
    uint64_t f = sk_ord_ranges(hist[1], bins), s = sk_ord_ranges(hist[2], bins);
    bool partial = a && n <= (UINT32_C(1) << 21) && (f / n) * (s / n) <= n;
    if (a && !partial) {
        memset(hist[0], 0, sizeof(hist[0]));
        for (size_t i = 0; i < n; ++i) {
            uint32_t v;
            memcpy(&v, dest + i * sizeof(v), sizeof(v));
            ++hist[0][v & (bins - 1)];
        }
        sk_ord_ranges(hist[0], bins);
    }
    for (unsigned p = a && !partial ? 0 : 1; p < 3; ++p) {
        uint32_t *next = hist[p];
        unsigned shift = shifts[p];
        for (size_t i = 0; i < n; ++i) {
            uint32_t key;
            memcpy(&key, read + i * sizeof(key), sizeof(key));
            size_t at = next[(key >> shift) & (bins - 1)]++;
            memcpy(write + at * sizeof(key), &key, sizeof(key));
        }
        unsigned char *tmp = read;
        read = write;
        write = tmp;
    }
    // Expand away from unread words. Two scatters leave them in the low
    // half, three in the high half. A failed repair retains all original keys.
    for (size_t k = 0; k < n; ++k) {
        size_t i = read == dest ? n - 1 - k : k;
        uint32_t v;
        memcpy(&v, read + i * sizeof(v), sizeof(v));
        uint64_t key = low + (v & keep) + ((uint64_t)(v & ~keep) << gap);
        sk_ord_store(dest, i, (sk_ord_bits)key);
    }
    if (partial && !sk_ord_repair(dest, n)) sk_ord_values(dest, dest, n, 0, mask);
    return true;
}

static sk_array *sk_ord_run(sk_array *input, bool positions, bool copy) {
    sk_array_check_element_size(input, sizeof(sk_ord_value));
    size_t n = (size_t)sk_array_len(input);
    sk_array *result = positions ? sk_array_allocate(sizeof(int64_t), NULL, n) :
        copy ? sk_array_allocate(sizeof(sk_ord_value), NULL, n) : input;
    const unsigned char *src = input->data;
    unsigned char *dest = result->data;
    if (n <= 32) {
        sk_ord_small(src, dest, n, positions);
        return result;
    }
    // The common already-ordered case needs only adjacent comparisons.
    size_t at = 1;
    while (at < n && sk_ord_key(src, at - 1) <= sk_ord_key(src, at)) ++at;
    if (at == n) {
        if (positions) {
            for (size_t i = 0; i < n; ++i) sk_ord_place(dest, i, i);
        } else if (copy) memcpy(dest, src, n * sizeof(sk_ord_value));
        return result;
    }
    sk_ord_bits prev = sk_ord_key(src, 0), low = prev, high = prev;
    sk_ord_bits mask = 0;
    size_t drops = 0;
    bool falling = true;
    for (size_t i = 1; i < n; ++i) {
        sk_ord_bits key = sk_ord_key(src, i);
        drops += prev > key;
        mask |= prev ^ key;
        falling &= prev >= key;
        if (key < low) low = key;
        if (key > high) high = key;
        prev = key;
    }
    uint64_t span = (uint64_t)high - low;
    if (falling) {
        sk_ord_reverse(src, dest, n, positions);
    } else if (drops == 1 && prev < sk_ord_key(src, 0)) {
        sk_ord_rotate(src, dest, n, positions);
    } else if (n <= UINT32_MAX && span <= 65535 && (span < 256 || span < n / 2) &&
               sk_ord_count(src, dest, n, positions, low, (size_t)span)) {
        return result;
    } else if (n >= 256 && drops <= n / 64 && sk_ord_sparse(src, dest, n, positions, drops)) {
        return result;
    } else if (n >= 4096 && sk_ord_few(src, dest, n, positions)) {
        return result;
    } else {
        if (!positions && sk_ord_compact(src, dest, n, low, high, mask)) return result;
        unsigned bits = sk_ord_width(span);
        // Subtract only from the contiguous high run. This shortens the
        // signed prefix without borrowing across constant gaps in the key.
        unsigned top = sk_ord_width(mask);
        if (bits + 1 < top) {
            unsigned shift = top;
            while (shift && ((uint64_t)mask >> (shift - 1) & 1)) --shift;
            uint64_t suffix = (UINT64_C(1) << shift) - 1;
            low = (sk_ord_bits)(low & ~suffix);
            unsigned extent = sk_ord_width((uint64_t)high - low);
            mask = (sk_ord_bits)(mask & (extent == 64 ? UINT64_MAX : (UINT64_C(1) << extent) - 1));
        } else low = 0;
        if (positions) sk_ord_positions(src, dest, n, low, mask);
        else sk_ord_values(src, dest, n, low, mask);
    }
    return result;
}
