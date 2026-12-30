// Persistent, thread-local TCP readiness. Only integer slot numbers are kept
// between calls: listening/connecting can grow and relocate the TCP table.
#if defined(__linux__) && !defined(SK_SELECTOR_POLL)
#include <sys/epoll.h>
#define SK_SELECTOR_EPOLL 1
#endif
#if defined(_WIN32) && !defined(SK_SELECTOR_POLL)
// A shared manual-reset event per group only identifies candidates. WSAPoll
// checks the actual socket state, including EOF and connection errors.
#define SK_SELECTOR_GROUPS 61
#define SK_SELECTOR_GROUPED 1
#else
#define SK_SELECTOR_GROUPS 1
#endif

typedef struct sk_selector_set {
    struct sk_selector_set *next;
    int64_t id;
    size_t count;
    uint32_t heads[SK_SELECTOR_GROUPS];
#ifdef SK_SELECTOR_EPOLL
    int fd;
#else
    sk_tcp_pollfd *polls;
    uint32_t *slots;
    size_t capacity;
#ifdef _WIN32
    unsigned batches;
#endif
#ifdef SK_SELECTOR_GROUPED
    WSAEVENT signals[SK_SELECTOR_GROUPS];
    // Small sets do not need event objects or the per-read notification
    // cost. A failed optional promotion falls back to an ordinary poll.
    bool grouped, plain;
    uint64_t pending, writable, unconfirmed;
    unsigned writers[SK_SELECTOR_GROUPS];
#endif
#endif
} sk_selector_set;

static sk_selector_set *sk_selector_lookup(sk_selector_Selector token) {
    sk_selector_set *set = sk_tcp_state.selectors;
    while (set && set->id != token.sk_f_token.sk_f_id) set = set->next;
    return set;
}

static sk_selector_Created sk_selector_create(void) {
    sk_selector_Created out = {0};
    out.sk_f_error = SK_LITERAL("cannot create TCP selector");
    if (!sk_tcp_init() || sk_tcp_state.serial == INT64_MAX) return out;
    sk_selector_set *set = calloc(1, sizeof(*set));
    if (!set) return out;
#ifdef SK_SELECTOR_EPOLL
    set->fd = epoll_create1(EPOLL_CLOEXEC);
    if (set->fd < 0) { free(set); return out; }
#endif
    set->id = ++sk_tcp_state.serial;
    set->next = sk_tcp_state.selectors;
    sk_tcp_state.selectors = set;
    out.sk_f_value.sk_f_token.sk_f_id = set->id;
    out.sk_f_ok = true;
    out.sk_f_error = SK_LITERAL("");
    return out;
}

#ifdef SK_SELECTOR_GROUPED
static void sk_selector_unwrite(sk_selector_set *set, size_t group) {
    if (!--set->writers[group]) set->writable &= ~(UINT64_C(1) << group);
}

// Subscribe before the first blocked write. FD_WRITE is an edge, whereas
// selector clients expect a level. The grouped wait also probes for space.
static int sk_selector_listen(sk_tcp_entry *e, WSAEVENT signal) {
    return WSAEventSelect(e->fd, signal, e->listener ? FD_ACCEPT | FD_CLOSE : FD_READ | FD_WRITE | FD_CLOSE);
}
#endif

// Doubly linked watch lists use one-based slots, independent of the free list.
static void sk_selector_detach(sk_tcp_entry *e) {
    sk_selector_set *set = e->selector;
    size_t slot = (size_t)(e - sk_tcp_state.entries);
#ifdef SK_SELECTOR_EPOLL
    (void)epoll_ctl(set->fd, EPOLL_CTL_DEL, e->fd, NULL);
#elif defined(SK_SELECTOR_GROUPED)
    if (set->grouped) (void)WSAEventSelect(e->fd, NULL, 0);
    if (e->interests & SK_TCP_WRITE) sk_selector_unwrite(set, slot % SK_SELECTOR_GROUPS);
#endif
    if (e->prev_watch) sk_tcp_state.entries[e->prev_watch - 1].next_watch = e->next_watch;
    else set->heads[slot % SK_SELECTOR_GROUPS] = e->next_watch;
    if (e->next_watch) sk_tcp_state.entries[e->next_watch - 1].prev_watch = e->prev_watch;
    --set->count;
    e->selector = NULL;
    e->prev_watch = e->next_watch = 0;
    e->interests = 0;
#ifdef _WIN32
    e->reported = false;
#endif
}

