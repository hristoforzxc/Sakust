// The submitter keeps the listener and immutable context alive until join.
// Each worker registers the accepted descriptor only in its own registry.
typedef int64_t (*sk_tcp_handler)(const sk_root *, sk_tcp_Connection, const void *);
typedef struct {
    sk_admission gate;
    sk_tcp_fd listener;
    sk_tcp_handler handle;
    const void *context;
    int64_t timeout_ms;
    bool timeout;
} sk_tcp_pool;

typedef struct {
    sk_tcp_pool *pool;
    int64_t failed, total;
    bool overflow;
} sk_tcp_slot;

static int64_t sk_tcp_dispatch(const sk_tcp_pool *pool, sk_tcp_fd client, const sk_tcp_address *addr) {
    if (!sk_tcp_init() || !sk_tcp_nonblock(client)) {
        sk_tcp_drop(client);
        return -1;
    }
    sk_tcp_Connection request = sk_tcp_connected(client, addr);
    if (!request.sk_f_ok) return -1;
    const sk_root root = {SK_WORKER_ROOTS, &request, sk_tcp_Connection_trace};
    return pool->handle(&root, request, pool->context);
}

static SK_THREAD_ENTRY sk_tcp_worker(void *arg) {
    sk_tcp_slot *slot = arg;
    sk_tcp_pool *pool = slot->pool;
    sk_in_worker = true;
    while (sk_admission_begin(&pool->gate)) {
        sk_tcp_address addr;
        sk_tcp_fd fd = sk_tcp_accept_fd(pool->listener, &addr, pool->timeout_ms, &pool->timeout);
        if (fd == SK_TCP_NONE) {
            pool->gate.error = pool->timeout ? SK_LITERAL("accept timeout") : SK_LITERAL("cannot accept TCP connection");
            sk_admission_unlock(&pool->gate);
            break;
        }
        ++pool->gate.accepted;
        sk_admission_unlock(&pool->gate);
        int64_t value = sk_tcp_dispatch(pool, fd, &addr);
#ifdef SK_WORKER_FS
        sk_fs_shutdown();
#endif
#ifdef SK_SERVE_SQLITE
        sk_sqlite_shutdown();
#endif
        sk_tcp_shutdown();
        sk_collect_heap(NULL);
        if (value < 0) ++slot->failed;
        else if (value > INT64_MAX - slot->total) slot->overflow = true;
        else slot->total += value;
    }
    return 0;
}

static sk_tcp_AcceptResult sk_parallel_accept(sk_tcp_Listener server, int64_t workers, int64_t timeout_ms,
                                               int64_t connections, const void *context, sk_tcp_handler handle) {
    sk_tcp_AcceptResult result = {0};
    result.sk_f_error = SK_LITERAL("closed listener");
    sk_tcp_entry *entry = sk_tcp_find(server.sk_f_token, true);
    if (!entry) return result;
    if (workers < 1 || workers > SK_WORKERS || connections < 0 || !sk_tcp_valid_ms(timeout_ms)) {
        result.sk_f_error = SK_LITERAL("invalid parallel_accept workers, timeout or connection limit");
        return result;
    }
    sk_tcp_pool pool = {0};
    pool.gate.limit = connections;
    pool.listener = entry->fd;
    pool.handle = handle;
    pool.context = context;
    pool.timeout_ms = timeout_ms;
    sk_tcp_slot slots[SK_WORKERS] = {0};
    int count = (int)(connections ? sk_min(workers, connections) : workers);
    for (int i = 0; i < count; ++i) slots[i].pool = &pool;
    sk_admission_run(&pool.gate, count, sk_tcp_worker, slots, sizeof(*slots));
    bool overflow = false;
    for (int i = 0; i < count; ++i) {
        result.sk_f_failed += slots[i].failed;
        if (slots[i].overflow || slots[i].total > INT64_MAX - result.sk_f_total) overflow = true;
        else result.sk_f_total += slots[i].total;
    }
    result.sk_f_accepted = pool.gate.accepted;
    result.sk_f_timeout = pool.timeout;
    result.sk_f_error = pool.gate.error;
    if (overflow) {
        result.sk_f_total = 0;
        result.sk_f_error = SK_LITERAL("parallel_accept total overflow");
    }
    result.sk_f_ok = !result.sk_f_error.length;
    return result;
}
