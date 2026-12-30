#include "net.hpp"

// Match the shared Rust implementation. A thread owns its receive buffer,
// validates every frame and publishes each complete prefix in one write.
static size_t serve(fd_t fd) {
    set_option(fd, IPPROTO_TCP, TCP_NODELAY, 1);
    Bytes buf(65536);
    size_t used = 0, count = 0;
    for (;;) {
        size_t n = read_some(fd, buf.data() + used, buf.size() - used);
        if (!n) {
            if (used) fail("incomplete frame");
            drop(fd);
            return count;
        }
        used += n;
        size_t at = 0, needed = 4;
        while (used - at >= 4) {
            uint32_t length;
            std::memcpy(&length, buf.data() + at, 4);
            size_t size = ntohl(length);
            if (size < 9 || size > 1048576) fail("frame size");
            needed = size + 4;
            if (used - at < needed) break;
            if (buf[at + 4] != 1) fail("opcode");
            buf[at + 4] = 0;
            at += needed;
            ++count;
        }
        if (at) {
            write_all(fd, buf.data(), at);
            if (used > at) std::memmove(buf.data(), buf.data() + at, used - at);
            used -= at;
        }
        if (needed > buf.size()) buf.resize(needed);
    }
}
int main(int argc, char **argv) {
    if (argc != 2) return 2;
    const unsigned clients = number(argv[1], 64);
    Network network;
    fd_t listener = socket(AF_INET, SOCK_STREAM, IPPROTO_TCP);
    sockaddr_in addr = loopback(0);
    addrlen_t size = sizeof(addr);
    if (listener == invalid_fd || bind(listener, reinterpret_cast<sockaddr *>(&addr), size) ||
        listen(listener, 128) || getsockname(listener, reinterpret_cast<sockaddr *>(&addr), &size)) fail("listen");
    std::printf("%u\n", static_cast<unsigned>(ntohs(addr.sin_port)));
    std::fflush(stdout);
    std::vector<std::thread> workers;
    std::vector<size_t> counts(clients);
    for (unsigned i = 0; i < clients; ++i) {
        fd_t fd = accept(listener, nullptr, nullptr);
        if (fd == invalid_fd) fail("accept");
        if (i + 1 < clients) workers.emplace_back([&counts, fd, i] { counts[i] = serve(fd); });
        else counts[i] = serve(fd);
    }
    for (auto &worker : workers) worker.join();
    drop(listener);
    size_t count = 0;
    for (size_t n : counts) count += n;
    std::printf("%zu\n", count);
}