// Half-close cancels only write interest. A read/write registration keeps
// its index and may still receive the peer's final response or EOF.
static bool sk_selector_finish_write(sk_tcp_entry *e) {
    if (!(e->interests & SK_TCP_READ)) {
        sk_selector_detach(e);
        return true;
    }
#ifdef SK_SELECTOR_EPOLL
    struct epoll_event ev = {0};
    ev.data.u64 = (size_t)(e - sk_tcp_state.entries);
    ev.events = EPOLLIN;
    if (epoll_ctl(e->selector->fd, EPOLL_CTL_MOD, e->fd, &ev)) {
        sk_selector_detach(e);
        return false;
    }
#elif defined(SK_SELECTOR_GROUPED)
    size_t group = (size_t)(e - sk_tcp_state.entries) % SK_SELECTOR_GROUPS;
    sk_selector_unwrite(e->selector, group);
    e->selector->pending |= UINT64_C(1) << group;
#endif
    e->interests = SK_TCP_READ;
    return true;
}

static void sk_selector_destroy(sk_selector_set **link) {
    sk_selector_set *set = *link;
    *link = set->next;
    for (size_t i = 0; i < SK_SELECTOR_GROUPS; ++i) {
        while (set->heads[i]) sk_selector_detach(&sk_tcp_state.entries[set->heads[i] - 1]);
    }
#ifdef SK_SELECTOR_EPOLL
    close(set->fd);
#else
#ifdef SK_SELECTOR_GROUPED
    if (set->grouped) {
        for (DWORD i = 0; i < SK_SELECTOR_GROUPS; ++i) WSACloseEvent(set->signals[i]);
    }
#endif
    free(set->polls);
    free(set->slots);
#endif
    free(set);
}

static void sk_selector_shutdown(void) {
    while (sk_tcp_state.selectors) sk_selector_destroy(&sk_tcp_state.selectors);
}

static sk_tcp_Status sk_selector_close(sk_selector_Selector token) {
    sk_selector_set **link = &sk_tcp_state.selectors;
    while (*link && (*link)->id != token.sk_f_token.sk_f_id) link = &(*link)->next;
    if (!*link) return sk_tcp_status(SK_LITERAL("closed selector"));
    sk_selector_destroy(link);
    return sk_tcp_status(SK_LITERAL(""));
}

static sk_tcp_Status sk_selector_remove(sk_selector_Selector token, sk_tcp_Watch w) {
    sk_selector_set *set = sk_selector_lookup(token);
    if (!set) return sk_tcp_status(SK_LITERAL("closed selector"));
    sk_tcp_entry *e = sk_tcp_find(w.sk_f_token, w.sk_f_listener);
    if (!e || e->selector != set) return sk_tcp_status(SK_LITERAL("socket not registered"));
    sk_selector_detach(e);
    return sk_tcp_status(SK_LITERAL(""));
}

