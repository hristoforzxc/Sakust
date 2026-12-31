// Native TCP. Only the thread that created a handle may use it.
// The registry holds no managed pointers, even when a worker borrows inputs.
#ifdef _WIN32
typedef SOCKET sk_tcp_fd;
typedef int sk_tcp_addrlen;
typedef WSAPOLLFD sk_tcp_pollfd;
#define SK_TCP_NONE INVALID_SOCKET
#define SK_TCP_READ POLLRDNORM
#define SK_TCP_WRITE POLLWRNORM
#define SK_TCP_SHUT SD_SEND
#define sk_tcp_drop closesocket
static bool sk_tcp_nonblock(sk_tcp_fd fd) {
    u_long mode = 1;
    return !ioctlsocket(fd, FIONBIO, &mode) &&
           SetHandleInformation((HANDLE)fd, HANDLE_FLAG_INHERIT, 0);
}
static bool sk_tcp_interrupted(void) { return WSAGetLastError() == WSAEINTR; }
static bool sk_tcp_again(void) {
    int code = WSAGetLastError();
    return code == WSAEINTR || code == WSAEWOULDBLOCK;
}
static bool sk_tcp_connecting(void) {
    int code = WSAGetLastError();
    return code == WSAEWOULDBLOCK || code == WSAEINPROGRESS || code == WSAEINTR;
}
#else
#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <netdb.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <poll.h>
#include <sys/socket.h>
#include <sys/uio.h>
#include <unistd.h>
typedef int sk_tcp_fd;
typedef socklen_t sk_tcp_addrlen;
typedef struct pollfd sk_tcp_pollfd;
#define SK_TCP_NONE (-1)
#define SK_TCP_READ POLLIN
#define SK_TCP_WRITE POLLOUT
#define SK_TCP_SHUT SHUT_WR
#define sk_tcp_drop close
static bool sk_tcp_nonblock(sk_tcp_fd fd) {
    int flags = fcntl(fd, F_GETFL);
    return flags >= 0 && !fcntl(fd, F_SETFL, flags | O_NONBLOCK) && !fcntl(fd, F_SETFD, FD_CLOEXEC);
}
static bool sk_tcp_interrupted(void) { return errno == EINTR; }
static bool sk_tcp_again(void) { return errno == EINTR || errno == EAGAIN || errno == EWOULDBLOCK; }
static bool sk_tcp_connecting(void) { return errno == EINPROGRESS || errno == EINTR; }
#endif

// Only slot links use 32 bits. Public keys and handle generations keep
// their full width, even when a descriptor is closed and reused often.
typedef struct {
    int64_t id;
#ifdef SK_TCP_SELECTOR
    struct sk_selector_set *selector;
    int64_t key;
#endif
    sk_tcp_fd fd;
    uint32_t watch;
    union {
#ifdef SK_TCP_SELECTOR
        uint32_t prev_watch;
#endif
        uint32_t next;  // Only while vacant. A closed entry is never linked in a selector.
    };
#ifdef SK_TCP_SELECTOR
    uint32_t next_watch;
    short interests;
#endif
    unsigned char listener : 1, shut : 1, blocking : 1, wide : 1;
#if defined(SK_TCP_SELECTOR) && defined(_WIN32)
    unsigned char reported : 1;
#endif
} sk_tcp_entry;

typedef struct {
    sk_tcp_entry *entries;
    sk_buffer *spare;
    sk_text_run *windows[2];
    unsigned char *gather;
    size_t gather_capacity;
    sk_tcp_pollfd *poll_table;
    size_t poll_capacity;
    size_t spare_capacity;
    size_t used, capacity;
    int64_t serial;
    uint32_t vacant, round;
#ifdef SK_TCP_SELECTOR
    struct sk_selector_set *selectors;
#endif
    bool active;
} sk_tcp_registry;
static SK_LOCAL sk_tcp_registry sk_tcp_state;

#ifdef SK_TCP_SELECTOR
static void sk_selector_shutdown(void);
static void sk_selector_detach(sk_tcp_entry *e);
static bool sk_selector_finish_write(sk_tcp_entry *e);
#endif

static void sk_tcp_shutdown(void) {
    sk_tcp_registry *r = &sk_tcp_state;
    if (!r->active) return;
#ifdef SK_TCP_SELECTOR
    sk_selector_shutdown();
#endif
    for (size_t i = 0; i < r->used; ++i) if (r->entries[i].id) sk_tcp_drop(r->entries[i].fd);
    free(r->entries);
    free(r->poll_table);
    free(r->gather);
    free(r->spare);
    free(r->windows[0]);
    free(r->windows[1]);
#ifdef _WIN32
    WSACleanup();
#endif
    sk_tcp_registry empty = {0};
    *r = empty;
}

#ifdef SK_PARALLEL
// Each invocation in a pool has its own scope, including those on the
// submitting thread. The type checker also rejects nested handle transfers.
static sk_tcp_registry sk_tcp_enter(void) {
    sk_tcp_registry previous = sk_tcp_state, empty = {0};
    sk_tcp_state = empty;
    return previous;
}
static void sk_tcp_leave(sk_tcp_registry previous) {
    sk_tcp_shutdown();
    sk_tcp_state = previous;
}
#endif

static bool sk_tcp_init(void) {
    if (sk_tcp_state.active) return true;
#ifdef _WIN32
    WSADATA wsa;
    if (WSAStartup(MAKEWORD(2, 2), &wsa)) return false;
#endif
    sk_tcp_state.active = true;
#ifdef SK_PARALLEL
    if (sk_in_worker) return true;
#endif
    if (atexit(sk_tcp_shutdown)) {
        sk_tcp_shutdown();
        return false;
    }
    return true;
}

