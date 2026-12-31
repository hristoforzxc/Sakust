// All connections complete a checked handshake before either timed phase.
// The request sequence walks the subscribers with an odd stride. During a
// wave we send to distinct peers before waiting for the first response.
#include "../roundtrip/net.hpp"
#include <array>
#include <cerrno>
using Clock = std::chrono::steady_clock;
using Packet = std::array<unsigned char, 68>;
static Packet packet(unsigned peer, unsigned seq) {
    Packet p = {0, 0, 0, 64, 1};
    uint32_t id = htonl(peer), serial = htonl(seq);
    std::memcpy(p.data()+5, &id, 4);
    std::memcpy(p.data()+9, &serial, 4);
    for (unsigned j = 13; j < p.size(); ++j)
        p[j] = static_cast<unsigned char>(peer * 31 + seq * 53 + j * 127);
    return p;
}
struct Audit {
    std::FILE *request = nullptr, *reply = nullptr;
    explicit Audit(bool active) {
        if (active) {
            request = std::fopen("request.bin", "wb");
            reply = std::fopen("reply.bin", "wb");
            if (!request || !reply) fail("capture");
        }
    }
    void close() {
        if (request && (std::fclose(request) || std::fclose(reply))) fail("flush");
    }
    void receive(fd_t fd, Packet expected) {
        Packet got;
        for (size_t pos = 0; pos < got.size();) {
            auto n = read_some(fd, got.data()+pos, got.size()-pos);
            if (!n) fail("truncated reply");
            pos += n;
        }
        if (request && (std::fwrite(expected.data(), 1, 68, request) != 68 ||
                        std::fwrite(got.data(), 1, 68, reply) != 68)) fail("capture bytes");
        expected[4] = 0;
        if (got != expected) fail("wrong reply");
    }
};
static long long elapsed(Clock::time_point start) {
    return std::chrono::duration_cast<std::chrono::nanoseconds>(Clock::now()-start).count();
}
int main(int argc, char **argv) {
    if (argc != 8 && (argc != 9 || std::strcmp(argv[8], "--capture") != 0)) return 2;
    unsigned port = number(argv[1], 65535), peers = number(argv[2], 8192);
    unsigned singles = number(argv[3], 65536), waves = number(argv[4], 65536);
    unsigned width = number(argv[5], 64), stride = number(argv[6], 65535), first = number(argv[7], 2);
    if (width > peers || !(stride % 2) || (peers & (peers - 1))) return 2;
    Network network;
    sockaddr_in addr = loopback(port);
    std::vector<fd_t> fds(peers);
    std::vector<Packet> wire(width);
    std::vector<unsigned> ids(width);
    Audit audit(argc == 9);
    auto setup = Clock::now();
    for (unsigned i = 0; i < peers; ++i) {
        fd_t fd = socket(AF_INET, SOCK_STREAM, IPPROTO_TCP);
        if (fd == invalid_fd) fail("socket");
        fds[i] = fd;
        set_option(fd, IPPROTO_TCP, TCP_NODELAY, 1);
        if (connect(fd, reinterpret_cast<sockaddr *>(&addr), sizeof(addr))) {
#ifdef _WIN32
            int error = WSAGetLastError();
#else
            int error = errno;
#endif
            sockaddr_in local{};
            addrlen_t length = sizeof(local);
            int source = getsockname(fd, reinterpret_cast<sockaddr *>(&local), &length)
                ? -1 : static_cast<int>(ntohs(local.sin_port));
            std::fprintf(stderr, "connect peer %u/%u on port %u from %d, OS error %d, setup %lld ms\n",
                         i + 1, peers, port, source, error, elapsed(setup) / 1000000);
            return 1;
        }
        auto data = packet(i, 0);
        write_all(fd, data.data(), data.size());
        audit.receive(fd, data);
    }
    for (unsigned pass = 0; pass < 2; ++pass) {
        bool multi = pass != first - 1;
        unsigned rounds = multi ? waves : singles, count = multi ? width : 1;
        std::vector<long long> times(rounds);
        auto start = Clock::now();
        for (unsigned k = 0; k < rounds; ++k) {
            for (unsigned j = 0; j < count; ++j) {
                unsigned seq = k * count + j + 1;
                ids[j] = (seq * stride) & (peers - 1);
                wire[j] = packet(ids[j], seq + (multi ? 0x40000000U : 0));
            }
            auto wave = Clock::now();
            for (unsigned j = 0; j < count; ++j) write_all(fds[ids[j]], wire[j].data(), wire[j].size());
            for (unsigned j = 0; j < count; ++j) audit.receive(fds[ids[j]], wire[j]);
            times[k] = elapsed(wave);
        }
        auto duration = elapsed(start);
        std::printf("%u %lld", count, duration);
        for (auto ns : times) std::printf(" %lld", ns);
        std::putchar('\n');
    }
    audit.close();
    for (auto fd : fds) if (shutdown(fd, finish_writing)) fail("finish");
    for (auto fd : fds) {
        unsigned char byte;
        if (read_some(fd, &byte, 1)) fail("extra reply");
        drop(fd);
    }
}
