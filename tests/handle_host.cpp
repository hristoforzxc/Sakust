#include <atomic>
#include <cassert>
#include <cstring>
#include <thread>
#include <vector>

static std::atomic<unsigned> ready{0};

static void use(int index) {
    uint64_t id = 0;
    uint8_t bytes[] = {0, 0, static_cast<uint8_t>(index)};
    assert(sakust_handles_create(".item", 5, bytes, sizeof(bytes), &id) == SAKUST_OK && id);
    // Force several concurrent resizes while other threads borrow and
    // release entries from the same table. All 8 x 257 ids coexist.
    std::vector<uint64_t> live(257);
    for (auto& other : live) {
        assert(sakust_handles_create(".side", 5, bytes, sizeof(bytes), &other) == SAKUST_OK);
        sakust_buffer text = {};
        assert(sakust_handles_label(id, &text) == SAKUST_OK);
        assert(text.length == 4 && !std::memcmp(text.data, "item", 4));
        sakust_handles_buffer_free(&text);
    }
    ++ready;
    while (ready.load() < 8) std::this_thread::yield();
    for (int i = 0; i < 512; ++i) {
        if (i < static_cast<int>(live.size())) {
            auto other = live[(i * 97) % live.size()];
            sakust_buffer text = {};
            assert(sakust_handles_label(other, &text) == SAKUST_OK);
            assert(text.length == 4 && !std::memcmp(text.data, "side", 4));
            sakust_handles_buffer_free(&text);
            assert(sakust_handles_handle_free(other) == SAKUST_OK);
        }
        bytes[1] = static_cast<uint8_t>(i);
        sakust_buffer result = {};
        assert(sakust_handles_change(id, bytes, sizeof(bytes)) == SAKUST_OK);
        assert(sakust_handles_fetch(id, &result) == SAKUST_OK);
        assert(result.length == 3 && !std::memcmp(bytes, result.data, 3));
        sakust_handles_buffer_free(&result);
    }
    assert(sakust_handles_handle_free(id) == SAKUST_OK);
    assert(sakust_handles_handle_free(id) == SAKUST_BAD_ARGUMENT);
}

int main() {
    std::vector<std::thread> threads;
    for (int i = 0; i < 8; ++i) threads.emplace_back(use, i);
    for (auto& thread : threads) thread.join();
}
