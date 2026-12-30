// Only loopback connections are used by the server and the load generator.
#pragma once
#include <algorithm>
#include <chrono>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <thread>
#include <vector>
#ifdef _WIN32
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <winsock2.h>
#include <ws2tcpip.h>
using fd_t = SOCKET;
using addrlen_t = int;
constexpr fd_t invalid_fd = INVALID_SOCKET;
constexpr int finish_writing = SD_SEND;
inline void drop(fd_t fd) { closesocket(fd); }
#else
#include <arpa/inet.h>
#include <netinet/tcp.h>
#include <sys/socket.h>
#include <unistd.h>
using fd_t = int;
using addrlen_t = socklen_t;
constexpr fd_t invalid_fd = -1;
constexpr int finish_writing = SHUT_WR;
inline void drop(fd_t fd) { close(fd); }
#endif

using Bytes = std::vector<unsigned char>;
[[noreturn]] inline void fail(const char *text) {
    std::fprintf(stderr, "%s\n", text);
    std::exit(1);
}
inline unsigned number(const char *text, unsigned max) {
    char *end = nullptr;
    unsigned long n = std::strtoul(text, &end, 10);
    if (*end || n < 1 || n > max) std::exit(2);
    return static_cast<unsigned>(n);
}
struct Network {
    Network() {
#ifdef _WIN32
        WSADATA data;
        if (WSAStartup(MAKEWORD(2, 2), &data)) fail("WSAStartup");
#endif
    }
    ~Network() {
#ifdef _WIN32
        WSACleanup();
#endif
    }
};
inline sockaddr_in loopback(unsigned port) {
    sockaddr_in addr{};
    addr.sin_family = AF_INET;
    addr.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    addr.sin_port = htons(static_cast<unsigned short>(port));
    return addr;
}
inline void set_option(fd_t fd, int level, int name, int value) {
    if (setsockopt(fd, level, name, reinterpret_cast<const char *>(&value), sizeof(value))) fail("setsockopt");
}
inline void write_all(fd_t fd, const unsigned char *data, size_t n) {
    while (n) {
        auto sent = send(fd, reinterpret_cast<const char *>(data), static_cast<int>(n), 0);
        if (sent <= 0) fail("send");
        n -= static_cast<size_t>(sent);
        data += sent;
    }
}
inline size_t read_some(fd_t fd, unsigned char *data, size_t n) {
    auto got = recv(fd, reinterpret_cast<char *>(data), static_cast<int>(n), 0);
    if (got < 0) fail("recv");
    return static_cast<size_t>(got);
}
