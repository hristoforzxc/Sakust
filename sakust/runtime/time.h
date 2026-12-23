// No global state: clocks and pauses are also available in worker threads.
static int64_t sk_time_millis(int64_t seconds, int64_t fraction) {
    if (seconds < INT64_MIN / 1000 || seconds > (INT64_MAX - fraction) / 1000)
        sk_runtime_error("clock outside millisecond range");
    return seconds * 1000 + fraction;
}

#ifdef _WIN32
static int64_t sk_time_unix_ms(void) {
    FILETIME file;
    GetSystemTimePreciseAsFileTime(&file);
    uint64_t ticks = ((uint64_t)file.dwHighDateTime << 32) | file.dwLowDateTime;
    // FILETIME is unsigned 100 ns since 1601. Convert before subtraction.
    return (int64_t)(ticks / 10000) - INT64_C(11644473600000);
}

static int64_t sk_time_monotonic_ms(void) {
    LARGE_INTEGER count, frequency;
    if (!QueryPerformanceFrequency(&frequency) || !QueryPerformanceCounter(&count) ||
        frequency.QuadPart <= 0 || frequency.QuadPart > INT64_MAX / 1000 || count.QuadPart < 0)
        sk_runtime_error("monotonic clock unavailable");
    int64_t hz = frequency.QuadPart;
    return sk_time_millis(count.QuadPart / hz, (count.QuadPart % hz) * 1000 / hz);
}
#else
#include <errno.h>
#include <time.h>

static int64_t sk_time_read(clockid_t clock_id) {
    struct timespec t;
    if (clock_gettime(clock_id, &t)) sk_runtime_error("clock unavailable");
    return sk_time_millis(t.tv_sec, t.tv_nsec / 1000000);
}

static int64_t sk_time_unix_ms(void) { return sk_time_read(CLOCK_REALTIME); }
static int64_t sk_time_monotonic_ms(void) { return sk_time_read(CLOCK_MONOTONIC); }
#endif

static void sk_time_pause(int64_t ms) {
    // A Windows timer can wake early. On POSIX an interrupt must not reset
    // the full delay. Recompute the remainder from the original start.
    int64_t start = sk_time_monotonic_ms();
    int64_t left = ms;
    while (left > 0) {
#ifdef _WIN32
        Sleep((DWORD)left);
#else
        struct timespec request = {left / 1000, (long)(left % 1000) * 1000000L};
        if (nanosleep(&request, NULL) && errno != EINTR) sk_runtime_error("sleep failed");
#endif
        left = ms - (sk_time_monotonic_ms() - start);
    }
}
