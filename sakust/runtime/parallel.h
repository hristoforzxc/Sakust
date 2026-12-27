// A blocking fork/join. The caller's heap is frozen until every range has
// finished. Ranges only share immutable input and disjoint output storage.
typedef void (*sk_transform)(const sk_root *, const void *, void *);
typedef struct {
    sk_transform apply;
    const sk_array *input;
    sk_array *output;
    size_t start, next, stop;
    sk_heap retained;
} sk_range;

// Output length stays zero until join. During a collection, trace only the
// initialized prefix of this worker's range, never another worker's slots.
static void sk_trace_range(const void *slot) {
    const sk_range *range = slot;
    const sk_array *out = range->output;
    if (out->trace) {
        for (size_t i = range->start; i < range->next; ++i)
            out->trace(out->data + i * out->element_size);
    }
}

static void sk_run_range(sk_range *range) {
    sk_heap saved = sk_gc;
    sk_heap empty = {NULL, NULL, 0, SK_GC_MIN_BYTES, 0};
    sk_gc = empty;
    sk_in_worker = true;
#ifdef SK_WORKER_FS
    // The caller also executes a range, including every range on WASI. Keep
    // its open readers and staged writes in the frozen caller heap only.
    sk_fs_entry *saved_files = sk_fs_all;
    int64_t saved_serial = sk_fs_serial;
    sk_fs_all = NULL;
    sk_fs_serial = 0;
#endif
    const sk_root results = {SK_WORKER_ROOTS, range, sk_trace_range};
    const sk_array *in = range->input;
    sk_array *out = range->output;
    for (; range->next < range->stop; ++range->next) {
        size_t i = range->next;
        range->apply(&results, in->data + i * in->element_size, out->data + i * out->element_size);
#ifdef SK_WORKER_FS
        // No handle can escape the callback, including via a nested result.
        sk_fs_shutdown();
#endif
    }
    if (sk_gc.objects) sk_collect_heap(&results);
    range->retained = sk_gc;
#ifdef SK_WORKER_FS
    sk_fs_all = saved_files;
    sk_fs_serial = saved_serial;
#endif
    sk_gc = saved;
    sk_in_worker = false;
}

#ifndef __wasi__
// Only the main Sakust thread can submit a transform. The checker forbids
// nested submissions from parallel_map, task_start and parallel_serve.
// Slots persist between batches, but the range, its heap and all file handles
// belong to a single invocation. Sleep until a new range is assigned.
#ifdef _WIN32
typedef CONDITION_VARIABLE sk_map_condition;
static SRWLOCK sk_pool_mutex = SRWLOCK_INIT;
static sk_map_condition sk_pool_idle = CONDITION_VARIABLE_INIT;
static void sk_pool_lock(void) { AcquireSRWLockExclusive(&sk_pool_mutex); }
static void sk_pool_unlock(void) { ReleaseSRWLockExclusive(&sk_pool_mutex); }
static void sk_pool_signal(sk_map_condition *c) { WakeConditionVariable(c); }
static void sk_pool_wait(sk_map_condition *c) {
    if (!SleepConditionVariableSRW(c, &sk_pool_mutex, INFINITE, 0))
        sk_runtime_error("cannot wait for parallel_map");
}
#else
typedef pthread_cond_t sk_map_condition;
static pthread_mutex_t sk_pool_mutex = PTHREAD_MUTEX_INITIALIZER;
static sk_map_condition sk_pool_idle = PTHREAD_COND_INITIALIZER;
static void sk_pool_lock(void) {
    if (pthread_mutex_lock(&sk_pool_mutex)) sk_runtime_error("cannot lock parallel_map");
}
static void sk_pool_unlock(void) {
    if (pthread_mutex_unlock(&sk_pool_mutex)) sk_runtime_error("cannot unlock parallel_map");
}
static void sk_pool_signal(sk_map_condition *c) {
    if (pthread_cond_signal(c)) sk_runtime_error("cannot signal parallel_map");
}
static void sk_pool_wait(sk_map_condition *c) {
    if (pthread_cond_wait(c, &sk_pool_mutex)) sk_runtime_error("cannot wait for parallel_map");
}
#endif

typedef struct {
    sk_thread thread;
    sk_map_condition ready;
    sk_range *range;
} sk_pool_worker;
static sk_pool_worker sk_pool_slots[SK_WORKERS - 1];
static size_t sk_pool_size, sk_pool_pending;
static bool sk_pool_stopping;

