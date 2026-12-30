// Shared by parallel_serve (HTTP) and parallel_accept (TCP). A worker
// owns a client from accept through cleanup. Serialize only admission so
// a finite limit never consumes a spare connection from the OS backlog.
typedef struct {
    int64_t accepted, limit;
    sk_string error;
#ifdef _WIN32
    SRWLOCK lock;
#else
    pthread_mutex_t lock;
#endif
} sk_admission;

static void sk_admission_lock(sk_admission *gate) {
#ifdef _WIN32
    AcquireSRWLockExclusive(&gate->lock);
#else
    if (pthread_mutex_lock(&gate->lock)) sk_runtime_error("cannot lock server");
#endif
}

static void sk_admission_unlock(sk_admission *gate) {
#ifdef _WIN32
    ReleaseSRWLockExclusive(&gate->lock);
#else
    if (pthread_mutex_unlock(&gate->lock)) sk_runtime_error("cannot unlock server");
#endif
}

// True transfers the lock to the caller until the socket is admitted or
// the error recorded. Waiting workers observe the result before their I/O.
static bool sk_admission_begin(sk_admission *gate) {
    sk_admission_lock(gate);
    if (!gate->error.length && (!gate->limit || gate->accepted < gate->limit)) {
        if (gate->accepted < INT64_MAX) return true;
        gate->error = SK_LITERAL("server connection counter exhausted");
    }
    sk_admission_unlock(gate);
    return false;
}

static void sk_admission_run(sk_admission *gate, int count, sk_thread_fn run, void *base, size_t stride) {
    gate->error = SK_LITERAL("");
#ifdef _WIN32
    InitializeSRWLock(&gate->lock);
#else
    if (pthread_mutex_init(&gate->lock, NULL)) {
        gate->error = SK_LITERAL("cannot initialize server lock");
        return;
    }
#endif
    sk_thread threads[SK_WORKERS];
    // A partial startup takes no connections. Even the first worker cannot
    // enter accept until every thread has either started or reported failure.
    sk_admission_lock(gate);
    int started = 0;
    while (started < count) {
        void *slot = (unsigned char *)base + (size_t)started * stride;
        if (!(sk_thread_launch(&threads[started], run, slot))) {
            gate->error = SK_LITERAL("cannot start server worker");
            break;
        }
        ++started;
    }
    sk_admission_unlock(gate);
    for (int i = 0; i < started; ++i) {
        if (!sk_thread_join(threads[i])) {
            fputs("Sakust runtime error: cannot join server worker\n", stderr);
            fflush(stderr);
            _Exit(70);
        }
    }
#ifndef _WIN32
    if (pthread_mutex_destroy(&gate->lock)) sk_runtime_error("cannot destroy server lock");
#endif
}
