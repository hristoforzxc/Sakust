#include "../roundtrip/net.hpp"
#include <array>
#include <cerrno>
#ifndef _WIN32
#include <fcntl.h>
#include <sys/epoll.h>
#endif

static void nonblocking(fd_t fd) {
#ifdef _WIN32
    u_long enable = 1;
    if (ioctlsocket(fd, FIONBIO, &enable)) fail("nonblocking");
#else
    int flags = fcntl(fd, F_GETFL);
    if (flags < 0 || fcntl(fd, F_SETFL, flags | O_NONBLOCK)) fail("nonblocking");
#endif
}
static bool retry() {
#ifdef _WIN32
    int code = WSAGetLastError();
    return code == WSAEINTR || code == WSAEWOULDBLOCK;
#else
    return errno == EINTR || errno == EAGAIN || errno == EWOULDBLOCK;
#endif
}
struct Selector {
#ifdef _WIN32
    std::vector<WSAPOLLFD> items;
    std::vector<size_t> keys, slots;
    void watch(size_t key, fd_t fd, bool writing, bool add) {
        WSAPOLLFD item{fd, static_cast<short>(writing ? POLLWRNORM : POLLRDNORM), 0};
        if (add) {
            if (key != slots.size()) fail("invalid key");
            slots.push_back(items.size());
            keys.push_back(key);
            items.push_back(item);
        } else items[slots[key]] = item;
    }
    void remove(size_t key) {
        size_t i = slots[key];
        items[i] = items.back();
        keys[i] = keys.back();
        slots[keys[i]] = i;
        items.pop_back();
        keys.pop_back();
    }
    void wait(std::vector<size_t>& ready) {
        int n = WSAPoll(items.data(), static_cast<ULONG>(items.size()), 30000);
        if (n <= 0) fail("poll");
        for (size_t i = 0; i < items.size(); ++i) if (items[i].revents) ready.push_back(keys[i]);
    }
#else
    int handle = epoll_create1(EPOLL_CLOEXEC);
    std::array<epoll_event, 256> events{};
    ~Selector() { close(handle); }
    void watch(size_t key, fd_t fd, bool writing, bool add) {
        epoll_event event{};
        event.data.u64 = key;
        event.events = writing ? EPOLLOUT : EPOLLIN;
        if (epoll_ctl(handle, add ? EPOLL_CTL_ADD : EPOLL_CTL_MOD, fd, &event)) fail("epoll_ctl");
    }
    void remove(size_t) {} // The sole descriptor closes immediately afterwards.
    void wait(std::vector<size_t>& ready) {
        int n;
        do n = epoll_wait(handle, events.data(), static_cast<int>(events.size()), 30000);
        while (n < 0 && errno == EINTR);
        if (n <= 0) fail("epoll_wait");
        for (int i = 0; i < n; ++i) ready.push_back(static_cast<size_t>(events[i].data.u64));
    }
#endif
};
struct Client {
    fd_t fd;
    std::array<unsigned char, 68> record{};
    size_t received = 0, written = 0;
};
int main(int argc, char **argv) {
    if (argc != 2) return 2;
    const unsigned limit = number(argv[1], 8192);
    Network network;
    fd_t host = socket(AF_INET, SOCK_STREAM, IPPROTO_TCP);
    sockaddr_in addr = loopback(0);
    addrlen_t size = sizeof(addr);
    if (host == invalid_fd || bind(host, reinterpret_cast<sockaddr *>(&addr), size) ||
        listen(host, 128) || getsockname(host, reinterpret_cast<sockaddr *>(&addr), &size)) fail("listen");
    nonblocking(host);
    Selector sel;
    sel.watch(0, host, false, true);
    std::printf("%u\n", static_cast<unsigned>(ntohs(addr.sin_port)));
    std::fflush(stdout);
    std::vector<Client> clients;
    clients.reserve(limit);
    std::vector<size_t> ready;
    ready.reserve(256);
    size_t total = 0, closed = 0;
    while (closed < limit) {
        ready.clear();
        sel.wait(ready);
        for (size_t key : ready) {
            if (!key) {
                fd_t fd = accept(host, nullptr, nullptr);
                if (fd == invalid_fd && retry()) continue;
                if (fd == invalid_fd || clients.size() >= limit) fail("accept");
                nonblocking(fd);
                set_option(fd, IPPROTO_TCP, TCP_NODELAY, 1);
                sel.watch(clients.size()+1, fd, false, true);
                clients.push_back(Client{fd});
                continue;
            }
            Client& p = clients[key - 1];
            char *data = reinterpret_cast<char *>(p.record.data());
            bool resume = p.received == 68;
            if (!resume) {
                auto n = recv(p.fd, data + p.received, static_cast<int>(68 - p.received), 0);
                if (n < 0 && retry()) continue;
                if (n < 0 || (!n && p.received)) fail("truncated record");
                if (!n) {
                    sel.remove(key);
                    drop(p.fd);
                    ++closed;
                    continue;
                }
                p.received += static_cast<size_t>(n);
                if (p.received < 68) continue;
                uint32_t length;
                std::memcpy(&length, data, 4);
                if (ntohl(length) != 64 || data[4] != 1) fail("invalid record");
                data[4] = 0;
            }
            while (p.written < 68) {
                auto n = send(p.fd, data + p.written, static_cast<int>(68 - p.written), 0);
                if (n < 0 && retry()) break;
                if (n <= 0) fail("send");
                p.written += static_cast<size_t>(n);
            }
            if (p.written < 68) {
                if (!resume) sel.watch(key, p.fd, true, false);
                continue;
            }
            if (resume) sel.watch(key, p.fd, false, false);
            p.received = p.written = 0;
            ++total;
        }
    }
    drop(host);
    std::printf("%zu\n", total);
}
