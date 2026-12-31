// Inline the small value-returning hot paths so a caller can eliminate
// temporary structs, hidden return slots and repeated slice checks.
#if defined(_MSC_VER)
#define SK_INLINE static __forceinline
#elif (defined(__GNUC__) || defined(__clang__)) && !defined(SK_DEFAULT_INLINE)
#define SK_INLINE static inline __attribute__((always_inline))
#else
#define SK_INLINE static inline
#endif

// All managed objects start with this header. Allocation never starts a
// collection: roots are exact only at the compiler's explicit safe points.
#ifndef SK_KEEP_WINDOWS
#define SK_TRIM_VIEWS 1
#endif
typedef enum { SK_TEXT, SK_ARRAY, SK_SHORT_ARRAY, SK_MAP, SK_STRING_PAGE, SK_VIEW_PAGE, SK_TEXT_RUN, SK_BYTE_STORE, SK_TCP_RUN } sk_kind;
typedef struct sk_header {
    struct sk_header *next;
    // Leaf buffers have no outgoing edges. During marking only, they may
    // use the work-list link to remember the slots holding short views.
    union {
        struct sk_header *pending;
        struct sk_string *views;
    };
    size_t bytes;
    sk_kind kind;
    bool marked;
#ifdef SK_PARALLEL
    bool worker_owned;
#endif
} sk_header;

// An immutable range with private space for additions at either end.
typedef struct { sk_header header; size_t begin, end; char data[]; } sk_text_run;

#ifdef SK_TRIM_VIEWS
SK_INLINE bool sk_can_trim(const sk_header *h) {
    // Rare retained values should not pin a whole page of packet headers
    // or formatted numbers. Regular file windows have a separate threshold.
    if (h->kind == SK_STRING_PAGE) return h->bytes >= 1024;
    // A detached take_bytes allocation has no outgoing edges and no
    // mutable alias. Its retained views can move just like file or TCP data.
    return h->bytes >= 16384 &&
           (h->kind == SK_TEXT || h->kind == SK_TEXT_RUN || h->kind == SK_BYTE_STORE || h->kind == SK_TCP_RUN);
}
#endif

// Both the record decoder and the file reader account for this allocation.
#ifdef SK_JSON_STREAM
#define SK_RECORD_PAGE_MAX ((size_t)8192)
#define SK_RECORD_STRING_MAX SK_RECORD_PAGE_MAX
#else
#define SK_RECORD_PAGE_MAX ((size_t)4096)
#define SK_RECORD_STRING_MAX ((size_t)1024)
#endif
typedef struct { sk_header header; size_t used; char data[]; } sk_record_page;

typedef void (*sk_trace)(const void *);
typedef struct sk_root {
    const struct sk_root *parent;
    const void *slot;
    sk_trace trace;
} sk_root;

#define SK_GC_MIN_BYTES ((size_t)512 * 1024)
typedef struct {
    sk_header *objects, *pending;
    size_t live, limit;
    // Pointer-free arrays, text runs and packed view pages, including allocations
    // since the last collection. Their handles still count toward traversal.
    size_t untraced;
    // Weak reference. Only this heap may append to its current string page.
    sk_header *string_page;
    // Traced bytes surviving the previous collection. A transient large
    // token may cross the stream budget without enlarging the live graph.
    size_t retained;
#ifdef SK_TCP_WINDOWS
    // Weak, heap-local write cursor. No connection owns the unused tail.
    sk_header *tcp_page;
#endif
} sk_heap;
#ifdef SK_TCP_WINDOWS
#define SK_HEAP_INIT {NULL, NULL, 0, SK_GC_MIN_BYTES, 0, NULL, 0, NULL}
#else
#define SK_HEAP_INIT {NULL, NULL, 0, SK_GC_MIN_BYTES, 0, NULL, 0}
#endif

#if (!defined(SK_PARALLEL) && !defined(SK_LIBRARY)) || defined(__wasi__)
#define SK_LOCAL
#elif defined(_MSC_VER)
#define SK_LOCAL __declspec(thread)
#else
// MinGW can silently ignore __declspec(thread) in C11 mode.
#define SK_LOCAL _Thread_local
#endif
static SK_LOCAL sk_heap sk_gc = SK_HEAP_INIT;
#ifdef SK_PARALLEL
static SK_LOCAL bool sk_in_worker;

// Called once after joining a worker. No safe point may run until the
// retained result is published in the caller. Borrowed inputs stay put.
static void sk_adopt_heap(const sk_heap *worker) {
    for (sk_header *h = worker->objects; h;) {
        sk_header *next = h->next;
        h->worker_owned = false;
        h->next = sk_gc.objects;
        sk_gc.objects = h;
        h = next;
    }
    sk_gc.live += worker->live;
    sk_gc.untraced += worker->untraced;
    sk_gc.retained += worker->retained;
}
#endif

// A large table can already be live at the very first read. Account for it
// on ownership changes so the reader can recycle the first exhausted block.
SK_INLINE void sk_leaf_resize(size_t old_size, size_t new_size) {
#if defined(SK_FS_WINDOWS) || defined(SK_STDIN_REUSE)
    sk_gc.untraced = sk_gc.untraced - old_size + new_size;
#else
    (void)old_size;
    (void)new_size;
#endif
}

static void sk_track(sk_header *h, sk_kind kind, size_t bytes) {
    h->kind = kind;
    h->bytes = bytes;
    h->marked = false;
#ifdef SK_PARALLEL
    h->worker_owned = sk_in_worker;
#endif
    h->next = sk_gc.objects;
    sk_gc.objects = h;
    sk_gc.live += bytes;
}

// Array capacity and map buckets grow independently of their stable handles.
static void sk_backing(sk_header *h, size_t old_size, size_t new_size) {
    h->bytes = h->bytes - old_size + new_size;
    sk_gc.live = sk_gc.live - old_size + new_size;
}

static void sk_mark(sk_header *h) {
    if (!h) return;
#ifdef SK_PARALLEL
    // A worker can borrow a caller's immutable String/Bytes view. Only its
    // owner may update the mark bit or the intrusive list, even for slices.
    if (h->worker_owned != sk_in_worker) return;
#endif
    if (h->marked) return;
    h->marked = true;
#ifdef SK_TRIM_VIEWS
    if (sk_can_trim(h)) {
        h->views = NULL;  // A direct root always pins its original buffer.
        return;
    }
#endif
    h->pending = sk_gc.pending;
    sk_gc.pending = h;
}