// vacant is a one-based free list. An old copy never identifies a new
// connection, even if both its OS descriptor and slot have been recycled.
static bool sk_tcp_keep(sk_tcp_fd fd, bool listener, sk_tcp_Token *token) {
    sk_tcp_registry *r = &sk_tcp_state;
    if (r->serial == INT64_MAX) return false;
    size_t slot;
    if (r->vacant) {
        slot = r->vacant - 1;
        r->vacant = r->entries[slot].next;
    } else {
        if (r->used == r->capacity) {
            // Grow by half. One-based links reserve zero for the end of a list.
            size_t n = r->capacity ? r->capacity + r->capacity / 2 : 8;
            if (n > UINT32_MAX) n = UINT32_MAX;
            if (n <= r->capacity || n > SIZE_MAX / sizeof(sk_tcp_entry)) return false;
            sk_tcp_entry *p = realloc(r->entries, n * sizeof(*p));
            if (!p) return false;
            r->entries = p;
            r->capacity = n;
        }
        slot = r->used++;
    }
    sk_tcp_entry entry = {0};
    entry.fd = fd;
    entry.id = ++r->serial;
    entry.listener = listener;
    r->entries[slot] = entry;
    token->sk_f_slot = (int64_t)slot;
    token->sk_f_id = entry.id;
    return true;
}

static sk_tcp_entry *sk_tcp_find(sk_tcp_Token token, bool listener) {
    if (token.sk_f_id <= 0 || (uint64_t)token.sk_f_slot >= sk_tcp_state.used) return NULL;
    sk_tcp_entry *e = &sk_tcp_state.entries[token.sk_f_slot];
    return e->id == token.sk_f_id && e->listener == listener ? e : NULL;
}

static sk_tcp_Status sk_tcp_status(sk_string message) {
    sk_tcp_Status status = {!message.length, message};
    return status;
}

static sk_tcp_Status sk_tcp_remove(sk_tcp_Token token, bool listener) {
    sk_tcp_entry *e = sk_tcp_find(token, listener);
    if (!e) return sk_tcp_status(listener ? SK_LITERAL("closed listener") : SK_LITERAL("closed stream"));
#ifdef SK_TCP_SELECTOR
    if (e->selector) sk_selector_detach(e);
#endif
    e->id = 0;
    e->next = sk_tcp_state.vacant;
    sk_tcp_state.vacant = (uint32_t)token.sk_f_slot + 1;
    return sk_tcp_status(sk_tcp_drop(e->fd) ? SK_LITERAL("cannot close socket") : SK_LITERAL(""));
}
static sk_tcp_Status sk_tcp_stop(sk_tcp_Listener server) { return sk_tcp_remove(server.sk_f_token, true); }
static sk_tcp_Status sk_tcp_close(sk_tcp_Stream stream) { return sk_tcp_remove(stream.sk_f_token, false); }

static sk_tcp_Status sk_tcp_shutdown_write(sk_tcp_Stream stream) {
    sk_tcp_entry *e = sk_tcp_find(stream.sk_f_token, false);
    if (!e) return sk_tcp_status(SK_LITERAL("closed stream"));
    if (!e->shut && shutdown(e->fd, SK_TCP_SHUT)) return sk_tcp_status(SK_LITERAL("cannot shut down write"));
    e->shut = true;
#ifdef SK_TCP_SELECTOR
    if (e->selector && (e->interests & SK_TCP_WRITE) && !sk_selector_finish_write(e))
        return sk_tcp_status(SK_LITERAL("write side shut down but watch removed"));
#endif
    return sk_tcp_status(SK_LITERAL(""));
}
static sk_tcp_Status sk_tcp_no_delay(sk_tcp_Stream stream, bool enabled) {
    sk_tcp_entry *e = sk_tcp_find(stream.sk_f_token, false);
    if (!e) return sk_tcp_status(SK_LITERAL("closed stream"));
    int flag = enabled;
    if (setsockopt(e->fd, IPPROTO_TCP, TCP_NODELAY, (const char *)&flag, sizeof(flag)))
        return sk_tcp_status(SK_LITERAL("cannot set TCP_NODELAY"));
    return sk_tcp_status(SK_LITERAL(""));
}

// A finite timeout uses a single monotonic deadline across fragments and
// interruptions. Only the explicit forever() value may wait indefinitely.
static bool sk_tcp_valid_ms(int64_t ms) { return (ms >= 0 && ms <= INT_MAX) || ms == INT64_MAX; }
static int64_t sk_tcp_deadline(int64_t ms) {
    return !ms || ms == INT64_MAX ? ms : sk_time_monotonic_ms() + ms;
}
static bool sk_tcp_pending(int64_t deadline) {
    return deadline == INT64_MAX || (deadline && sk_time_monotonic_ms() < deadline);
}

// Handles never leave their owning thread. The entry is shared by every
// alias, so switching back to a zero/finite deadline is safe even after a
// different alias performed an indefinite read. Listeners stay nonblocking.
static bool sk_tcp_io_mode(sk_tcp_entry *e, int64_t ms) {
    bool blocking = ms == INT64_MAX;
#ifdef SK_TCP_SELECTOR
    // Active watches require a nonblocking descriptor. An unlimited I/O
    // operation can still wait indefinitely via sk_tcp_ready.
    if (e->selector) blocking = false;
#endif
    if (blocking == e->blocking) return true;
#ifdef _WIN32
    u_long mode = blocking ? 0 : 1;
    if (ioctlsocket(e->fd, FIONBIO, &mode)) return false;
#else
    int flags = fcntl(e->fd, F_GETFL);
    if (flags < 0 || fcntl(e->fd, F_SETFL, blocking ? flags & ~O_NONBLOCK : flags | O_NONBLOCK)) return false;
#endif
    e->blocking = blocking;
    return true;
}
static int sk_tcp_poll(sk_tcp_pollfd *fds, int count, int64_t deadline) {
    for (;;) {
        int64_t ms = -1;
        if (deadline != INT64_MAX) {
            ms = deadline ? deadline - sk_time_monotonic_ms() : 0;
            if (ms < 0) ms = 0;
        }
#ifdef _WIN32
        int result = WSAPoll(fds, (ULONG)count, (int)ms);
#else
        int result = poll(fds, (nfds_t)count, (int)ms);
#endif
        if (result >= 0) return result;
        if (!sk_tcp_interrupted()) return -1;
        if (!ms) return 0;
    }
}
static int sk_tcp_ready(sk_tcp_fd fd, bool writing, int64_t deadline) {
    sk_tcp_pollfd p = {fd, (short)(writing ? SK_TCP_WRITE : SK_TCP_READ), 0};
    return sk_tcp_poll(&p, 1, deadline);
}