static SK_THREAD_ENTRY sk_worker_main(void *arg) {
    sk_pool_worker *slot = arg;
    sk_pool_lock();
    for (;;) {
        while (!slot->range && !sk_pool_stopping) sk_pool_wait(&slot->ready);
        if (sk_pool_stopping) break;
        sk_range *range = slot->range;
        sk_pool_unlock();
        sk_run_range(range);
        sk_pool_lock();
        slot->range = NULL;
        if (!--sk_pool_pending) sk_pool_signal(&sk_pool_idle);
    }
    sk_pool_unlock();
    return 0;
}

// The caller holds the lock throughout dispatch. No worker can finish and
// decrement pending until its slot and the remaining ranges are published.
static bool sk_launch(sk_range *part) {
    sk_pool_worker *slot = &sk_pool_slots[sk_pool_pending];
    if (sk_pool_pending == sk_pool_size) {
#ifdef _WIN32
        InitializeConditionVariable(&slot->ready);
#else
        if (pthread_cond_init(&slot->ready, NULL)) return false;
#endif
        if (!sk_thread_launch(&slot->thread, sk_worker_main, slot)) {
#ifndef _WIN32
            pthread_cond_destroy(&slot->ready);
#endif
            return false;
        }
        ++sk_pool_size;
    }
    slot->range = part;
    ++sk_pool_pending;
    sk_pool_signal(&slot->ready);
    return true;
}

// Called on normal return from main, including the test harness. Never join
// from a worker error path or an exit hook running on an arbitrary thread.
static void sk_parallel_shutdown(void) {
    if (!sk_pool_size) return;
    sk_pool_lock();
    sk_pool_stopping = true;
    for (size_t i = 0; i < sk_pool_size; ++i) sk_pool_signal(&sk_pool_slots[i].ready);
    sk_pool_unlock();
    for (size_t i = 0; i < sk_pool_size; ++i) {
        if (!sk_thread_join(sk_pool_slots[i].thread)) {
            fputs("Sakust runtime error: cannot join parallel_map worker\n", stderr);
            fflush(stderr);
            _Exit(70);
        }
#ifndef _WIN32
        pthread_cond_destroy(&sk_pool_slots[i].ready);
#endif
    }
}
#endif

static sk_array *sk_parallel_map(const sk_array *input, int64_t workers, sk_transform apply,
                                 size_t size, sk_trace trace) {
    if (workers < 1 || workers > SK_WORKERS) sk_runtime_error("parallel_map workers must be in 1..64");
#ifdef SK_FILE_OUTPUT
    // A failed worker uses _Exit without running the caller's exit handlers.
    if (sk_output_used && !sk_sync_output()) sk_runtime_error("could not flush standard output");
#endif
    sk_array *out = sk_array_make(size, trace, 0);
    if (!input->length) return out;
    sk_array_reserve(out, sk_array_len(input));
#ifdef __wasi__
    size_t count = 1;
#else
    size_t count = input->length < (size_t)workers ? input->length : (size_t)workers;
#endif
    sk_range parts[SK_WORKERS];
    size_t start = 0;
    for (size_t i = 0; i < count; ++i) {
        sk_range *part = &parts[i];
        part->apply = apply;
        part->input = input;
        part->output = out;
        part->start = part->next = start;
        start += input->length / count + (i < input->length % count);
        part->stop = start;
    }
#ifndef __wasi__
    // The caller computes the last range. If a thread cannot be started,
    // finish the unlaunched ranges here without replaying earlier requests.
    size_t started = 0;
    if (count > 1) {
        sk_pool_lock();
        while (started + 1 < count && sk_launch(&parts[started])) ++started;
        sk_pool_unlock();
    }
    for (size_t i = started; i < count; ++i) sk_run_range(&parts[i]);
    if (started) {
        sk_pool_lock();
        while (sk_pool_pending) sk_pool_wait(&sk_pool_idle);
        sk_pool_unlock();
    }
#else
    sk_run_range(&parts[0]);
#endif
    // Re-home the complete traced graphs, including cycles and interior
    // views. No safe points until the array has been published to the caller.
    for (size_t i = 0; i < count; ++i) {
        sk_header *h = parts[i].retained.objects;
        while (h) {
            sk_header *next = h->next;
            h->worker_owned = false;
            h->next = sk_gc.objects;
            sk_gc.objects = h;
            h = next;
        }
        sk_gc.live += parts[i].retained.live;
    }
    out->length = input->length;
    return out;
}
