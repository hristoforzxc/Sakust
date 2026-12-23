// Local HTTP/1.x, one request per connection. Only the caller thread may
// operate the listener registry. No managed pointers are stored in it.
#ifdef _WIN32
typedef SOCKET sk_socket;
#define SK_NO_SOCKET INVALID_SOCKET
#define sk_socket_close closesocket
static int64_t sk_server_now(void) { return (int64_t)GetTickCount64(); }
static bool sk_server_nonblock(sk_socket fd) {
    u_long mode = 1;
    return ioctlsocket(fd, FIONBIO, &mode) == 0;
}
static bool sk_server_again(void) {
    int code = WSAGetLastError();
    return code == WSAEINTR || code == WSAEWOULDBLOCK;
}
#else
#include <errno.h>
#include <fcntl.h>
#include <netinet/in.h>
#include <poll.h>
#include <sys/socket.h>
#include <time.h>
#include <unistd.h>
typedef int sk_socket;
#define SK_NO_SOCKET (-1)
#define sk_socket_close close
static int64_t sk_server_now(void) {
    struct timespec ts;
    if (clock_gettime(CLOCK_MONOTONIC, &ts)) sk_runtime_error("monotonic clock unavailable");
    return (int64_t)ts.tv_sec * 1000 + ts.tv_nsec / 1000000;
}
static bool sk_server_nonblock(sk_socket fd) {
    int flags = fcntl(fd, F_GETFL);
    return flags >= 0 && !fcntl(fd, F_SETFL, flags | O_NONBLOCK) && !fcntl(fd, F_SETFD, FD_CLOEXEC);
}
static bool sk_server_again(void) {
    return errno == EINTR || errno == EAGAIN || errno == EWOULDBLOCK;
}
#endif

// Return 1 for readiness, 0 for deadline expiry, -1 for an OS error. All
// retries use the same absolute deadline, including partial reads and writes.
static int sk_server_wait(sk_socket fd, bool writing, int64_t deadline) {
    for (;;) {
        int64_t left = deadline - sk_server_now();
        if (left <= 0) return 0;
#ifdef _WIN32
        WSAPOLLFD p = {fd, (short)(writing ? POLLWRNORM : POLLRDNORM), 0};
        int n = WSAPoll(&p, 1, (int)left);
#else
        struct pollfd p = {fd, (short)(writing ? POLLOUT : POLLIN), 0};
        int n = poll(&p, 1, (int)left);
#endif
        if (n >= 0 || !sk_server_again()) return n;
    }
}

static bool sk_server_write(sk_socket fd, const char *data, size_t n, int64_t deadline) {
    while (n) {
        if (sk_server_wait(fd, true, deadline) <= 0) return false;
        int chunk = n > 65536 ? 65536 : (int)n;
#ifdef _WIN32
        int sent = send(fd, data, chunk, 0);
#else
        int sent = (int)send(fd, data, (size_t)chunk, MSG_NOSIGNAL);
#endif
        if (sent < 0 && sk_server_again()) continue;
        if (sent <= 0) return false;
        data += sent;
        n -= (size_t)sent;
    }
    return true;
}

static int sk_server_read(sk_socket fd, char *data, int room, int64_t deadline) {
    for (;;) {
        int ready = sk_server_wait(fd, false, deadline);
        if (ready <= 0) return ready;
        int n = (int)recv(fd, data, room, 0);
        if (n < 0 && sk_server_again()) continue;
        return n > 0 ? n : -1;
    }
}

typedef struct sk_server_entry {
    struct sk_server_entry *next;
    sk_socket listener, client;
    int64_t id, pending;
    bool head;
} sk_server_entry;

static sk_server_entry *sk_server_all;
static int64_t sk_server_serial;
static bool sk_server_active;

static sk_server_Status sk_server_status(sk_string message) {
    sk_server_Status result = {message.length == 0, message};
    return result;
}

static void sk_server_drop(sk_server_entry *entry) {
    if (entry->client != SK_NO_SOCKET) sk_socket_close(entry->client);
    entry->client = SK_NO_SOCKET;
    entry->pending = 0;
}

static void sk_server_remove(sk_server_entry **link) {
    sk_server_entry *entry = *link;
    *link = entry->next;
    sk_server_drop(entry);
    sk_socket_close(entry->listener);
    free(entry);
}

static void sk_server_shutdown(void) {
    while (sk_server_all) sk_server_remove(&sk_server_all);
#ifdef _WIN32
    WSACleanup();
#endif
}

static bool sk_server_init(void) {
    if (sk_server_active) return true;
#ifdef _WIN32
    WSADATA wsa;
    if (WSAStartup(MAKEWORD(2, 2), &wsa)) return false;
#endif
    if (atexit(sk_server_shutdown)) {
        sk_server_shutdown();
        return false;
    }
    sk_server_active = true;
    return true;
}