// Accept only numeric endpoints for timed operations. DNS is explicit and
// never consumes an unknown part of a connect deadline. Scoped IPv6 uses a
// decimal interface index, also preserved for resolved and accepted peers.
typedef union {
    struct sockaddr raw;
    struct sockaddr_in v4;
    struct sockaddr_in6 v6;
} sk_tcp_address;

static sk_tcp_addrlen sk_tcp_parse(sk_string address, int64_t port, sk_tcp_address *addr) {
    char text[64];
    if (!address.length || address.length >= sizeof(text) || memchr(address.data, 0, address.length)) return 0;
    memcpy(text, address.data, address.length);
    text[address.length] = 0;
    memset(addr, 0, sizeof(*addr));
    if (inet_pton(AF_INET, text, &addr->v4.sin_addr) == 1) {
        addr->v4.sin_family = AF_INET;
        addr->v4.sin_port = htons((unsigned short)port);
        return sizeof(addr->v4);
    }
    char *suffix = strchr(text, '%');
    uint32_t scope = 0;
    if (suffix) {
        *suffix++ = 0;
        if (!*suffix) return 0;
        for (; *suffix; ++suffix) {
            if (*suffix < '0' || *suffix > '9') return 0;
            unsigned digit = (unsigned)(*suffix - '0');
            if (scope > (UINT32_MAX - digit) / 10) return 0;
            scope = scope * 10 + digit;
        }
    }
    if (inet_pton(AF_INET6, text, &addr->v6.sin6_addr) != 1) return 0;
    addr->v6.sin6_family = AF_INET6;
    addr->v6.sin6_port = htons((unsigned short)port);
    addr->v6.sin6_scope_id = scope;
    return sizeof(addr->v6);
}

static int64_t sk_tcp_port(const sk_tcp_address *addr) {
    return ntohs(addr->raw.sa_family == AF_INET ? addr->v4.sin_port : addr->v6.sin6_port);
}
static sk_string sk_tcp_format(const struct sockaddr *addr) {
    char text[64];
    uint32_t scope = 0;
    const void *src;
    if (addr->sa_family == AF_INET) src = &((const struct sockaddr_in *)addr)->sin_addr;
    else if (addr->sa_family == AF_INET6) {
        const struct sockaddr_in6 *v6 = (const struct sockaddr_in6 *)addr;
        src = &v6->sin6_addr;
        scope = v6->sin6_scope_id;
    } else return SK_LITERAL("");
    if (!inet_ntop(addr->sa_family, src, text, sizeof(text))) return SK_LITERAL("");
    if (scope) {
        size_t n = strlen(text);
        int len = snprintf(text + n, sizeof(text) - n, "%%%lu", (unsigned long)scope);
        if (len < 0 || (size_t)len >= sizeof(text) - n) return SK_LITERAL("");
    }
    // Many accepts produce short immutable addresses in quick succession.
    // The current heap owns the page, so no socket retains a managed pointer.
    return sk_small_copy(sk_view(text, strlen(text)), 256);
}

static sk_tcp_Addresses sk_tcp_resolve(sk_string host) {
    sk_tcp_Addresses out = {0};
    out.sk_f_values = sk_array_allocate(sizeof(sk_string), sk_trace_string, 0);
    out.sk_f_error = SK_LITERAL("invalid host");
    char name[256];
    if (!host.length || host.length >= sizeof(name) || memchr(host.data, 0, host.length)) return out;
    memcpy(name, host.data, host.length);
    name[host.length] = 0;
    out.sk_f_error = SK_LITERAL("cannot initialize TCP");
    if (!sk_tcp_init()) return out;
    out.sk_f_error = SK_LITERAL("cannot resolve host");
    struct addrinfo hints = {0}, *items = NULL;
    hints.ai_family = AF_UNSPEC;
    hints.ai_socktype = SOCK_STREAM;
    hints.ai_protocol = IPPROTO_TCP;
    if (getaddrinfo(name, NULL, &hints, &items)) return out;
    for (struct addrinfo *it = items; it; it = it->ai_next) {
        sk_string addr = sk_tcp_format(it->ai_addr);
        if (!addr.length) continue;
        bool known = false;
        for (size_t i = 0; i < out.sk_f_values->length; ++i) {
            sk_string old;
            sk_array_get(out.sk_f_values, (int64_t)i, &old, sizeof(old));
            if (sk_equal(addr, old)) { known = true; break; }
        }
        if (!known) sk_array_push(out.sk_f_values, &addr, sizeof(addr));
    }
    if (items) freeaddrinfo(items);
    if (out.sk_f_values->length) {
        out.sk_f_ok = true;
        out.sk_f_error = SK_LITERAL("");
    }
    return out;
}

static sk_tcp_ListenResult sk_tcp_listen(sk_string address, int64_t port) {
    sk_tcp_ListenResult out = {0};
    out.sk_f_error = SK_LITERAL("invalid listener port");
    if (port < 0 || port > 65535) return out;
    out.sk_f_error = SK_LITERAL("cannot initialize TCP");
    if (!sk_tcp_init()) return out;
    sk_tcp_address addr;
    sk_tcp_addrlen size = sk_tcp_parse(address, port, &addr);
    out.sk_f_error = SK_LITERAL("expected a numeric IP address");
    if (!size) return out;
    sk_tcp_fd fd = socket(addr.raw.sa_family, SOCK_STREAM, IPPROTO_TCP);
    out.sk_f_error = SK_LITERAL("cannot open listener");
    if (fd == SK_TCP_NONE) return out;
    int yes = 1;
#ifdef _WIN32
    int option = SO_EXCLUSIVEADDRUSE;
#else
    int option = SO_REUSEADDR;
#endif
    out.sk_f_error = SK_LITERAL("cannot listen on TCP address");
    if (!sk_tcp_nonblock(fd) || setsockopt(fd, SOL_SOCKET, option, (const char *)&yes, sizeof(yes)) ||
        (addr.raw.sa_family == AF_INET6 && setsockopt(fd, IPPROTO_IPV6, IPV6_V6ONLY, (const char *)&yes, sizeof(yes))) ||
        bind(fd, &addr.raw, size) || listen(fd, SOMAXCONN) || getsockname(fd, &addr.raw, &size) ||
        !sk_tcp_keep(fd, true, &out.sk_f_value.sk_f_token)) {
        sk_tcp_drop(fd);
        return out;
    }
    out.sk_f_ok = true;
    out.sk_f_port = sk_tcp_port(&addr);
    out.sk_f_error = SK_LITERAL("");
    return out;
}

