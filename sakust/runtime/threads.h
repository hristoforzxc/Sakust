// Workers with file support trace the unread windows of their own readers.
#ifdef SK_WORKER_FS
#define SK_WORKER_ROOTS (&sk_fs_roots)
#else
#define SK_WORKER_ROOTS NULL
#endif

// Native workers need enough stack for nested parsers even on musl. Use the
// CRT thread entry point on Windows so thread-local C state is released.
enum { SK_WORKERS = 64, SK_WORKER_STACK = 4 * 1024 * 1024 };

#ifdef _WIN32
#include <process.h>
typedef HANDLE sk_thread;
#define SK_THREAD_ENTRY unsigned __stdcall
typedef unsigned (__stdcall *sk_thread_fn)(void *);

static bool sk_thread_launch(sk_thread *thread, sk_thread_fn fn, void *arg) {
    *thread = (HANDLE)_beginthreadex(NULL, SK_WORKER_STACK, fn, arg,
                                     STACK_SIZE_PARAM_IS_A_RESERVATION, NULL);
    return *thread != NULL;
}

static bool sk_thread_join(sk_thread thread) {
    return WaitForSingleObject(thread, INFINITE) == WAIT_OBJECT_0 && CloseHandle(thread);
}
#elif !defined(__wasi__)
#include <pthread.h>
typedef pthread_t sk_thread;
#define SK_THREAD_ENTRY void *
typedef void *(*sk_thread_fn)(void *);

static bool sk_thread_launch(sk_thread *thread, sk_thread_fn fn, void *arg) {
    pthread_attr_t attr;
    if (pthread_attr_init(&attr)) return false;
    bool ok = !pthread_attr_setstacksize(&attr, SK_WORKER_STACK) && !pthread_create(thread, &attr, fn, arg);
    pthread_attr_destroy(&attr);
    return ok;
}

static bool sk_thread_join(sk_thread thread) { return !pthread_join(thread, NULL); }
#endif