static sk_tcp_Status sk_selector_update(sk_selector_Selector token, sk_tcp_Watch w, int64_t key) {
    sk_selector_set *set = sk_selector_lookup(token);
    if (!set) return sk_tcp_status(SK_LITERAL("closed selector"));
    sk_tcp_entry *e = sk_tcp_find(w.sk_f_token, w.sk_f_listener);
    if (!e) return sk_tcp_status(SK_LITERAL("closed watched socket"));
    if (e->selector && e->selector != set) return sk_tcp_status(SK_LITERAL("socket in another selector"));
    if ((!w.sk_f_readable && !w.sk_f_writable) || (w.sk_f_writable && (e->listener || e->shut)))
        return sk_tcp_status(SK_LITERAL("invalid watch interests"));
    if (!e->selector && set->count >= INT_MAX) return sk_tcp_status(SK_LITERAL("too many registrations"));
    short flags = (short)((w.sk_f_readable ? SK_TCP_READ : 0) | (w.sk_f_writable ? SK_TCP_WRITE : 0));
    size_t slot = (size_t)w.sk_f_token.sk_f_slot, group = slot % SK_SELECTOR_GROUPS;
    if (e->selector && e->interests == flags) {
        e->key = key;
        return sk_tcp_status(SK_LITERAL(""));
    }
    if (!sk_tcp_io_mode(e, 0)) return sk_tcp_status(SK_LITERAL("cannot set TCP mode"));
#ifdef SK_SELECTOR_EPOLL
    struct epoll_event ev = {0};
    ev.data.u64 = slot;
    ev.events = (w.sk_f_readable ? EPOLLIN : 0) | (w.sk_f_writable ? EPOLLOUT : 0);
    if (epoll_ctl(set->fd, e->selector ? EPOLL_CTL_MOD : EPOLL_CTL_ADD, e->fd, &ev))
        return sk_tcp_status(SK_LITERAL("cannot register socket"));
#elif defined(SK_SELECTOR_GROUPED)
    if (set->grouped && !e->selector && sk_selector_listen(e, set->signals[group]))
        return sk_tcp_status(SK_LITERAL("cannot register socket"));
    if (e->interests & SK_TCP_WRITE) sk_selector_unwrite(set, group);
    if (flags & SK_TCP_WRITE) {
        ++set->writers[group];
        set->writable |= UINT64_C(1) << group;
    }
    set->pending |= UINT64_C(1) << group;
#endif
    if (!e->selector) {
        e->selector = set;
        e->next_watch = set->heads[group];
        if (e->next_watch) sk_tcp_state.entries[e->next_watch - 1].prev_watch = (uint32_t)slot + 1;
        set->heads[group] = (uint32_t)slot + 1;
        ++set->count;
    }
    e->key = key;
    e->interests = flags;
    return sk_tcp_status(SK_LITERAL(""));
}

static void sk_selector_emit(sk_array *dest, int64_t key, bool readable, bool writable, bool hup, bool failed) {
    sk_tcp_Event item = {key, readable, writable, hup, failed};
    sk_array_push(dest, &item, sizeof(item));
}

#ifdef SK_SELECTOR_EPOLL
static bool sk_selector_ready(sk_selector_set *set, sk_array *dest, int64_t deadline) {
    // Level-triggered epoll rotates through larger sets on successive waits.
    struct epoll_event events[256];
    for (;;) {
        int64_t ms = deadline == INT64_MAX ? -1 : 0;
        if (deadline && ms != -1) ms = sk_max(0, deadline - sk_time_monotonic_ms());
        int n = epoll_wait(set->fd, events, 256, (int)ms);
        if (n < 0) {
            if (errno != EINTR) return false;
            if (!ms) return true;
            continue;
        }
        for (int i = 0; i < n; ++i) {
            size_t slot = (size_t)events[i].data.u64;
            uint32_t f = events[i].events;
            sk_selector_emit(dest, sk_tcp_state.entries[slot].key, (f & EPOLLIN) != 0, (f & EPOLLOUT) != 0,
                             (f & EPOLLHUP) != 0, (f & EPOLLERR) != 0);
        }
        return true;
    }
}
#else
static bool sk_selector_room(sk_selector_set *set) {
    if (set->capacity >= set->count) return true;
    size_t cap = set->capacity ? set->capacity : 16;
    while (cap < set->count) cap += cap / 2;
    if (cap > SIZE_MAX / sizeof(*set->polls) || cap > SIZE_MAX / sizeof(*set->slots)) return false;
    sk_tcp_pollfd *polls = realloc(set->polls, cap * sizeof(*polls));
    if (!polls) return false;
    set->polls = polls;
    uint32_t *slots = realloc(set->slots, cap * sizeof(*slots));
    if (!slots) return false;
    set->slots = slots;
    set->capacity = cap;
    return true;
}

