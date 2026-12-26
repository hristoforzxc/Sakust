// One private heap per exported state. The table owns idle states. An active
// call borrows one exclusively and installs its heap in the calling thread.
// No lock is held while running user code, tracing, allocating or freeing.
#if defined(__wasm__)
#define SK_HANDLE_LOCK() ((void)0)
#define SK_HANDLE_UNLOCK() ((void)0)
typedef bool sk_handle_flag;
#define SK_HANDLE_BUSY(h) ((h)->busy)
#define SK_HANDLE_RESERVE(h) ((h)->busy = true)
#define SK_HANDLE_PUBLISH(h) ((h)->busy = false)
#elif defined(_WIN32) && defined(_MSC_VER)
static SRWLOCK sk_handle_lock = SRWLOCK_INIT;
#define SK_HANDLE_LOCK() AcquireSRWLockExclusive(&sk_handle_lock)
#define SK_HANDLE_UNLOCK() ReleaseSRWLockExclusive(&sk_handle_lock)
typedef volatile LONG sk_handle_flag;
#define SK_HANDLE_BUSY(h) ReadAcquire(&(h)->busy)
#define SK_HANDLE_RESERVE(h) ((h)->busy = 1)
#define SK_HANDLE_PUBLISH(h) WriteRelease(&(h)->busy, 0)
#else
#include <stdatomic.h>
static atomic_flag sk_handle_lock = ATOMIC_FLAG_INIT;
#define SK_HANDLE_LOCK() while (atomic_flag_test_and_set_explicit(&sk_handle_lock, memory_order_acquire)) {}
#define SK_HANDLE_UNLOCK() atomic_flag_clear_explicit(&sk_handle_lock, memory_order_release)
typedef atomic_bool sk_handle_flag;
#define SK_HANDLE_BUSY(h) atomic_load_explicit(&(h)->busy, memory_order_acquire)
#define SK_HANDLE_RESERVE(h) atomic_store_explicit(&(h)->busy, true, memory_order_relaxed)
#define SK_HANDLE_PUBLISH(h) atomic_store_explicit(&(h)->busy, false, memory_order_release)
#endif

typedef struct sk_handle {
    struct sk_handle *next;
    uint64_t id;
    sk_handle_flag busy;
    sk_heap heap;
    sk_handle_value value;
} sk_handle;

enum { SK_HANDLE_SLOTS = 64, SK_HANDLE_MIN_BYTES = 8192 };
static sk_handle *sk_handle_small[SK_HANDLE_SLOTS];
static sk_handle **sk_handles = sk_handle_small;
static size_t sk_handle_slots = SK_HANDLE_SLOTS, sk_handle_count;
static bool sk_handle_growing;
static uint64_t sk_handle_serial;
static SK_LOCAL sk_handle *sk_borrowed;
static const sk_heap sk_empty_heap = {NULL, NULL, 0, SK_GC_MIN_BYTES, 0};

// Ids are never pointers and are never reused in a loaded library. The
// caller holds the lock when traversing or changing a bucket.
static sk_handle **sk_handle_link(uint64_t id) {
    sk_handle **link = &sk_handles[id & (sk_handle_slots - 1)];
    while (*link && (*link)->id != id) link = &(*link)->next;
    return link;
}

// All table access is under the lock. Borrowers retain only a stable handle
// pointer, so a rehash may relink busy entries without moving their heaps.
static sk_handle **sk_handle_rehash(sk_handle **table, size_t slots) {
    sk_handle **old = sk_handles;
    for (size_t i = 0; i < sk_handle_slots; ++i) {
        sk_handle *entry = old[i];
        old[i] = NULL;
        while (entry) {
            sk_handle *next = entry->next;
            size_t slot = entry->id & (slots - 1);
            entry->next = table[slot];
            table[slot] = entry;
            entry = next;
        }
    }
    sk_handles = table;
    sk_handle_slots = slots;
    return old == sk_handle_small ? NULL : old;
}

// The table lock serializes lookup, reservation and deletion. Publishing an
// idle heap needs only a release store. The next borrower acquires that store
// under the lock and no thread can remove a busy entry.
SK_INLINE int32_t sk_handle_enter(uint64_t id) {
    SK_HANDLE_LOCK();
    sk_handle *h = *sk_handle_link(id);
    int32_t status = !h ? SAKUST_BAD_ARGUMENT : SK_HANDLE_BUSY(h) ? SAKUST_BUSY : SAKUST_OK;
    if (!status) SK_HANDLE_RESERVE(h);
    SK_HANDLE_UNLOCK();
    if (status == SAKUST_BAD_ARGUMENT) {
        const char *msg = "invalid or closed Sakust handle";
        sk_lib_message(0, msg, strlen(msg));
    } else if (!status) {
        sk_borrowed = h;
        if (!h->heap.objects) return status;
        sk_gc = h->heap;
        // Inside a call retain the normal allocation budget for long loops.
        if (sk_gc.limit < SK_GC_MIN_BYTES) sk_gc.limit = SK_GC_MIN_BYTES;
    }
    return status;
}

