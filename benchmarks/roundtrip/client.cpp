// Native loopback client. Every connection completes an untimed exchange
// before the barrier. Compare every returned byte, including IDs and status.
#include "net.hpp"
#include <condition_variable>
#include <mutex>

using Clock = std::chrono::steady_clock;
using Ns = long long;
static Ns elapsed(Clock::time_point start) {
    return std::chrono::duration_cast<std::chrono::nanoseconds>(Clock::now() - start).count();
}

struct Barrier {
    std::mutex mutex;
    std::condition_variable condition;
    unsigned waiting = 0;
    bool go = false, slow_started = false;
    Clock::time_point start;
    void ready() {
        std::unique_lock<std::mutex> lock(mutex);
        ++waiting;
        condition.notify_all();
        condition.wait(lock, [&] { return go; });
    }
    void release(unsigned count) {
        std::unique_lock<std::mutex> lock(mutex);
        condition.wait(lock, [&] { return waiting == count; });
        start = Clock::now();
        go = true;
        condition.notify_all();
    }
    void slow_ready() {
        std::lock_guard<std::mutex> lock(mutex);
        slow_started = true;
        condition.notify_all();
    }
    void wait_for_slow() {
        std::unique_lock<std::mutex> lock(mutex);
        condition.wait(lock, [&] { return slow_started; });
    }
};

struct Transcript {
    size_t width;
    Bytes request, expected, answer;
    Transcript(unsigned id, unsigned batch, unsigned size)
        : width(size + 4), request(batch * width), expected(request.size()), answer(request.size()) {
        uint32_t length = htonl(size), peer = htonl(id);
        for (size_t at = 0; at < request.size(); at += width) {
            std::memcpy(request.data() + at, &length, 4);
            request[at + 4] = 1;
            std::memcpy(request.data() + at + 5, &peer, 4);
            for (size_t i = 13; i < width; ++i)
                request[at + i] = static_cast<unsigned char>(i * 43 + id * 67 + at * 13 + i / 251);
        }
        expected = request;
        for (size_t at = 0; at < expected.size(); at += width) expected[at + 4] = 0;
    }
    void identify(Bytes &data, unsigned first) const {
        for (size_t at = 0; at < data.size(); at += width) {
            uint32_t n = htonl(first++);
            std::memcpy(data.data() + at + 9, &n, 4);
        }
    }
    void write(fd_t fd, unsigned first) {
        identify(request, first);
        write_all(fd, request.data(), request.size());
    }
    void receive(fd_t fd) {
        size_t n = 0;
        while (n < answer.size()) {
            size_t got = read_some(fd, answer.data() + n, answer.size() - n);
            if (!got) fail("short reply");
            n += got;
        }
    }
    void check(unsigned first) {
        identify(expected, first);
        if (answer != expected) fail("incorrect reply");
    }
};

// Capture one separate, untimed exchange for the independent Python oracle.
// The benchmark driver runs this mode in a private, empty directory. A slow
// peer writes and reads on separate threads, so directions have separate files.
struct Capture {
    std::FILE *requests = nullptr, *replies = nullptr;
    static std::FILE *open(const char *direction, unsigned id) {
        char name[40];
        std::snprintf(name, sizeof(name), "%s-%u.bin", direction, id);
#ifdef _WIN32
        std::FILE *file = nullptr;
        if (fopen_s(&file, name, "wbx")) fail("create capture");
#else
        auto *file = std::fopen(name, "wbx");
#endif
        if (!file) fail("create capture");
        return file;
    }
    Capture(unsigned id, bool enabled) {
        if (enabled) {
            requests = open("request", id);
            replies = open("reply", id);
        }
    }
    static void record(std::FILE *file, const Bytes &bytes) {
        if (file && std::fwrite(bytes.data(), 1, bytes.size(), file) != bytes.size()) fail("write capture");
    }
    ~Capture() {
        if (requests && std::fclose(requests)) fail("close requests");
        if (replies && std::fclose(replies)) fail("close replies");
    }
};