static sk_tcp_Connection sk_tcp_connected(sk_tcp_fd fd, const sk_tcp_address *addr) {
    sk_tcp_Connection out = {0};
    out.sk_f_address = sk_tcp_format(&addr->raw);
    if (!out.sk_f_address.length || !sk_tcp_keep(fd, false, &out.sk_f_value.sk_f_token)) {
        sk_tcp_drop(fd);
        out.sk_f_error = SK_LITERAL("cannot register TCP connection");
        return out;
    }
    out.sk_f_ok = true;
    out.sk_f_port = sk_tcp_port(addr);
    out.sk_f_error = SK_LITERAL("");
    return out;
}

static sk_tcp_Connection sk_tcp_connect(sk_string address, int64_t port, int64_t ms) {
    sk_tcp_Connection out = {0};
    out.sk_f_address = SK_LITERAL("");
    out.sk_f_error = SK_LITERAL("invalid timeout");
    if (!sk_tcp_valid_ms(ms)) return out;
    out.sk_f_error = SK_LITERAL("invalid TCP port");
    if (port < 1 || port > 65535) return out;
    out.sk_f_error = SK_LITERAL("cannot initialize TCP");
    if (!sk_tcp_init()) return out;
    sk_tcp_address addr;
    sk_tcp_addrlen size = sk_tcp_parse(address, port, &addr);
    out.sk_f_error = SK_LITERAL("expected a numeric IP address");
    if (!size) return out;
    int64_t deadline = sk_tcp_deadline(ms);
    sk_tcp_fd fd = socket(addr.raw.sa_family, SOCK_STREAM, IPPROTO_TCP);
    out.sk_f_error = SK_LITERAL("cannot open TCP socket");
    if (fd == SK_TCP_NONE) return out;
    if (sk_tcp_nonblock(fd)) {
        out.sk_f_error = SK_LITERAL("cannot connect");
        if (!connect(fd, &addr.raw, size)) return sk_tcp_connected(fd, &addr);
        if (sk_tcp_connecting()) {
            int ready = sk_tcp_ready(fd, true, deadline);
            // A refused connection can also signal readiness. SO_ERROR is
            // authoritative, including when the peer fails asynchronously.
            int error = 0;
            sk_tcp_addrlen length = sizeof(error);
            if (ready >= 0 && !getsockopt(fd, SOL_SOCKET, SO_ERROR, (char *)&error, &length) && !error) {
                if (ready) return sk_tcp_connected(fd, &addr);
                out.sk_f_timeout = true;
                out.sk_f_error = SK_LITERAL("connect timeout");
            }
        }
    }
    sk_tcp_drop(fd);
    return out;
}

// The caller owns the returned descriptor. Pool workers borrow the native
// listener only while holding their admission lock. No registry crosses it.
static sk_tcp_fd sk_tcp_accept_fd(sk_tcp_fd listener, sk_tcp_address *addr, int64_t ms, bool *expired) {
    int64_t deadline = sk_tcp_deadline(ms);
    *expired = false;
    for (;;) {
        sk_tcp_addrlen size = sizeof(*addr);
        sk_tcp_fd fd = accept(listener, &addr->raw, &size);
#if defined(_WIN32) && defined(SK_TCP_SELECTOR)
        // A socket accepted from a selected listener inherits its event.
        if (fd != SK_TCP_NONE && WSAEventSelect(fd, NULL, 0)) {
            sk_tcp_drop(fd);
            return SK_TCP_NONE;
        }
#endif
        if (fd != SK_TCP_NONE || !sk_tcp_again()) return fd;
        int ready = sk_tcp_pending(deadline) ? sk_tcp_ready(listener, false, deadline) : 0;
        if (ready <= 0) {
            *expired = !ready;
            return SK_TCP_NONE;
        }
    }
}

static sk_tcp_Connection sk_tcp_accept(sk_tcp_Listener listener, int64_t ms) {
    sk_tcp_Connection out = {0};
    out.sk_f_address = SK_LITERAL("");
    out.sk_f_error = SK_LITERAL("invalid timeout");
    if (!sk_tcp_valid_ms(ms)) return out;
    sk_tcp_entry *e = sk_tcp_find(listener.sk_f_token, true);
    out.sk_f_error = SK_LITERAL("closed listener");
    if (!e) return out;
    sk_tcp_address addr;
    sk_tcp_fd fd = sk_tcp_accept_fd(e->fd, &addr, ms, &out.sk_f_timeout);
    if (fd != SK_TCP_NONE) {
        if (sk_tcp_nonblock(fd)) return sk_tcp_connected(fd, &addr);
        sk_tcp_drop(fd);
    }
    out.sk_f_error = out.sk_f_timeout ? SK_LITERAL("accept timeout") : SK_LITERAL("cannot accept TCP connection");
    return out;
}

// The free tail of a string page is private until its cursor advances.
// No collection or user code runs between recv and publication. Each tiny
// packet gets an immutable slice, including one trailing byte for C callers.
#define SK_TCP_SMALL 1024
#define SK_TCP_WINDOW 65536
#define SK_TCP_MAX_READ (16 * 1024 * 1024)
// Keep at most one unpublished receive buffer per thread. Small packets
// share a GC page. Larger results transfer the backing store to the GC.
// A failed or empty read cannot pin one window per idle connection.
static sk_buffer *sk_tcp_take_window(size_t capacity) {
    sk_tcp_registry *r = &sk_tcp_state;
    sk_buffer *buffer = r->spare;
    if (!buffer || capacity != r->spare_capacity) return sk_resize_buffer(NULL, capacity);
    r->spare = NULL;
    return buffer;
}
static void sk_tcp_save_window(sk_buffer *buffer, size_t capacity) {
    sk_tcp_registry *r = &sk_tcp_state;
    if (buffer && capacity <= SK_TCP_WINDOW && (!r->spare || capacity >= r->spare_capacity)) {
        free(r->spare);
        r->spare = buffer;
        r->spare_capacity = capacity;
    } else free(buffer);
}