static uint64_t sk_handle_create(sk_handle_value value) {
    sk_handle *h = malloc(sizeof(*h));
    if (!h) sk_runtime_error("out of memory");
    h->value = value;
    h->heap.limit = SK_HANDLE_MIN_BYTES;
#if defined(__wasm__) || (defined(_WIN32) && defined(_MSC_VER))
    SK_HANDLE_RESERVE(h);
#else
    atomic_init(&h->busy, true);
#endif
    SK_HANDLE_LOCK();
    if (sk_handle_serial == INT64_MAX) {
        SK_HANDLE_UNLOCK();
        free(h);
        sk_runtime_error("Sakust handle ids exhausted");
    }
    h->id = ++sk_handle_serial;
    sk_handle **bucket = &sk_handles[h->id & (sk_handle_slots - 1)];
    h->next = *bucket;
    *bucket = h;
    ++sk_handle_count;
    size_t grow = 0;
    if (sk_handle_count > sk_handle_slots && !sk_handle_growing &&
            sk_handle_slots <= SIZE_MAX / sizeof(*sk_handles) / 2) {
        sk_handle_growing = true;
        grow = 2 * sk_handle_slots;
    }
    SK_HANDLE_UNLOCK();
    if (grow) {
        // A failed allocation only postpones rehashing. Another thread may
        // also have drained most of the table while this one was allocating.
        sk_handle **table = calloc(grow, sizeof(*table));
        SK_HANDLE_LOCK();
        if (table && sk_handle_count > sk_handle_slots && grow == 2 * sk_handle_slots)
            table = sk_handle_rehash(table, grow);
        sk_handle_growing = false;
        SK_HANDLE_UNLOCK();
        free(table);
    }
    sk_borrowed = h;
    return h->id;
}

static void sk_handle_save(sk_handle *h) {
    if (!sk_gc.objects) {
        h->heap = sk_empty_heap;
        h->heap.limit = SK_HANDLE_MIN_BYTES;
        return;
    }
    const sk_root root = {NULL, &h->value, sk_handle_trace};
    // A dormant state should not retain a full loop budget of temporary
    // allocations. Grow the boundary budget with actual retained data.
#ifndef SK_GC_STRESS
    if (sk_gc.limit > h->heap.limit) sk_gc.limit = h->heap.limit;
    if (sk_gc.live >= sk_gc.limit)
#endif
    {
        sk_collect_heap(&root);
        if (sk_gc.live < SK_GC_MIN_BYTES / 2) {
            sk_gc.limit = 2 * sk_gc.live;
            if (sk_gc.limit < SK_HANDLE_MIN_BYTES) sk_gc.limit = SK_HANDLE_MIN_BYTES;
        }
    }
    h->heap = sk_gc;
}

static void sk_handle_leave(bool discard) {
    sk_handle *h = sk_borrowed;
    if (!h) {
        sk_collect_heap(NULL);
        return;
    }
    if (discard) {
        // A runtime trap may have interrupted an update. Never expose a
        // half-mutated state to a later caller. A normal Result::Err keeps it.
        SK_HANDLE_LOCK();
        *sk_handle_link(h->id) = h->next;
        sk_handle **old = NULL;
        if (--sk_handle_count <= SK_HANDLE_SLOTS / 2 && sk_handles != sk_handle_small)
            old = sk_handle_rehash(sk_handle_small, SK_HANDLE_SLOTS);
        SK_HANDLE_UNLOCK();
        free(old);
        sk_collect_heap(NULL);
        free(h);
    } else {
        sk_handle_save(h);
        SK_HANDLE_PUBLISH(h); // Another thread can free h immediately.
    }
    sk_borrowed = NULL;
    sk_gc = sk_empty_heap;
}

#ifdef __wasm__
__attribute__((export_name("handle_free")))
#endif
SK_EXPORT int32_t SK_HANDLE_FREE(uint64_t id) {
    if (sk_lib_active || sk_borrowed) return SAKUST_BUSY;
    sk_lib_active = true;
    sk_lib_error[0] = 0;
    int32_t status = sk_handle_enter(id);
    if (!status) sk_handle_leave(true);
    sk_lib_active = false;
    return status;
}