#ifdef SK_SELECTOR_GROUPED
// Promote once, after at least one full batch of sockets is present. The
// first probe checks every group, including bytes queued before promotion.
static void sk_selector_promote(sk_selector_set *set) {
    size_t count = 0;
    for (; count < SK_SELECTOR_GROUPS; ++count) {
        set->signals[count] = WSACreateEvent();
        if (set->signals[count] == WSA_INVALID_EVENT) goto fallback;
    }
    for (size_t i = 0; i < SK_SELECTOR_GROUPS; ++i) {
        for (size_t pos = set->heads[i]; pos;) {
            sk_tcp_entry *e = &sk_tcp_state.entries[pos - 1];
            if (sk_selector_listen(e, set->signals[i])) goto fallback;
            pos = e->next_watch;
        }
    }
    set->grouped = true;
    set->pending = UINT64_MAX;
    return;
fallback:
    for (size_t i = 0; i < SK_SELECTOR_GROUPS; ++i) {
        for (size_t pos = set->heads[i]; pos;) {
            sk_tcp_entry *e = &sk_tcp_state.entries[pos - 1];
            (void)WSAEventSelect(e->fd, NULL, 0);
            pos = e->next_watch;
        }
    }
    while (count) WSACloseEvent(set->signals[--count]);
    set->plain = true;
}

static bool sk_selector_groups(sk_selector_set *set, int64_t deadline, uint64_t *mask) {
    // A successful WSAPoll can report only part of a simultaneous wave.
    // Keep the signaled groups for a second probe, including groups that
    // returned no events in that first batch. Also recheck returned events
    // for level readiness when the application consumed only a prefix.
    *mask = set->pending;
    set->pending = 0;
    // A run of partial batches can outlive the signal that started it.
    // Revisit all unconfirmed groups before blocking and on each
    // fairness probe during continuous traffic.
    if (!*mask || set->batches >= 8) *mask |= set->unconfirmed;
    DWORD timeout = deadline == INT64_MAX ? WSA_INFINITE : 0;
    if (deadline && deadline != INT64_MAX) timeout = (DWORD)sk_max(0, deadline - sk_time_monotonic_ms());
    // A write-only watch may predate this selector or the last WSAEWOULDBLOCK.
    // Do not rely on another FD_WRITE notification in those cases. Wake up
    // periodically for just the groups containing a waiting writer.
    if (set->writable && timeout > 8) timeout = 8;
    DWORD first = 0;
    while (first < SK_SELECTOR_GROUPS) {
        DWORD hit = WSAWaitForMultipleEvents(SK_SELECTOR_GROUPS - first, set->signals + first,
                                             FALSE, *mask ? 0 : timeout, FALSE);
        if (hit == WSA_WAIT_TIMEOUT) break;
        if (hit == WSA_WAIT_FAILED || hit - WSA_WAIT_EVENT_0 >= SK_SELECTOR_GROUPS - first) return false;
        DWORD i = first + (hit - WSA_WAIT_EVENT_0);
        if (!WSAResetEvent(set->signals[i])) return false;
        *mask |= UINT64_C(1) << i;
        set->pending |= UINT64_C(1) << i;
        first = i + 1;
    }
    *mask |= set->writable;
    return true;
}
#endif

static size_t sk_selector_collect(sk_selector_set *set, uint64_t mask, bool unseen) {
    size_t count = 0;
    for (size_t group = 0; group < SK_SELECTOR_GROUPS; ++group) {
        if (!(mask & (UINT64_C(1) << group))) continue;
        for (size_t cursor = set->heads[group]; cursor;) {
            size_t slot = cursor - 1;
            sk_tcp_entry *e = &sk_tcp_state.entries[slot];
            cursor = e->next_watch;
#ifdef _WIN32
            if (unseen && e->reported) continue;
            if (!set->batches) e->reported = false;
#else
            (void)unseen;
#endif
            set->polls[count].fd = e->fd;
            set->polls[count].events = e->interests;
            set->polls[count].revents = 0;
            set->slots[count++] = (uint32_t)slot;
        }
    }
    return count;
}

