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
typedef enum { SK_TEXT, SK_ARRAY, SK_MAP, SK_STRING_PAGE } sk_kind;
typedef struct sk_header {
    struct sk_header *next;
    struct sk_header *pending;
    size_t bytes;
    sk_kind kind;
    bool marked;
#ifdef SK_PARALLEL
    bool worker_owned;
#endif
} sk_header;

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
    // Backing stores of pointer-free arrays seen at the last collection.
    // They count toward live memory but require no traversal on a file refill.
    size_t untraced;
} sk_heap;

#if (!defined(SK_PARALLEL) && !defined(SK_LIBRARY)) || defined(__wasi__)
#define SK_LOCAL
#elif defined(_WIN32)
#define SK_LOCAL __declspec(thread)
#else
#define SK_LOCAL _Thread_local
#endif
static SK_LOCAL sk_heap sk_gc = {NULL, NULL, 0, SK_GC_MIN_BYTES, 0};
#ifdef SK_PARALLEL
static SK_LOCAL bool sk_in_worker;
#endif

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
    h->pending = sk_gc.pending;
    sk_gc.pending = h;
}
