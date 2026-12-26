// Trace only initialized slots. Popped elements, old capacity and stale hash
// buckets are not roots. The intrusive work list handles cycles and deep trees
// without a recursive mark stack or allocations during collection.
static void sk_trace_array(const void *slot) {
    sk_array *a = *(sk_array *const *)slot;
    if (a) sk_mark(&a->header);
}

static void sk_trace_map(const void *slot) {
    sk_map *m = *(sk_map *const *)slot;
    if (m) sk_mark(&m->header);
}

#ifdef SK_STDIN_REUSE
static bool sk_stdin_recycle(sk_header *h);
#endif
#ifdef SK_FS_WINDOWS
static bool sk_fs_recycle(sk_header *h);
#endif

// Release an unlinked object. Temporary objects use the collector's usual
// cleanup without making short-lived allocations reusable file windows.
static void sk_release_object(sk_header *h, bool recycle) {
    sk_gc.live -= h->bytes;
    if (h->kind == SK_ARRAY) free(((sk_array *)h)->data);
    if (h->kind == SK_MAP) free(((sk_map *)h)->buckets);
#if defined(SK_FS_WINDOWS) || defined(SK_STDIN_REUSE)
    // An escaped view (even one held by a nested collection) marks its owner.
    if (recycle && h->kind == SK_TEXT) {
#ifdef SK_FS_WINDOWS
        if (sk_fs_recycle(h)) return;
#endif
#ifdef SK_STDIN_REUSE
        if (sk_stdin_recycle(h)) return;
#endif
    }
#else
    (void)recycle;
#endif
    free(h);
}

static void sk_collect_heap(const sk_root *roots) {
    for (const sk_root *r = roots; r; r = r->parent) r->trace(r->slot);
#if defined(SK_FS_WINDOWS) || defined(SK_STDIN_REUSE)
    sk_gc.untraced = 0;
#endif
    while (sk_gc.pending) {
        sk_header *h = sk_gc.pending;
        sk_gc.pending = h->pending;
        if (h->kind == SK_ARRAY) {
            sk_array *a = (sk_array *)h;
            if (a->trace) {
                for (size_t i = 0; i < a->length; ++i) a->trace(a->data + i * a->element_size);
            }
#if defined(SK_FS_WINDOWS) || defined(SK_STDIN_REUSE)
            else sk_gc.untraced += h->bytes - sizeof(*a);
#endif
        } else if (h->kind == SK_MAP) {
            sk_map *m = (sk_map *)h;
            sk_mark(&m->keys->header);
            sk_mark(&m->values->header);
            if (m->hashes) sk_mark(&m->hashes->header);
        }
    }
    sk_header **link = &sk_gc.objects;
    while (*link) {
        sk_header *h = *link;
        if (h->marked) {
            h->marked = false;
            link = &h->next;
        } else {
            *link = h->next;
            sk_release_object(h, roots != NULL);
        }
    }
    sk_gc.limit = sk_gc.live > SIZE_MAX / 2 ? SIZE_MAX : 2 * sk_gc.live;
    if (sk_gc.limit < SK_GC_MIN_BYTES) sk_gc.limit = SK_GC_MIN_BYTES;
}

SK_INLINE void sk_gc_poll(const sk_root *roots) {
#ifndef SK_GC_STRESS
    if (sk_gc.live < sk_gc.limit) return;
#endif
    sk_collect_heap(roots);
}
