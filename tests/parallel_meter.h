// Include this after the serial heap meter for worker tests. Objects may be
// allocated in a worker and later freed by the caller, so counters are shared.
#undef malloc
#undef calloc
#undef realloc
#undef free
#ifdef _WIN32
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
static SRWLOCK meter_lock = SRWLOCK_INIT;
#define METER_ENTER() AcquireSRWLockExclusive(&meter_lock)
#define METER_LEAVE() ReleaseSRWLockExclusive(&meter_lock)
#else
#include <pthread.h>
static pthread_mutex_t meter_lock = PTHREAD_MUTEX_INITIALIZER;
#define METER_ENTER() pthread_mutex_lock(&meter_lock)
#define METER_LEAVE() pthread_mutex_unlock(&meter_lock)
#endif

static void *locked_resize(void *p, size_t n) {
    METER_ENTER();
    void *value = meter_resize(p, n);
    METER_LEAVE();
    return value;
}

static void *locked_zero(size_t count, size_t n) {
    METER_ENTER();
    void *value = meter_zero(count, n);
    METER_LEAVE();
    return value;
}

static void locked_free(void *p) {
    METER_ENTER();
    meter_free(p);
    METER_LEAVE();
}

#define malloc(n) locked_resize(NULL, n)
#define realloc locked_resize
#define calloc locked_zero
#define free locked_free