// A receive window is immutable up to end. Only the owner thread may add
// more bytes there and only while the caller still holds the latest suffix.
// Old views, including views shared with another worker, never change.
#define SK_TCP_RUN_MAX ((size_t)1048580)
static bool sk_tcp_recycle(sk_header *h) {
    if (!sk_tcp_state.active || h->bytes > sizeof(sk_text_run) + SK_TCP_RUN_MAX) return false;
    size_t index = h->bytes > sizeof(sk_text_run) + SK_TCP_WINDOW;
    sk_text_run **slot = &sk_tcp_state.windows[index];
    if (*slot && (*slot)->header.bytes >= h->bytes) return false;
    free(*slot);
    *slot = (sk_text_run *)h;
    return true;
}

static sk_text_run *sk_tcp_window(size_t capacity, bool large) {
    size_t index = capacity > SK_TCP_WINDOW;
    if (large && sk_tcp_state.windows[1]) index = 1;
    sk_text_run **slot = &sk_tcp_state.windows[index];
    if (*slot && (*slot)->header.bytes >= sizeof(sk_text_run) + capacity) {
        sk_text_run *p = *slot;
        *slot = NULL;
        return p;
    }
    sk_text_run *p = malloc(sizeof(*p) + capacity);
    if (p) p->header.bytes = sizeof(*p) + capacity;
    return p;
}

static sk_tcp_Chunk sk_tcp_read_more(sk_tcp_Stream stream, sk_string prefix, int64_t limit, int64_t ms) {
    sk_tcp_Chunk result = {false, prefix, false, false, SK_LITERAL("invalid timeout")};
    if (!sk_tcp_valid_ms(ms)) return result;
    result.sk_f_error = SK_LITERAL("invalid read size");
    if (limit < 1 || limit > SK_TCP_MAX_READ || prefix.length > (size_t)INT64_MAX - (size_t)limit ||
            prefix.length > SIZE_MAX - sizeof(sk_text_run) - (size_t)limit) return result;
    sk_tcp_entry *e = sk_tcp_find(stream.sk_f_token, false);
    result.sk_f_error = SK_LITERAL("closed stream");
    if (!e) return result;
    if (!sk_tcp_io_mode(e, ms)) { result.sk_f_error = SK_LITERAL("cannot set TCP mode"); return result; }
    int64_t deadline = sk_tcp_deadline(ms);
    // A short stream starts with a quarter window. Large packets promote
    // the connection once. A partial payload can always grow immediately.
    size_t window = !e->wide && !prefix.length ? SK_TCP_WINDOW / 4 : SK_TCP_WINDOW;
    sk_text_run *p = NULL;
    if (prefix.owner && prefix.owner->kind == SK_TCP_RUN) {
        sk_text_run *old = (sk_text_run *)prefix.owner;
#ifdef SK_PARALLEL
        if (old->header.worker_owned == sk_in_worker)
#endif
        {
            if (prefix.data + prefix.length == old->data + old->end &&
                    old->end < old->header.bytes - sizeof(*old)) p = old;
        }
    }
    // Coalesced reads from many sockets often occupy only a fraction of a
    // window. Append unrelated packets behind the published ranges. A
    // saved prefix can grow here only if it still ends at the new cursor.
    // Never hold a reference across collections or across a heap switch.
    if (!p && !prefix.length && sk_gc.tcp_page) {
        sk_text_run *page = (sk_text_run *)sk_gc.tcp_page;
        size_t available = page->header.bytes - sizeof(*page) - page->end;
        if (available >= window / 4) p = page;
    }
    bool fresh = !p;
    if (fresh) {
        size_t total = prefix.length + (size_t)limit;
        size_t want = window;
        if (prefix.length > SK_TCP_WINDOW / 4) {
            // Keep at most a bounded multiple of already received data.
            want = prefix.length <= (SIZE_MAX - 4) / 4 ? 4 * prefix.length + 4 : total;
            if (want < SK_TCP_WINDOW) want = SK_TCP_WINDOW;
        }
        // limit bounds one recv, not the whole stream. Reserve room for
        // small future appends as well, otherwise one-byte reads would
        // copy the entire growing prefix on each call. Keep the reserve
        // below one prefix and at most one maximum read.
        if (want > total) want = total;
        if (prefix.length >= SK_TCP_SMALL) {
            size_t grow = prefix.length < SK_TCP_MAX_READ ? prefix.length : SK_TCP_MAX_READ;
            if (grow > (size_t)INT64_MAX - prefix.length) grow = (size_t)INT64_MAX - prefix.length;
            if (grow > SIZE_MAX - sizeof(sk_text_run) - prefix.length)
                grow = SIZE_MAX - sizeof(sk_text_run) - prefix.length;
            if (want < prefix.length + grow) want = prefix.length + grow;
        }
        if (want > SK_TCP_RUN_MAX && prefix.length < SK_TCP_RUN_MAX) want = SK_TCP_RUN_MAX;
        p = sk_tcp_window(want, total > SK_TCP_WINDOW);
        if (!p) { result.sk_f_error = SK_LITERAL("cannot allocate receive buffer"); return result; }
        p->begin = 0;
        p->end = prefix.length;
    }
    size_t room = p->header.bytes - sizeof(*p) - p->end;
    int count = (int)(room > (size_t)limit ? (size_t)limit : room);
    for (;;) {
        int n = (int)recv(e->fd, p->data + p->end, count, 0);
        if (n > 0) {
            size_t total = prefix.length + (size_t)n;
            if (total >= window * 3 / 4) e->wide = true;
            result.sk_f_ok = true;
            result.sk_f_error = SK_LITERAL("");
            if (fresh && prefix.length) memcpy(p->data, prefix.data, prefix.length);
            p->end += (size_t)n;
            sk_string value = sk_view(p->data + p->end - total, total);
            if (fresh && total <= SK_TCP_SMALL) {
                result.sk_f_value = sk_small_copy(value, 4096);
                break;
            }
            if (fresh) {
                sk_track(&p->header, SK_TCP_RUN, p->header.bytes);
                // Reuse the previous window on the next turn of a small
                // streaming heap. Leave large live graphs on the GC schedule.
                if (p->header.bytes == sizeof(*p) + window && !prefix.length &&
                        p->end <= window / 2) {
                    sk_gc.tcp_page = &p->header;
                } else if (p->header.bytes >= window && sk_gc.live / 3 < p->header.bytes &&
                           sk_gc.limit > p->header.bytes) sk_gc.limit = p->header.bytes;
            }
            if (sk_gc.tcp_page == &p->header && p->end > (p->header.bytes - sizeof(*p)) * 3 / 4) {
                // A full page in a short-lived stream can be recycled as
                // soon as its last slice dies. Do not rescan large heaps.
                sk_gc.tcp_page = NULL;
                if (sk_gc.live / 3 < p->header.bytes && sk_gc.limit > p->header.bytes)
                    sk_gc.limit = p->header.bytes;
            }
            value.owner = &p->header;
            result.sk_f_value = value;
            return result;
        }
        if (!n) {
            result.sk_f_ok = result.sk_f_done = true;
            result.sk_f_error = SK_LITERAL("");
            break;
        }
        int ready = -1;
        if (sk_tcp_again())
            ready = sk_tcp_pending(deadline) ? sk_tcp_ready(e->fd, false, deadline) : 0;
        if (ready > 0) continue;
        result.sk_f_timeout = ready == 0;
        result.sk_f_error = ready == 0 ? SK_LITERAL("read timeout") : SK_LITERAL("TCP read failed");
        break;
    }
    if (fresh && !sk_tcp_recycle(&p->header)) free(p);
    return result;
}

