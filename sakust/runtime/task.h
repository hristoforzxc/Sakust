// The caller owns the registry. Only the two signal flags are accessed by
// both threads before join; inputs are immutable for the whole interval.
#ifdef _WIN32
typedef volatile LONG sk_task_flag;
static bool sk_task_read(sk_task_flag *flag) { return InterlockedCompareExchange(flag, 0, 0) != 0; }
static void sk_task_set(sk_task_flag *flag) { InterlockedExchange(flag, 1); }
#else
#include <stdatomic.h>
typedef atomic_bool sk_task_flag;
static bool sk_task_read(sk_task_flag *flag) { return atomic_load(flag); }
static void sk_task_set(sk_task_flag *flag) { atomic_store(flag, true); }
#endif

typedef struct {
    int64_t id;
    sk_thread thread;
    sk_task_flag cancel, done;
    void (*apply)(const sk_root *, const void *, void *);
    void *input, *output;
    sk_trace trace_input, trace_output;
    size_t size;
    sk_heap retained;
} sk_job;

static sk_job sk_jobs[SK_WORKERS];
static int64_t sk_task_serial;
static SK_LOCAL sk_job *sk_current_task;

// This root is installed at the bottom of the caller's GC chain. The worker
// can return a slice of an input, even after the submitting frame has gone.
static void sk_task_trace_inputs(const void *unused) {
    (void)unused;
    if (!sk_task_count) return;
    for (int i = 0; i < SK_WORKERS; ++i) {
        sk_job *job = &sk_jobs[i];
        if (job->id && job->trace_input) job->trace_input(job->input);
    }
}
#ifdef SK_TASK_FS
#define SK_TASK_PARENT (&sk_fs_roots)
#else
#define SK_TASK_PARENT NULL
#endif
static const sk_root sk_task_roots = {SK_TASK_PARENT, NULL, sk_task_trace_inputs};

static SK_THREAD_ENTRY sk_task_main(void *arg) {
    sk_job *job = arg;
    sk_in_worker = true;
    sk_current_task = job;
    job->apply(SK_TASK_PARENT, job->input, job->output);
#ifdef SK_TASK_FS
    sk_fs_shutdown();
#endif
    const sk_root result = {NULL, job->output, job->trace_output};
    sk_collect_heap(job->trace_output ? &result : NULL);
    job->retained = sk_gc;
    sk_task_set(&job->done);
    return 0;
}

static void sk_task_release(sk_job *job) {
    free(job->input);
    free(job->output);
    job->id = 0;
    --sk_task_count;
}

static sk_string sk_task_start(const void *input, size_t bytes, sk_trace trace_input,
                               void (*apply)(const sk_root *, const void *, void *),
                               size_t size, sk_trace trace_output, int64_t *id) {
    if (sk_task_count == SK_WORKERS) return SK_LITERAL("task limit exceeded (64)");
    if (sk_task_serial == INT64_MAX) return SK_LITERAL("task id exhausted");
    sk_job *job = sk_jobs;
    while (job->id) ++job;
    ++sk_task_count;
    job->id = ++sk_task_serial;
    job->input = malloc(bytes);
    job->output = malloc(size);
    if (!job->input || !job->output) {
        sk_task_release(job);
        return SK_LITERAL("cannot allocate task storage");
    }
    memcpy(job->input, input, bytes);
    job->trace_input = trace_input;
    job->trace_output = trace_output;
    job->size = size;
    job->apply = apply;
    job->cancel = false;
    job->done = false;
    if (!sk_thread_launch(&job->thread, sk_task_main, job)) {
        sk_task_release(job);
        return SK_LITERAL("cannot start task thread");
    }
    *id = job->id;
    return SK_LITERAL("");
}

static sk_job *sk_task_find(int64_t id) {
    if (id > 0) {
        for (int i = 0; i < SK_WORKERS; ++i) if (sk_jobs[i].id == id) return &sk_jobs[i];
    }
    return NULL;
}

static bool sk_task_cancelled(void) {
    return sk_current_task && sk_task_read(&sk_current_task->cancel);
}

static bool sk_task_ready(int64_t id) {
    sk_job *job = sk_task_find(id);
    return job && sk_task_read(&job->done);
}

static bool sk_task_cancel(int64_t id) {
    sk_job *job = sk_task_find(id);
    if (!job) return false;
    sk_task_set(&job->cancel);
    return true;
}

static void sk_task_finish(sk_job *job, void *output) {
    if (!sk_thread_join(job->thread)) sk_runtime_error("cannot join task thread");
    if (output) {
        // No safe point between removing the input root and publishing the
        // caller's typed result. Re-home the entire retained graph exactly once.
        memcpy(output, job->output, job->size);
        for (sk_header *h = job->retained.objects; h;) {
            sk_header *next = h->next;
            h->worker_owned = false;
            h->next = sk_gc.objects;
            sk_gc.objects = h;
            h = next;
        }
        sk_gc.live += job->retained.live;
    } else {
        sk_heap saved = sk_gc;
        sk_gc = job->retained;
        sk_collect_heap(NULL);
        sk_gc = saved;
    }
    sk_task_release(job);
}

static sk_string sk_task_join(int64_t id, void *output, size_t size) {
    sk_job *job = sk_task_find(id);
    if (!job) return SK_LITERAL("closed task");
    if (size != job->size) sk_runtime_error("task result size mismatch");
    sk_task_finish(job, output);
    return SK_LITERAL("");
}

static bool sk_task_discard(int64_t id) {
    sk_job *job = sk_task_find(id);
    if (!job) return false;
    sk_task_set(&job->cancel);
    sk_task_finish(job, NULL);
    return true;
}

static void sk_task_shutdown(void) {
    for (int i = 0; i < SK_WORKERS; ++i) if (sk_jobs[i].id) sk_task_set(&sk_jobs[i].cancel);
    for (int i = 0; i < SK_WORKERS; ++i) if (sk_jobs[i].id) sk_task_finish(&sk_jobs[i], NULL);
}
