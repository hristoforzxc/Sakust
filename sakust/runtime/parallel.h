// A blocking fork/join. The caller's heap is frozen until every range has
// finished. Ranges only share immutable input and disjoint output storage.
#ifdef _WIN32
#include <process.h>
#elif !defined(__wasi__)
#include <pthread.h>
#endif

enum { SK_WORKERS = 64, SK_WORKER_STACK = 4 * 1024 * 1024 };
typedef void (*sk_transform)(const sk_root *, const void *, void *);
typedef struct {
    sk_transform apply;
    const sk_array *input;
    sk_array *output;
    size_t start, next, stop;
    sk_heap retained;
#ifdef _WIN32
    HANDLE thread;
#elif !defined(__wasi__)
    pthread_t thread;
#endif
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
    sk_heap empty = {NULL, NULL, 0, SK_GC_MIN_BYTES};
    sk_gc = empty;
    sk_in_worker = true;
    const sk_root results = {NULL, range, sk_trace_range};
    const sk_array *in = range->input;
    sk_array *out = range->output;
    for (; range->next < range->stop; ++range->next) {
        size_t i = range->next;
        range->apply(&results, in->data + i * in->element_size, out->data + i * out->element_size);
    }
    if (sk_gc.objects) sk_collect_heap(&results);
    range->retained = sk_gc;
    sk_gc = saved;
    sk_in_worker = false;
}

#ifdef _WIN32
static unsigned __stdcall sk_worker_main(void *arg) {
    sk_run_range(arg);
    return 0;
}

static bool sk_launch(sk_range *part) {
    part->thread = (HANDLE)_beginthreadex(NULL, SK_WORKER_STACK, sk_worker_main, part,
                                          STACK_SIZE_PARAM_IS_A_RESERVATION, NULL);
    return part->thread != NULL;
}

static bool sk_join_range(sk_range *part) {
    return WaitForSingleObject(part->thread, INFINITE) == WAIT_OBJECT_0 && CloseHandle(part->thread);
}
#elif !defined(__wasi__)
static void *sk_worker_main(void *arg) {
    sk_run_range(arg);
    return NULL;
}

static bool sk_launch(sk_range *part) {
    pthread_attr_t attr;
    if (pthread_attr_init(&attr)) return false;
    // musl's default thread stack can be too small for nested JSON parsers.
    bool ok = !pthread_attr_setstacksize(&attr, SK_WORKER_STACK) &&
              !pthread_create(&part->thread, &attr, sk_worker_main, part);
    pthread_attr_destroy(&attr);
    return ok;
}

static bool sk_join_range(sk_range *part) { return !pthread_join(part->thread, NULL); }
#endif

static sk_array *sk_parallel_map(const sk_array *input, int64_t workers, sk_transform apply,
                                 size_t size, sk_trace trace) {
    if (workers < 1 || workers > SK_WORKERS) sk_runtime_error("parallel_map workers must be in 1..64");
    sk_array *out = sk_array_make(size, trace, 0);
    if (!input->length) return out;
    sk_array_reserve(out, sk_array_len(input));
#ifdef __wasi__
    size_t count = 1;
#else
    size_t count = input->length < (size_t)workers ? input->length : (size_t)workers;
#endif
    sk_range parts[SK_WORKERS] = {0};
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
    while (started + 1 < count && sk_launch(&parts[started])) ++started;
    for (size_t i = started; i < count; ++i) sk_run_range(&parts[i]);
    for (size_t i = 0; i < started; ++i) {
        if (!sk_join_range(&parts[i])) {
            fputs("Sakust runtime error: cannot join parallel_map worker\n", stderr);
            fflush(stderr);
            _Exit(70);
        }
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