// Shared loop for owned and caller-provided buffers. There is no GC safe
// point or array resize while a pointer into an array is borrowed here.
static sk_tcp_ReadResult sk_tcp_receive(sk_tcp_Stream stream, int64_t count, int64_t ms, bool exact,
                                        sk_array *dest, int64_t offset, sk_string *value) {
    sk_tcp_ReadResult out = {0};
    out.sk_f_error = SK_LITERAL("invalid timeout");
    if (!sk_tcp_valid_ms(ms)) return out;
    out.sk_f_error = SK_LITERAL("invalid read size");
    if (count < (exact ? 0 : 1) || count > SK_TCP_MAX_READ) return out;
    out.sk_f_error = SK_LITERAL("read range outside array");
    if (dest && !sk_array_range(dest, offset, count)) return out;
    sk_tcp_entry *e = sk_tcp_find(stream.sk_f_token, false);
    out.sk_f_error = SK_LITERAL("closed stream");
    if (!e) return out;
    if (!sk_tcp_io_mode(e, ms)) { out.sk_f_error = SK_LITERAL("cannot set TCP mode"); return out; }
    int64_t deadline = sk_tcp_deadline(ms);
    int used = 0, capacity = dest ? (int)count : (int)sk_min(count, SK_TCP_WINDOW);
    char packet[SK_TCP_SMALL];
    sk_buffer *buffer = !dest && capacity > SK_TCP_SMALL ? sk_tcp_take_window((size_t)capacity) : NULL;
    if (!dest && capacity > SK_TCP_SMALL && !buffer) {
        out.sk_f_error = SK_LITERAL("cannot allocate receive buffer");
        return out;
    }
    char *data = dest && count ? (char *)dest->data + (size_t)offset : (buffer ? buffer->data : packet);
    out.sk_f_error = SK_LITERAL("");
    while (used < count) {
        if (used == capacity) {
            int next = (int)sk_min(count, 2 * capacity);
            sk_buffer *grown = sk_resize_buffer(buffer, (size_t)next);
            if (!grown) { out.sk_f_error = SK_LITERAL("cannot grow receive buffer"); break; }
            buffer = grown;
            data = buffer->data;
            capacity = next;
        }
        int n = (int)recv(e->fd, data + used, capacity - used, 0);
        if (n > 0) {
            used += n;
            if (!exact || used == count) break;
            if (!deadline || sk_tcp_pending(deadline)) continue;
        } else if (!n) {
            out.sk_f_done = true;
            if (exact) out.sk_f_error = SK_LITERAL("unexpected end of TCP stream");
            break;
        } else {
            int ready = -1;
            if (sk_tcp_again())
                ready = sk_tcp_pending(deadline) ? sk_tcp_ready(e->fd, false, deadline) : 0;
            if (ready > 0) continue;
            if (ready < 0) { out.sk_f_error = SK_LITERAL("TCP read failed"); break; }
        }
        out.sk_f_timeout = true;
        out.sk_f_error = SK_LITERAL("read timeout");
        break;
    }
    out.sk_f_count = used;
    out.sk_f_ok = !out.sk_f_error.length;
    if (dest) return out;
    if (used <= SK_TCP_SMALL) {
        if (used) *value = sk_small_copy(sk_view(data, (size_t)used), 4096);
        if (buffer) sk_tcp_save_window(buffer, (size_t)capacity);
    } else {
        if (capacity - used >= 4096 && used <= capacity / 2) {
            sk_buffer *smaller = sk_resize_buffer(buffer, (size_t)used);
            if (smaller) { buffer = smaller; capacity = used; }
        }
        *value = sk_publish(buffer, (size_t)used, (size_t)capacity);
    }
    return out;
}
static sk_tcp_Chunk sk_tcp_owned(sk_tcp_Stream stream, int64_t count, int64_t ms, bool exact) {
    sk_string data = SK_LITERAL("");
    sk_tcp_ReadResult r = sk_tcp_receive(stream, count, ms, exact, NULL, 0, &data);
    sk_tcp_Chunk out = {r.sk_f_ok, data, r.sk_f_done, r.sk_f_timeout, r.sk_f_error};
    return out;
}
static sk_tcp_Chunk sk_tcp_read(sk_tcp_Stream stream, int64_t limit, int64_t ms) {
    return sk_tcp_owned(stream, limit, ms, false);
}
static sk_tcp_Chunk sk_tcp_read_exact(sk_tcp_Stream stream, int64_t count, int64_t ms) {
    return sk_tcp_owned(stream, count, ms, true);
}
static sk_tcp_ReadResult sk_tcp_read_into(sk_tcp_Stream stream, sk_array *dest, int64_t offset,
                                         int64_t limit, int64_t ms) {
    return sk_tcp_receive(stream, limit, ms, false, dest, offset, NULL);
}
static sk_tcp_ReadResult sk_tcp_read_exact_into(sk_tcp_Stream stream, sk_array *dest, int64_t offset,
                                               int64_t count, int64_t ms) {
    return sk_tcp_receive(stream, count, ms, true, dest, offset, NULL);
}

