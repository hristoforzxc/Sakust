// Append after tests/heap_meter.h. Include the whole requested block on
// each resize. Counting allocator traffic separately keeps timing unmodified.
#undef malloc
#undef realloc
#undef calloc
static uint64_t requests, requested;

static void report_totals(void) {
    fprintf(stderr, "calls=%llu requested=%llu ", (unsigned long long)requests,
            (unsigned long long)requested);
}

static void *count_request(void *p, size_t bytes) {
    if (p) {
        // Registered after the meter, so totals appear before its report.
        if (!requests) atexit(report_totals);
        ++requests;
        requested += bytes;
    }
    return p;
}
static void *count_resize(void *p, size_t bytes) {
    return count_request(meter_resize(p, bytes), bytes);
}
static void *count_zero(size_t count, size_t size) {
    return count_request(meter_zero(count, size), count * size);
}
#define malloc(n) count_resize(NULL, n)
#define realloc count_resize
#define calloc count_zero
