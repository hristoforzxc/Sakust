// The caller keeps its heap and the listener registry frozen until join.
// Workers borrow only immutable context. Each owns the entire lifetime of a
// connection, including the request graph, handler result and socket close.
typedef sk_server_Reply (*sk_handler)(const sk_root *, sk_server_Request, const void *);
typedef struct {
    sk_socket listener;
    sk_handler handle;
    const void *context;
    int max_bytes;
    int64_t timeout_ms, limit;
    // Only the admission lock protects accepted and error. There is no queue
    // of accepted sockets: busy workers leave new clients in the OS backlog.
    int64_t accepted;
    sk_string error;
#ifdef _WIN32
    SRWLOCK lock;
#else
    pthread_mutex_t lock;
#endif
} sk_serve_pool;

typedef struct {
    sk_serve_pool *pool;
    int64_t replied, rejected, failed;
} sk_serve_slot;

static void sk_serve_lock(sk_serve_pool *pool) {
#ifdef _WIN32
    AcquireSRWLockExclusive(&pool->lock);
#else
    if (pthread_mutex_lock(&pool->lock)) sk_runtime_error("cannot lock server");
#endif
}

static void sk_serve_unlock(sk_serve_pool *pool) {
#ifdef _WIN32
    ReleaseSRWLockExclusive(&pool->lock);
#else
    if (pthread_mutex_unlock(&pool->lock)) sk_runtime_error("cannot unlock server");
#endif
}

static sk_socket sk_serve_next(sk_serve_pool *pool) {
    sk_socket client = SK_NO_SOCKET;
    sk_serve_lock(pool);
    if (!pool->error.length && (!pool->limit || pool->accepted < pool->limit)) {
        if (pool->accepted == INT64_MAX) {
            pool->error = SK_LITERAL("server connection counter exhausted");
        } else {
            // Wait indefinitely for the next connection. Only one worker can
            // wait here, so another cannot race it past the final admission.
            int ready;
            do {
                ready = sk_server_accept(pool->listener, &client, sk_server_now() + INT_MAX);
            } while (!ready);
            if (ready < 0) pool->error = SK_LITERAL("cannot accept connection");
            else ++pool->accepted;
        }
    }
    sk_serve_unlock(pool);
    return client;
}

static void sk_serve_one(sk_serve_slot *slot, sk_socket client) {
    const sk_serve_pool *pool = slot->pool;
    int64_t timeout = pool->timeout_ms;
    if (!sk_server_nonblock(client)) { ++slot->failed; return; }
    sk_server_Request request = sk_server_empty_request();
    int status = sk_server_request(client, &request, pool->max_bytes, sk_server_now() + timeout);
    if (status) {
        sk_server_reject(client, status, sk_server_now() + sk_min(timeout, 250));
        ++slot->rejected;
        return;
    }
    request.sk_f_ok = true;
    const sk_root root = {SK_WORKER_ROOTS, &request, sk_server_Request_trace};
    sk_server_Reply reply = pool->handle(&root, request, pool->context);
#ifdef SK_WORKER_FS
    sk_fs_shutdown();
#endif
#ifdef SK_SERVE_SQLITE
    // Roll back forgotten transactions before waiting on a slow reader.
    sk_sqlite_shutdown();
#endif
    // No GC safe point between the return and the last use of the reply.
    bool head = sk_equal(request.sk_f_method, SK_LITERAL("HEAD"));
    sk_reply_result sent = sk_server_send(client, head, reply.sk_f_status, reply.sk_f_content_type,
                                          reply.sk_f_body, timeout);
    if (sent == SK_REPLY_INVALID) sk_server_reject(client, 500, sk_server_now() + sk_min(timeout, 250));
    if (sent == SK_REPLY_SENT) ++slot->replied;
    else ++slot->failed;
}

static SK_THREAD_ENTRY sk_serve_worker(void *arg) {
    sk_serve_slot *slot = arg;
    sk_in_worker = true;
    for (;;) {
        sk_socket client = sk_serve_next(slot->pool);
        if (client == SK_NO_SOCKET) break;
        sk_serve_one(slot, client);
        sk_socket_close(client);
        sk_collect_heap(NULL);
    }
    return 0;
}

static sk_server_ServeResult sk_parallel_serve(sk_server_Listener server, int64_t workers, int64_t max_bytes,
                                               int64_t timeout_ms, int64_t connections, const void *context,
                                               sk_handler handle) {
    sk_server_ServeResult result = {0};
    sk_server_entry *entry;
    result.sk_f_error = sk_server_check(server, max_bytes, timeout_ms, &entry);
    if (result.sk_f_error.length) return result;
    if (workers < 1 || workers > SK_WORKERS || connections < 0) {
        result.sk_f_error = SK_LITERAL("parallel_serve expects 1..64 workers and a nonnegative connection limit");
        return result;
    }
    sk_serve_pool pool = {0};
    pool.listener = entry->listener;
    pool.handle = handle;
    pool.context = context;
    pool.max_bytes = (int)max_bytes;
    pool.timeout_ms = timeout_ms;
    pool.limit = connections;
    pool.error = SK_LITERAL("");
#ifdef _WIN32
    InitializeSRWLock(&pool.lock);
#else
    if (pthread_mutex_init(&pool.lock, NULL)) {
        result.sk_f_error = SK_LITERAL("cannot initialize server lock");
        return result;
    }
#endif
    sk_thread threads[SK_WORKERS];
    sk_serve_slot slots[SK_WORKERS] = {0};
    int count = (int)(connections ? sk_min(workers, connections) : workers);
    // The admission lock doubles as a start gate. A partial startup takes
    // no requests, and even the first worker observes the failure before I/O.
    sk_serve_lock(&pool);
    int started = 0;
    while (started < count) {
        slots[started].pool = &pool;
        if (!(sk_thread_launch(&threads[started], sk_serve_worker, &slots[started]))) {
            pool.error = SK_LITERAL("cannot start server worker");
            break;
        }
        ++started;
    }
    sk_serve_unlock(&pool);
    for (int i = 0; i < started; ++i) {
        if (!sk_thread_join(threads[i])) {
            fputs("Sakust runtime error: cannot join server worker\n", stderr);
            fflush(stderr);
            _Exit(70);
        }
        result.sk_f_replied += slots[i].replied;
        result.sk_f_rejected += slots[i].rejected;
        result.sk_f_failed += slots[i].failed;
    }
#ifndef _WIN32
    if (pthread_mutex_destroy(&pool.lock)) sk_runtime_error("cannot destroy server lock");
#endif
    result.sk_f_accepted = pool.accepted;
    result.sk_f_error = pool.error;
    result.sk_f_ok = !pool.error.length;
    return result;
}