static sk_tcp_WriteResult sk_tcp_write(sk_tcp_Stream stream, sk_string data, int64_t ms) {
    sk_tcp_WriteResult out = {0};
    out.sk_f_error = SK_LITERAL("invalid timeout");
    if (!sk_tcp_valid_ms(ms)) return out;
    sk_tcp_entry *e = sk_tcp_find(stream.sk_f_token, false);
    out.sk_f_error = SK_LITERAL("closed stream");
    if (!e) return out;
    out.sk_f_error = SK_LITERAL("write side shut down");
    if (e->shut) return out;
    if (!sk_tcp_io_mode(e, ms)) { out.sk_f_error = SK_LITERAL("cannot set TCP mode"); return out; }
    int64_t deadline = sk_tcp_deadline(ms);
    size_t left = data.length;
    while (left) {
        const char *src = data.data + out.sk_f_written;
        int chunk = left > 1048576 ? 1048576 : (int)left;
#ifdef _WIN32
        int n = send(e->fd, src, chunk, 0);
#else
        int n = (int)send(e->fd, src, (size_t)chunk, MSG_NOSIGNAL);
#endif
        if (n > 0) {
            out.sk_f_written += n;
            left -= (size_t)n;
            if (!left || !deadline || sk_tcp_pending(deadline)) continue;
        } else {
            int ready = -1;
            if (n < 0 && sk_tcp_again())
                ready = sk_tcp_pending(deadline) ? sk_tcp_ready(e->fd, true, deadline) : 0;
            if (ready > 0) continue;
            if (ready < 0) { out.sk_f_error = SK_LITERAL("TCP write failed"); return out; }
        }
        out.sk_f_timeout = true;
        out.sk_f_error = SK_LITERAL("write timeout");
        return out;
    }
    out.sk_f_ok = true;
    out.sk_f_error = SK_LITERAL("");
    return out;
}

// Sending hundreds of tiny ranges as many 16-vector writes costs more
// than one bounded linear copy. A failed optional allocation only selects
// the normal scatter/gather path. No pointer to the scratch area escapes.
static unsigned char *sk_tcp_gather(const sk_array *parts, size_t index, size_t offset, size_t size) {
    sk_tcp_registry *r = &sk_tcp_state;
    if (size > r->gather_capacity) {
        size_t capacity = 4096;
        while (capacity < size) capacity *= 2;
        unsigned char *larger = realloc(r->gather, capacity);
        if (!larger) return NULL;
        r->gather = larger;
        r->gather_capacity = capacity;
    }
    unsigned char *next = r->gather;
    for (; index < parts->length; ++index) {
        sk_string part;
        sk_array_get(parts, (int64_t)index, &part, sizeof(part));
        if (part.length > offset) {
            memcpy(next, part.data + offset, part.length - offset);
            next += part.length - offset;
        }
        offset = 0;
    }
    return r->gather;
}

// Scatter/gather buffers are borrowed only for the duration of a synchronous
// system call. No GC safe point can move a range while the OS sees it. Keep
// each batch within POSIX's guaranteed vector count and WinSock's byte limit.
static sk_tcp_WriteResult sk_tcp_writev(sk_tcp_Stream stream, const sk_array *parts,
                                        int64_t offset, int64_t ms) {
    sk_tcp_WriteResult out = {0};
    out.sk_f_error = SK_LITERAL("invalid timeout");
    if (!sk_tcp_valid_ms(ms)) return out;
    sk_tcp_entry *e = sk_tcp_find(stream.sk_f_token, false);
    out.sk_f_error = SK_LITERAL("closed stream");
    if (!e) return out;
    out.sk_f_error = SK_LITERAL("write side shut down");
    if (e->shut) return out;
    if (!sk_tcp_io_mode(e, ms)) { out.sk_f_error = SK_LITERAL("cannot set TCP mode"); return out; }
    int64_t deadline = sk_tcp_deadline(ms);
    out.sk_f_error = SK_LITERAL("invalid write offset");
    if (offset < 0) return out;
    size_t index = 0, skip = 0;
    int64_t total = 0;
    for (size_t i = 0; i < parts->length; ++i) {
        sk_string part;
        sk_array_get(parts, (int64_t)i, &part, sizeof(part));
        if (part.length > (uint64_t)(INT64_MAX - total)) {
            out.sk_f_error = SK_LITERAL("write size out of range");
            return out;
        }
        total += (int64_t)part.length;
        if (total <= offset) index = i + 1;
        else if (index == i) skip = part.length - (size_t)(total - offset);
    }
    if (offset > total) return out;
    int64_t left = total - offset;
#ifndef SK_TCP_NO_GATHER
    if (left > 0 && left <= 65536 && parts->length - index > 8) {
        unsigned char *data = sk_tcp_gather(parts, index, skip, (size_t)left);
        if (data) {
            if (deadline && deadline != INT64_MAX) ms = sk_max(0, deadline - sk_time_monotonic_ms());
            return sk_tcp_write(stream, sk_view((const char *)data, (size_t)left), ms);
        }
    }
#endif
    out.sk_f_error = SK_LITERAL("");
    while (left) {
#ifdef _WIN32
        WSABUF batch[16];
#else
        struct iovec batch[16];
#endif
        size_t count = 0, available = 1048576;
        for (size_t i = index; i < parts->length && count < 16 && available; ++i) {
            sk_string part;
            sk_array_get(parts, (int64_t)i, &part, sizeof(part));
            size_t at = i == index ? skip : 0;
            size_t bytes = part.length - at;
            if (!bytes) continue;
            if (bytes > available) bytes = available;
#ifdef _WIN32
            batch[count].buf = (CHAR *)(part.data + at);
            batch[count].len = (ULONG)bytes;
#else
            batch[count].iov_base = (void *)(part.data + at);
            batch[count].iov_len = bytes;
#endif
            ++count;
            available -= bytes;
        }
#ifdef _WIN32
        DWORD written = 0;
        int n = WSASend(e->fd, batch, (DWORD)count, &written, 0, NULL, NULL) ? -1 : (int)written;
#else
        struct msghdr msg = {0};
        msg.msg_iov = batch;
        msg.msg_iovlen = count;
        int n = (int)sendmsg(e->fd, &msg, MSG_NOSIGNAL);
#endif
        if (n > 0) {
            out.sk_f_written += n;
            left -= n;
            if (!left) break;
            size_t moved = (size_t)n;
            while (moved) {
                sk_string part;
                sk_array_get(parts, (int64_t)index, &part, sizeof(part));
                size_t bytes = part.length - skip;
                if (moved < bytes) { skip += moved; break; }
                moved -= bytes;
                skip = 0;
                ++index;
            }
            if (!deadline || sk_tcp_pending(deadline)) continue;
        } else {
            int ready = -1;
            if (n < 0 && sk_tcp_again())
                ready = sk_tcp_pending(deadline) ? sk_tcp_ready(e->fd, true, deadline) : 0;
            if (ready > 0) continue;
            if (ready < 0) { out.sk_f_error = SK_LITERAL("TCP write failed"); return out; }
        }
        out.sk_f_timeout = true;
        out.sk_f_error = SK_LITERAL("write timeout");
        return out;
    }
    out.sk_f_ok = true;
    return out;
}

