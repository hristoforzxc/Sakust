// The Python host signals the two gates on a different OS thread.
#if defined(_WIN32)
#include <windows.h>
static volatile LONG phase;
static int read_phase(void) { return (int)InterlockedCompareExchange(&phase, 0, 0); }
static void write_phase(int n) { InterlockedExchange(&phase, n); }
#define YIELD() Sleep(1)
#else
#include <stdatomic.h>
#include <sched.h>
static atomic_int phase;
static int read_phase(void) { return atomic_load(&phase); }
static void write_phase(int n) { atomic_store(&phase, n); }
#define YIELD() sched_yield()
#endif
int64_t sakust_ffi_gate(int64_t action) {
    if (action == 1) {
        write_phase(1);
        while (read_phase() == 1) YIELD();
    } else if (action == 2) write_phase(2);
    return read_phase();
}
