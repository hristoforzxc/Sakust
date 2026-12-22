// All managed objects start with this header. Allocation never starts a
// collection: roots are exact only at the compiler's explicit safe points.
typedef enum { SK_TEXT, SK_ARRAY, SK_MAP } sk_kind;
typedef struct sk_header {
    struct sk_header *next;
    struct sk_header *pending;
    size_t bytes;
    sk_kind kind;
    bool marked;
} sk_header;

typedef void (*sk_trace)(const void *);
typedef struct sk_root {
    const struct sk_root *parent;
    const void *slot;
    sk_trace trace;
} sk_root;

static sk_header *sk_objects, *sk_pending;
static size_t sk_live;
#define SK_GC_MIN_BYTES ((size_t)512 * 1024)
static size_t sk_limit = SK_GC_MIN_BYTES;

static void sk_track(sk_header *h, sk_kind kind, size_t bytes) {
    h->kind = kind;
    h->bytes = bytes;
    h->marked = false;
    h->next = sk_objects;
    sk_objects = h;
    sk_live += bytes;
}

// Array capacity and map buckets grow independently of their stable handles.
static void sk_backing(sk_header *h, size_t old_size, size_t new_size) {
    h->bytes = h->bytes - old_size + new_size;
    sk_live = sk_live - old_size + new_size;
}

static void sk_mark(sk_header *h) {
    if (!h || h->marked) return;
    h->marked = true;
    h->pending = sk_pending;
    sk_pending = h;
}