static sk_server_Listener sk_server_listen(int64_t port) {
    sk_server_Listener result = {0};
    result.sk_f_error = SK_LITERAL("invalid server port");
    if (port < 0 || port > 65535) return result;
    result.sk_f_error = SK_LITERAL("cannot initialize server socket");
    if (sk_server_serial == INT64_MAX || !sk_server_init()) return result;
    sk_socket fd = socket(AF_INET, SOCK_STREAM, IPPROTO_TCP);
    if (fd == SK_NO_SOCKET) return result;
    struct sockaddr_in addr = {0};
    addr.sin_family = AF_INET;
    addr.sin_port = htons((unsigned short)port);
    addr.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    int yes = 1;
#ifdef _WIN32
    int size = sizeof(addr);
    int option = SO_EXCLUSIVEADDRUSE;
#else
    socklen_t size = sizeof(addr);
    int option = SO_REUSEADDR;
#endif
    result.sk_f_error = SK_LITERAL("cannot listen on loopback port");
    if (!sk_server_nonblock(fd) || setsockopt(fd, SOL_SOCKET, option, (const char *)&yes, sizeof(yes)) ||
        bind(fd, (struct sockaddr *)&addr, sizeof(addr)) || listen(fd, 64) ||
        getsockname(fd, (struct sockaddr *)&addr, &size)) {
        sk_socket_close(fd);
        return result;
    }
    sk_server_entry *entry = calloc(1, sizeof(*entry));
    if (!entry) sk_runtime_error("out of memory");
    entry->listener = fd;
    entry->client = SK_NO_SOCKET;
    entry->id = ++sk_server_serial;
    entry->next = sk_server_all;
    sk_server_all = entry;
    result.sk_f_ok = true;
    result.sk_f_error = SK_LITERAL("");
    result.sk_f_port = ntohs(addr.sin_port);
    result.sk_f_token.sk_f_id = entry->id;
    return result;
}

static sk_server_Status sk_server_close(sk_server_Listener server) {
    sk_server_entry **link = &sk_server_all;
    while (*link && (*link)->id != server.sk_f_token.sk_f_id) link = &(*link)->next;
    if (!*link) return sk_server_status(SK_LITERAL("closed listener"));
    sk_server_remove(link);
    return sk_server_status(SK_LITERAL(""));
}

static sk_server_entry *sk_server_pending(sk_server_Request request) {
    int64_t id = request.sk_f_token.sk_f_id;
    if (id) {
        for (sk_server_entry *e = sk_server_all; e; e = e->next) {
            if (e->pending == id) return e;
        }
    }
    return NULL;
}

static sk_server_Status sk_server_discard(sk_server_Request request) {
    sk_server_entry *e = sk_server_pending(request);
    if (!e) return sk_server_status(SK_LITERAL("no pending response"));
    sk_server_drop(e);
    return sk_server_status(SK_LITERAL(""));
}

