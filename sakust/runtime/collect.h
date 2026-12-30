// Trace only initialized slots. Popped elements, old capacity and stale hash
// buckets are not roots. The intrusive work list handles cycles and deep trees
// without a recursive mark stack or allocations during marking.
static void sk_trace_array(const void *slot) {
    sk_array *a = *(sk_array *const *)slot;
    if (a) sk_mark(&a->header);
}

static void sk_trace_map(const void *slot) {
    sk_map *m = *(sk_map *const *)slot;
    if (m) sk_mark(&m->header);
}

#ifdef SK_TCP_WINDOWS
static bool sk_tcp_recycle(sk_header *h);
#endif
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
    if (h == sk_gc.string_page) sk_gc.string_page = NULL;
    if (h->kind == SK_TEXT_RUN) sk_leaf_resize(h->bytes - sizeof(sk_text_run), 0);
    if (h->kind == SK_ARRAY || h->kind == SK_SHORT_ARRAY || h->kind == SK_BYTE_STORE) {
        sk_array *a = (sk_array *)h;
        if (!a->trace) sk_leaf_resize(h->bytes - sizeof(*a), 0);
        if (h->kind != SK_SHORT_ARRAY) free(a->data);
    }
#ifdef SK_TRIM_VIEWS
    if (h->kind == SK_VIEW_PAGE) sk_leaf_resize(h->bytes - sizeof(sk_view_page), 0);
#endif
    if (h->kind == SK_MAP) {
        sk_map *m = (sk_map *)h;
        sk_leaf_resize(h->bytes - sizeof(*m), 0);
        free(m->buckets);
#ifdef SK_MAP_EDITS
        free(m->order);
#endif
    }
#ifdef SK_TCP_WINDOWS
    if (h == sk_gc.tcp_page) sk_gc.tcp_page = NULL;
    if (recycle && h->kind == SK_TCP_RUN && sk_tcp_recycle(h)) return;
#endif
#if defined(SK_FS_WINDOWS) || defined(SK_STDIN_REUSE)
#ifdef SK_JSON_STREAM
    if (recycle && h->kind == SK_STRING_PAGE && sk_fs_recycle(h)) return;
#endif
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

#ifdef SK_TRIM_VIEWS
// Every recorded slot belongs to a marked array. No stack slot, worker
// input, file window or address borrowed by an adapter is ever rewritten.
// Pack the surviving bytes before recycling the large block. Allocation is
// optional. A failure keeps the original allocation and all aliases.
// During the mark pass an already live page can lend its unused tail to
// more slices. No cached pointer survives a collection, heap swap or worker.
// Only the owner thread can write to that tail. Published ranges never move.
static size_t sk_view_room(const sk_view_page *page) {
    return page ? page->header.bytes - sizeof(*page) - page->used : 0;
}

