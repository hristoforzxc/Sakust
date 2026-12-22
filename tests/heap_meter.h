// Prepend to emitted C in tests only. Measure requested live bytes, not RSS.
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#ifndef HEAP_LIMIT
#define HEAP_LIMIT (2 * 1024 * 1024)
#endif
typedef union { size_t bytes; long double align; void *pointer; } meter_block;
static size_t meter_live, meter_peak;

static void meter_report(void) {
    fprintf(stderr, "heap peak=%llu live=%llu\n", (unsigned long long)meter_peak,
            (unsigned long long)meter_live);
}

static void *meter_resize(void *p, size_t n) {
    meter_block *block = p ? (meter_block *)p - 1 : NULL;
    size_t rest = meter_live - (block ? block->bytes : 0);
    if (n > HEAP_LIMIT - rest) return NULL;
    block = realloc(block, sizeof(*block) + n);
    if (!block) return NULL;
    if (!meter_peak) atexit(meter_report);
    block->bytes = n;
    meter_live = rest + n;
    if (meter_peak < meter_live) meter_peak = meter_live;
    return block + 1;
}

static void *meter_zero(size_t count, size_t size) {
    if (size && count > SIZE_MAX / size) return NULL;
    void *p = meter_resize(NULL, count * size);
    return p ? memset(p, 0, count * size) : NULL;
}

static void meter_free(void *p) {
    if (p) {
        meter_block *block = (meter_block *)p - 1;
        meter_live -= block->bytes;
        memset(p, 0xa5, block->bytes);
        free(block);
    }
}

#define malloc(n) meter_resize(NULL, n)
#define realloc meter_resize
#define calloc meter_zero
#define free meter_free