static sk_tcp_WriteResult sk_tcp_write_from(sk_tcp_Stream stream, const sk_array *src, int64_t offset,
                                             int64_t count, int64_t ms) {
    if (!sk_array_range(src, offset, count)) {
        sk_tcp_WriteResult out = {0};
        out.sk_f_error = SK_LITERAL("write range outside array");
        return out;
    }
    sk_string view = count ? sk_view((const char *)src->data + (size_t)offset, (size_t)count) : SK_LITERAL("");
    return sk_tcp_write(stream, view, ms);
}

// Use the live slot's round to detect repeated aliases in one pass. No
// descriptor-indexed bitset and no dependence on the numeric FD range.
static sk_tcp_Events sk_tcp_wait_for(const sk_array *watches, int64_t ms, sk_array *dest) {
    sk_tcp_Events out = {0};
    if (dest) sk_array_clear(dest);
    out.sk_f_items = dest;
    out.sk_f_error = SK_LITERAL("invalid wait arguments");
    sk_tcp_pollfd local[32], *fds = local;
    size_t count = watches->length;
    if (!count || count > INT_MAX || count > SIZE_MAX / sizeof(*fds) || !sk_tcp_valid_ms(ms)) goto finish;
    int64_t deadline = sk_tcp_deadline(ms);
    // A retained scratch table is bounded even after a very large wait.
    if (count > sizeof(local) / sizeof(*local)) {
        sk_tcp_registry *r = &sk_tcp_state;
        if (!r->active) { out.sk_f_error = SK_LITERAL("closed watched socket"); goto finish; }
        if (count <= r->poll_capacity) fds = r->poll_table;
        else if (count <= 4096) {
            size_t capacity = 64;
            while (capacity < count) capacity *= 2;
            fds = realloc(r->poll_table, capacity * sizeof(*fds));
            if (fds) { r->poll_table = fds; r->poll_capacity = capacity; }
        } else fds = malloc(count * sizeof(*fds));
        if (!fds) { out.sk_f_error = SK_LITERAL("cannot allocate poll table"); goto finish; }
    }
    // The per-poll stamp is unrelated to the public socket generation. On
    // wrap, clear every stamp before reusing one, including inactive slots.
    if (!++sk_tcp_state.round) {
        for (size_t i = 0; i < sk_tcp_state.used; ++i) sk_tcp_state.entries[i].watch = 0;
        ++sk_tcp_state.round;
    }
    for (size_t i = 0; i < count; ++i) {
        sk_tcp_Watch w;
        sk_array_get(watches, (int64_t)i, &w, sizeof(w));
        sk_tcp_entry *e = sk_tcp_find(w.sk_f_token, w.sk_f_listener);
        if (!e) { out.sk_f_error = SK_LITERAL("closed watched socket"); goto finish; }
        if (e->watch == sk_tcp_state.round) { out.sk_f_error = SK_LITERAL("duplicate watched socket"); goto finish; }
        if ((!w.sk_f_readable && !w.sk_f_writable) || (w.sk_f_writable && (w.sk_f_listener || e->shut))) {
            out.sk_f_error = SK_LITERAL("invalid watch interests");
            goto finish;
        }
        e->watch = sk_tcp_state.round;
        fds[i].fd = e->fd;
        fds[i].events = (short)((w.sk_f_readable ? SK_TCP_READ : 0) | (w.sk_f_writable ? SK_TCP_WRITE : 0));
        fds[i].revents = 0;
    }
    int n = sk_tcp_poll(fds, (int)count, deadline);
    if (n < 0) { out.sk_f_error = SK_LITERAL("TCP poll failed"); goto finish; }
    out.sk_f_ok = true;
    out.sk_f_error = SK_LITERAL("");
    if (dest) sk_array_reserve(dest, n);
    else out.sk_f_items = sk_array_allocate(sizeof(sk_tcp_Event), NULL, (uint64_t)n);
    size_t used = 0;
    for (size_t i = 0; i < count && used < (size_t)n; ++i) {
        short flags = fds[i].revents;
        if (!flags) continue;
        sk_tcp_Event event = {(int64_t)i, (flags & SK_TCP_READ) != 0, (flags & SK_TCP_WRITE) != 0,
                              (flags & POLLHUP) != 0, (flags & (POLLERR | POLLNVAL)) != 0};
        memcpy(out.sk_f_items->data + used++ * sizeof(event), &event, sizeof(event));
    }
    out.sk_f_items->length = used;
finish:
    if (fds != local && fds != sk_tcp_state.poll_table) free(fds);
    if (!out.sk_f_items) out.sk_f_items = sk_array_allocate(sizeof(sk_tcp_Event), NULL, 0);
    return out;
}
static sk_tcp_Events sk_tcp_wait(const sk_array *watches, int64_t ms) {
    return sk_tcp_wait_for(watches, ms, NULL);
}
static sk_tcp_Status sk_tcp_wait_into(const sk_array *watches, sk_array *dest, int64_t ms) {
    sk_tcp_Events result = sk_tcp_wait_for(watches, ms, dest);
    return sk_tcp_status(result.sk_f_error);
}