static sk_header *sk_trim_views(sk_header *h, sk_view_page **available, size_t *spare) {
    // Repeated and overlapping views may cost far more than the union of
    // their bytes. Compare a single covering span with separate copies.
    // All addresses here lie inside one published text or binary range.
    const char *lo = h->views->data, *hi = lo + h->views->length;
    size_t limit = sk_view_limit(h), bytes = h->views->length;
    bool together = false;
    if (h->views->view_next) {
        for (sk_string *s = h->views->view_next; s; s = s->view_next) {
            if (s->data < lo) lo = s->data;
            if (s->data + s->length > hi) hi = s->data + s->length;
            if (bytes <= limit) bytes = s->length > limit - bytes ? limit + 1 : bytes + s->length;
        }
        // Subtraction is defined only for distances representable in ptrdiff_t.
        if (h->bytes <= PTRDIFF_MAX && (size_t)(hi - lo) <= bytes) {
            bytes = (size_t)(hi - lo);
            together = true;
        }
        if (bytes > limit) {
            sk_pin_views(h);
            return h;
        }
    }
    sk_view_page *page = *available;
    sk_header *replacement = NULL;
    if (bytes > sk_view_room(page) || !page) {
        size_t capacity = bytes < 1024 ? 4096 : 16384;
        if (capacity > h->bytes / 4) capacity = h->bytes / 4;
        if (capacity < bytes) capacity = bytes;
        // Reserve whole extra spans only after similar live pages already
        // exist. Spend at most one eighth of their size across this sweep.
        if (bytes > h->bytes / 8 && bytes >= 8192 && bytes <= 131072) {
            size_t room = *spare < 262144 ? *spare : 262144;
            size_t count = room / bytes;
            size_t extra = (count < 7 ? count : 7) * bytes;
            capacity += extra;
            *spare -= extra;
        }
        page = (sk_view_page *)malloc(sizeof(*page) + capacity);
        if (!page) {
            sk_pin_views(h);
            return h;
        }
        page->header = *h;
        page->header.pending = NULL;
        page->header.kind = SK_VIEW_PAGE;
        page->header.bytes = sizeof(*page) + capacity;
        page->used = 0;
        sk_gc.live += page->header.bytes;
        sk_leaf_resize(0, capacity);
        replacement = &page->header;
    }
    char *dst = page->data + page->used;
    if (together) memcpy(dst, lo, bytes);
    while (h->views) {
        sk_string *s = h->views;
        h->views = s->view_next;
        if (together) s->data = dst + (size_t)(s->data - lo);
        else {
            memcpy(dst, s->data, s->length);
            s->data = dst;
            dst += s->length;
        }
        s->owner = &page->header;
    }
    page->used += bytes;
    if (sk_view_room(page) >= sk_view_room(*available)) *available = page;
    sk_release_object(h, true);
    return replacement;
}
#endif

static void sk_collect_heap(const sk_root *roots) {
    for (const sk_root *r = roots; r; r = r->parent) r->trace(r->slot);
#ifdef SK_TRIM_VIEWS
    sk_view_page *saved = NULL;
    size_t spare = 0;
    sk_saving = true;
#endif
    while (sk_gc.pending) {
        sk_header *h = sk_gc.pending;
        sk_gc.pending = h->pending;
#ifdef SK_TRIM_VIEWS
        if (h->kind == SK_VIEW_PAGE) {
            sk_view_page *page = (sk_view_page *)h;
            if (sk_view_room(page) > sk_view_room(saved)) saved = page;
            if (page->used >= 8192) spare += page->used / 8;
        }
#endif
        if (h->kind == SK_ARRAY || h->kind == SK_SHORT_ARRAY) {
            sk_array *a = (sk_array *)h;
            if (a->trace) {
                for (size_t i = 0; i < a->length; ++i) a->trace(a->data + i * a->element_size);
            }
        } else if (h->kind == SK_MAP) {
            sk_map *m = (sk_map *)h;
            sk_mark(&m->keys->header);
            sk_mark(&m->values->header);
            if (m->hashes) sk_mark(&m->hashes->header);
        }
    }
#ifdef SK_TRIM_VIEWS
    sk_saving = false;
#endif
    sk_header **link = &sk_gc.objects;
    while (*link) {
        sk_header *h = *link;
        if (h->marked) {
            h->marked = false;
#ifdef SK_TRIM_VIEWS
            if (sk_can_trim(h) && h->views) {
                sk_header *next = h->next;
                h = sk_trim_views(h, &saved, &spare);
                if (!h) {
                    *link = next;
                    continue;
                }
                *link = h;
            }
#endif
            link = &h->next;
        } else {
            *link = h->next;
            sk_release_object(h, roots != NULL);
        }
    }
#if defined(SK_FS_WINDOWS) || defined(SK_STDIN_REUSE)
    sk_gc.retained = sk_gc.live - sk_gc.untraced;
#endif
    sk_gc.limit = sk_gc.live > SIZE_MAX / 2 ? SIZE_MAX : 2 * sk_gc.live;
    if (sk_gc.limit < SK_GC_MIN_BYTES) sk_gc.limit = SK_GC_MIN_BYTES;
}

SK_INLINE void sk_gc_poll(const sk_root *roots) {
#ifndef SK_GC_STRESS
    if (sk_gc.live < sk_gc.limit) return;
#endif
    sk_collect_heap(roots);
}