static bool sk_selector_ready(sk_selector_set *set, sk_array *dest, int64_t deadline) {
    if (!sk_selector_room(set)) return false;
#ifdef SK_SELECTOR_GROUPED
    set->pending |= set->writable;
#endif
    for (;;) {
        uint64_t mask = UINT64_MAX;
        bool grouped = false;
#ifdef SK_SELECTOR_GROUPED
        if (!set->grouped && !set->plain && set->count >= 64) sk_selector_promote(set);
        grouped = set->grouped && set->count >= 64;
        if (grouped) {
            if (!sk_selector_groups(set, deadline, &mask)) { set->pending = UINT64_MAX; return false; }
            if (!mask) return true;
        } else set->pending = UINT64_MAX;
#endif
        size_t count;
        int n;
#ifdef _WIN32
        // A continuously ready socket can repeatedly win an incomplete
        // WSAPoll, even within a single group. Every eighth batch first
        // poll only registrations not yet reported in this round. When
        // none remain ready, start a fresh round with the entire mask.
        bool sweep = set->batches >= 8;
        if (sweep) set->batches = 0;
        if (sweep) {
            count = sk_selector_collect(set, mask, true);
            n = count ? sk_tcp_poll(set->polls, (int)count, 0) : 0;
        }
        if (!sweep || !n)
#endif
        {
            count = sk_selector_collect(set, mask, false);
            n = count ? sk_tcp_poll(set->polls, (int)count, grouped ? 0 : deadline) : 0;
        }
        if (n < 0) {
#ifdef SK_SELECTOR_GROUPED
            set->pending = UINT64_MAX;
#endif
            return false;
        }
#ifdef _WIN32
        set->batches = n ? set->batches + 1 : 0;
#endif
        for (size_t i = 0; i < count && n; ++i) {
            short f = set->polls[i].revents;
            if (!f) continue;
            size_t slot = set->slots[i];
#ifdef _WIN32
            sk_tcp_state.entries[slot].reported = true;
#endif
            sk_selector_emit(dest, sk_tcp_state.entries[slot].key, (f & SK_TCP_READ) != 0,
                             (f & SK_TCP_WRITE) != 0, (f & POLLHUP) != 0, (f & (POLLERR | POLLNVAL)) != 0);
#ifdef SK_SELECTOR_GROUPED
            set->pending |= UINT64_C(1) << (slot % SK_SELECTOR_GROUPS);
#endif
            --n;
        }
#ifdef SK_SELECTOR_GROUPED
        if (grouped) {
            if (dest->length) set->unconfirmed |= mask;
            else {
                set->unconfirmed &= ~mask;
                // Also cover a caller polling with a zero timeout. Only
                // one extra pass is needed to check the remaining groups.
                if (set->unconfirmed) {
                    set->pending |= set->unconfirmed;
                    continue;
                }
            }
        }
#endif
        if (!grouped || dest->length || !sk_tcp_pending(deadline)) return true;
    }
}
#endif

static sk_tcp_Status sk_selector_wait_into(sk_selector_Selector token, sk_array *dest, int64_t ms) {
    sk_array_clear(dest);
    sk_selector_set *set = sk_selector_lookup(token);
    if (!set) return sk_tcp_status(SK_LITERAL("closed selector"));
    if (!set->count || !sk_tcp_valid_ms(ms)) return sk_tcp_status(SK_LITERAL("invalid selector wait"));
    if (!sk_selector_ready(set, dest, sk_tcp_deadline(ms))) return sk_tcp_status(SK_LITERAL("TCP selector failed"));
    return sk_tcp_status(SK_LITERAL(""));
}