static bool sk_server_token_char(char c) {
    return (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') ||
           strchr("!#$%&'*+-.^_`|~", c) != NULL;
}

// Parse a bounded, complete header in place. Copy every published view out
// of the stack buffer. The body can contain any bytes, including NUL.
static int sk_server_parse(sk_server_Request *r, char *head, int end, int limit, int *length) {
    for (int i = 0; i < end; ++i) {
        unsigned char c = (unsigned char)head[i];
        if (c == '\r' && i + 1 < end && head[i+1] == '\n') { ++i; continue; }
        if (c != '\t' && (c < 32 || c > 126)) return 400;
    }
    head[end - 2] = 0; // empty line, not the first byte of the body
    char *line = strstr(head, "\r\n");
    if (!line) return 400;
    *line = 0;
    line += 2;
    char *target = strchr(head, ' ');
    if (!target || target == head) return 400;
    *target++ = 0;
    for (char *p = head; *p; ++p) if (!sk_server_token_char(*p)) return 400;
    char *version = strchr(target, ' ');
    if (!version || *target != '/') return 400;
    *version++ = 0;
    if (strpbrk(target, "\t#")) return 400;
    bool http11 = !strcmp(version, "HTTP/1.1");
    if (!http11 && strcmp(version, "HTTP/1.0")) return 400;
    r->sk_f_method = sk_copy_text(sk_view(head, strlen(head)));
    r->sk_f_target = sk_copy_text(sk_view(target, strlen(target)));
    sk_map *headers = r->sk_f_headers;
    while (*line) {
        char *next = strstr(line, "\r\n");
        if (!next) return 400;
        *next = 0;
        char *colon = strchr(line, ':');
        if (!colon || colon == line) return 400;
        for (char *p = line; p < colon; ++p) {
            if (!sk_server_token_char(*p)) return 400;
            if (*p >= 'A' && *p <= 'Z') *p += 'a' - 'A';
        }
        sk_string key = sk_view(line, (size_t)(colon - line));
        if (sk_map_lookup(headers, &key, NULL, 0)) return 400;
        if (sk_map_len(headers) >= 100) return 431;
        key = sk_copy_text(key);
        sk_string value = sk_copy_text(sk_trim(sk_view(colon + 1, strlen(colon + 1))));
        sk_map_set(headers, &key, &value, sizeof(value));
        line = next + 2;
    }
    sk_string host = SK_LITERAL("host"), transfer = SK_LITERAL("transfer-encoding");
    sk_string expect = SK_LITERAL("expect"), size = SK_LITERAL("content-length"), value;
    bool has_host = sk_map_lookup(headers, &host, &value, sizeof(value));
    if (has_host ? !value.length : http11) return 400;
    if (sk_map_lookup(headers, &transfer, NULL, 0)) return 501;
    if (sk_map_lookup(headers, &expect, NULL, 0)) return 417;
    *length = 0;
    if (sk_map_lookup(headers, &size, &value, sizeof(value))) {
        if (!value.length) return 400;
        for (size_t i = 0; i < value.length; ++i) {
            char c = value.data[i];
            if (c < '0' || c > '9') return 400;
            // 10 * the maximum body limit still fits a signed 32-bit int.
            *length = *length * 10 + (c - '0');
            if (*length > limit) return 413;
        }
    } else if (!strcmp(head, "POST") || !strcmp(head, "PUT") || !strcmp(head, "PATCH")) return 411;
    return 0;
}

static int sk_server_request(sk_socket fd, sk_server_Request *r, int limit, int64_t deadline) {
    char head[16384];
    int used = 0, end = 0;
    while (!end) {
        if (used == sizeof(head)) return 431;
        int n = sk_server_read(fd, head + used, (int)sizeof(head) - used, deadline);
        if (n <= 0) return n == 0 ? 408 : 400;
        for (int i = used; i < used + n; ++i) {
            if (i >= 3 && !memcmp(head + i - 3, "\r\n\r\n", 4)) { end = i + 1; break; }
        }
        used += n;
    }
    int length;
    int status = sk_server_parse(r, head, end, limit, &length);
    if (status || !length) return status;
    sk_buffer *buffer = sk_resize_buffer(NULL, (size_t)length);
    if (!buffer) return 500;
    int have = used - end;
    if (have > length) have = length; // no keep-alive or pipelining
    memcpy(buffer->data, head + end, (size_t)have);
    while (have < length) {
        int n = sk_server_read(fd, buffer->data + have, length - have, deadline);
        if (n <= 0) { free(buffer); return n == 0 ? 408 : 400; }
        have += n;
    }
    r->sk_f_body = sk_publish(buffer, (size_t)length, (size_t)length);
    return 0;
}

// An early rejection can leave part of a header or upload in the receive
// queue. A hard close can reset TCP before the peer sees the HTTP status.
// Half-close first (RFC 9112 section 9.6). Discard only within the same
// reply budget, even if the client never finishes writing.
static void sk_server_reject(sk_socket fd, int status, int64_t deadline) {
    char response[128];
    int n = snprintf(response, sizeof(response),
                     "HTTP/1.1 %d Error\r\nConnection: close\r\nContent-Length: 0\r\n\r\n", status);
    if (n <= 0 || (size_t)n >= sizeof(response) || !sk_server_write(fd, response, (size_t)n, deadline)) return;
#ifdef _WIN32
    if (shutdown(fd, SD_SEND)) return;
#else
    if (shutdown(fd, SHUT_WR)) return;
#endif
    char tail[4096];
    int remaining = 256 * 1024;
    while (remaining > 0) {
        int room = remaining < (int)sizeof(tail) ? remaining : (int)sizeof(tail);
        n = sk_server_read(fd, tail, room, deadline);
        if (n <= 0) break;
        remaining -= n;
    }
}

static sk_server_Request sk_server_empty_request(void) {
    sk_server_Request r = {0};
    r.sk_f_method = r.sk_f_target = r.sk_f_body = SK_LITERAL("");
    r.sk_f_headers = sk_map_make(SK_KEY_STRING, sizeof(sk_string), sk_trace_string);
    r.sk_f_error = SK_LITERAL("");
    return r;
}

static sk_string sk_server_check(sk_server_Listener server, int64_t max_bytes, int64_t timeout_ms,
                                 sk_server_entry **entry) {
    if (max_bytes < 0 || max_bytes > 16777216 || timeout_ms < 1 || timeout_ms > INT_MAX)
        return SK_LITERAL("invalid server limit or timeout");
    sk_server_entry *e = sk_server_all;
    while (e && e->id != server.sk_f_token.sk_f_id) e = e->next;
    if (!e) return SK_LITERAL("closed listener");
    if (e->pending) return SK_LITERAL("request still pending");
    *entry = e;
    return SK_LITERAL("");
}

static int sk_server_accept(sk_socket listener, sk_socket *client, int64_t deadline) {
    for (;;) {
        int ready = sk_server_wait(listener, false, deadline);
        if (ready <= 0) return ready;
        *client = accept(listener, NULL, NULL);
        if (*client != SK_NO_SOCKET) return 1;
        if (!sk_server_again()) return -1;
    }
}

static sk_server_Request sk_server_receive(sk_server_Listener server, int64_t max_bytes, int64_t timeout_ms) {
    sk_server_Request r = sk_server_empty_request();
    sk_server_entry *e;
    r.sk_f_error = sk_server_check(server, max_bytes, timeout_ms, &e);
    if (r.sk_f_error.length) return r;
    r.sk_f_error = SK_LITERAL("cannot accept connection");
    if (sk_server_serial == INT64_MAX) return r;
    int ready = sk_server_accept(e->listener, &e->client, sk_server_now() + timeout_ms);
    if (ready < 0) return r;
    if (!ready) { r.sk_f_idle = true; r.sk_f_error = SK_LITERAL(""); return r; }
    if (!sk_server_nonblock(e->client)) { sk_server_drop(e); return r; }
    // Time waiting for a connection does not consume its read budget.
    int status = sk_server_request(e->client, &r, (int)max_bytes, sk_server_now() + timeout_ms);
    if (status) {
        sk_server_reject(e->client, status, sk_server_now() + sk_min(timeout_ms, 250));
        sk_server_drop(e);
        r.sk_f_status = status;
        r.sk_f_error = sk_concat(SK_LITERAL("request rejected: HTTP "), sk_str_int(status));
        return r;
    }
    e->head = sk_equal(r.sk_f_method, SK_LITERAL("HEAD"));
    e->pending = ++sk_server_serial;
    r.sk_f_token.sk_f_id = e->pending;
    r.sk_f_error = SK_LITERAL("");
    r.sk_f_ok = true;
    return r;
}

// Only an invalid response is known to have written zero bytes. Never send
// a second status line after an I/O failure, which may be a partial write.
typedef enum { SK_REPLY_INVALID, SK_REPLY_FAILED, SK_REPLY_SENT } sk_reply_result;

static sk_reply_result sk_server_send(sk_socket fd, bool head, int64_t status, sk_string media,
                                      sk_string body, int64_t timeout_ms) {
    char header[512];
    int n;
    bool no_content = status == 204 || status == 304;
    if (status < 200 || status > 599 || timeout_ms < 1 || timeout_ms > INT_MAX ||
        (!media.length || media.length > 255 || !sk_trim(media).length) ||
        ((no_content || status == 205) && body.length)) return SK_REPLY_INVALID;
    for (size_t i = 0; i < media.length; ++i) {
        if (media.data[i] < 32 || (unsigned char)media.data[i] > 126) return SK_REPLY_INVALID;
    }
    if (no_content) {
        n = snprintf(header, sizeof(header), "HTTP/1.1 %d \r\nConnection: close\r\n\r\n", (int)status);
    } else {
        n = snprintf(header, sizeof(header), "HTTP/1.1 %d \r\nConnection: close\r\n"
                     "Content-Type: %.*s\r\nContent-Length: %zu\r\n\r\n",
                     (int)status, (int)media.length, media.data, body.length);
    }
    if (n < 0 || (size_t)n >= sizeof(header)) return SK_REPLY_INVALID;
    int64_t deadline = sk_server_now() + timeout_ms;
    if (!sk_server_write(fd, header, (size_t)n, deadline) ||
        (!head && !sk_server_write(fd, body.data, body.length, deadline))) return SK_REPLY_FAILED;
    return SK_REPLY_SENT;
}

static sk_server_Status sk_server_respond(sk_server_Request request, int64_t status, sk_string media,
                                          sk_string body, int64_t timeout_ms) {
    sk_server_entry *e = sk_server_pending(request);
    if (!e) return sk_server_status(SK_LITERAL("no pending response"));
    sk_reply_result sent = sk_server_send(e->client, e->head, status, media, body, timeout_ms);
    sk_server_drop(e);
    if (sent == SK_REPLY_INVALID) return sk_server_status(SK_LITERAL("invalid HTTP response"));
    if (sent == SK_REPLY_FAILED) return sk_server_status(SK_LITERAL("could not send HTTP response"));
    return sk_server_status(SK_LITERAL(""));
}