struct Result {
    std::vector<Ns> latency;
    Ns finished = 0;
    size_t checked = 0, bytes = 0;
};
static void run(Barrier &barrier, unsigned id, unsigned port, unsigned rounds, unsigned batch,
                unsigned size, unsigned pause_ms, bool capture, Result &result) {
    Capture log(id, capture);
    bool slow = pause_ms && id == 0;
    fd_t fd = socket(AF_INET, SOCK_STREAM, IPPROTO_TCP);
    if (fd == invalid_fd) fail("client socket");
    set_option(fd, IPPROTO_TCP, TCP_NODELAY, 1);
    if (slow) set_option(fd, SOL_SOCKET, SO_RCVBUF, 32768);
    sockaddr_in addr = loopback(port);
    if (connect(fd, reinterpret_cast<sockaddr *>(&addr), sizeof(addr))) fail("connect");
    Transcript handshake(id, 1, 16);
    handshake.write(fd, 0);
    handshake.receive(fd);
    handshake.check(0);
    Capture::record(log.requests, handshake.request);
    Capture::record(log.replies, handshake.answer);
    if (slow) {
        // More than the socket send queue can hold. A separate writer keeps
        // submitting work while this thread deliberately delays its reads.
        rounds = 32;
        batch = 1;
        size = 262144;
    }
    Transcript data(id, batch, size);
    result.latency.reserve(rounds);
    barrier.ready();
    if (slow) {
        std::thread writer([&] {
            for (unsigned i = 0; i < rounds; ++i) {
                data.write(fd, 1 + i);
                Capture::record(log.requests, data.request);
                if (!i) barrier.slow_ready();
            }
            if (shutdown(fd, finish_writing)) fail("shutdown");
        });
        barrier.wait_for_slow();
        std::this_thread::sleep_for(std::chrono::milliseconds(pause_ms));
        for (unsigned i = 0; i < rounds; ++i) {
            data.receive(fd);
            data.check(1 + i);
            Capture::record(log.replies, data.answer);
        }
        writer.join();
    } else {
        if (pause_ms) barrier.wait_for_slow();
        for (unsigned i = 0; i < rounds; ++i) {
            unsigned first = 1 + batch * i;
            auto start = Clock::now();
            data.write(fd, first);
            data.receive(fd);
            result.latency.push_back(elapsed(start));
            data.check(first);
            Capture::record(log.requests, data.request);
            Capture::record(log.replies, data.answer);
        }
        if (shutdown(fd, finish_writing)) fail("shutdown");
    }
    result.finished = elapsed(barrier.start);
    result.checked = static_cast<size_t>(rounds) * batch;
    result.bytes = result.checked * data.width;
    unsigned char extra;
    if (read_some(fd, &extra, 1)) fail("trailing reply");
    drop(fd);
}

int main(int argc, char **argv) {
    bool capture = argc == 8 && !std::strcmp(argv[7], "--capture");
    if (argc != 7 && !capture) return 2;
    unsigned port = number(argv[1], 65535), peers = number(argv[2], 64);
    unsigned rounds = number(argv[3], 100000), batch = number(argv[4], 256);
    unsigned size = number(argv[5], 1048576);
    unsigned pause_ms = !std::strcmp(argv[6], "0") ? 0 : number(argv[6], 500);
    if (size < 9 || (size + 4) * batch > 2097160 || (pause_ms && peers < 2)) return 2;
    Network network;
    Barrier barrier;
    std::vector<Result> results(peers);
    std::vector<std::thread> workers;
    for (unsigned i = 0; i < peers; ++i) {
        workers.emplace_back([&, i] { run(barrier, i, port, rounds, batch, size, pause_ms, capture, results[i]); });
    }
    barrier.release(peers);
    for (auto &t : workers) t.join();
    for (const auto &result : results) {
        std::printf("%lld %zu %zu", result.finished, result.checked, result.bytes);
        for (Ns ns : result.latency) std::printf(" %lld", ns);
        std::putchar('\n');
    }
}
