// Compiled together with the emitted library and tests/heap_meter.h.
// The allocator overwrites freed pages, rejects requests above HEAP_LIMIT
// and counts both the registry entries and the heaps retained by them.
#define REQUIRE(expr) do { if (!(expr)) { fprintf(stderr, "failed at %d: %s\n", __LINE__, #expr); return 1; } } while (0)
int main(void) {
    char key[] = ":keep";
    uint8_t input[] = {1, 0, 255, 4};
    const uint8_t saved[] = {0, 255, 4};
    uint64_t id = 0, other = 0, empty = 7;
    int64_t n = -1;
    sakust_buffer out = {0}, kept = {0};
    REQUIRE(sakust_handles_create(key, 5, input, 4, NULL) == SAKUST_BAD_ARGUMENT && !meter_live);
    REQUIRE(sakust_handles_try_create("err", 3, NULL, 0, &empty) == SAKUST_ERR && !empty && !meter_live);
    REQUIRE(!strcmp(sakust_handles_last_error(), "err"));
    REQUIRE(sakust_handles_create(key, 5, NULL, 0, &empty) == SAKUST_RUNTIME_ERROR && !empty && !meter_live);
    REQUIRE(!sakust_handles_create(key, 5, input, 4, &id) && id);
    REQUIRE(!sakust_handles_try_create(key, 5, input, 4, &other) && other != id);
    memset(key, 'z', sizeof(key));
    memset(input, 12, sizeof(input));
    REQUIRE(!sakust_handles_label(id, &kept) && kept.length == 4 && !memcmp(kept.data, "keep", 5));
    REQUIRE(sakust_handles_label(0, &out) == SAKUST_BAD_ARGUMENT && !out.data);
    REQUIRE(sakust_handles_label(id, NULL) == SAKUST_BAD_ARGUMENT);
    REQUIRE(sakust_handles_fail(id, "\xc0\x80", 2, &n) == SAKUST_BAD_ARGUMENT && !n);
    REQUIRE(sakust_handles_replace_data(id, NULL, 5, 0, &out) == SAKUST_BAD_ARGUMENT && !out.data);
    REQUIRE(sakust_handles_replace_data(id, input, 4, 2, &out) == SAKUST_BAD_ARGUMENT && !out.data);
    REQUIRE(!sakust_handles_fetch(id, &out) && out.length == 3 && !memcmp(out.data, saved, 3));
    sakust_handles_buffer_free(&out);
    for (int i = 0; i < 10000; i++) {
        uint8_t row[] = {0, (uint8_t)i, 0, (uint8_t)(i >> 8)};
        size_t offset = (i & 1) ? 0 : 1;
        REQUIRE(!sakust_handles_replace_data(id, row, sizeof(row), i & 1, &out));
        REQUIRE(out.length == 4 - offset && !memcmp(out.data, row + offset, out.length));
        memset(out.data, 42, out.length);
        sakust_handles_buffer_free(&out);
        row[0] = 44;
        REQUIRE(!sakust_handles_ping(i, &n) && n == i + 1);
        REQUIRE(sakust_handles_fail(id, "ok", 2, &n) == SAKUST_ERR && !strcmp(sakust_handles_last_error(), "ok"));
        REQUIRE(!sakust_handles_fetch(id, &out));
        row[0] = 0;
        REQUIRE(out.length == 4 - offset && !memcmp(out.data, row + offset, out.length));
        sakust_handles_buffer_free(&out);
    }
    REQUIRE(sakust_handles_crash(id) == SAKUST_RUNTIME_ERROR);
    REQUIRE(strstr(sakust_handles_last_error(), "cache trap"));
    REQUIRE(sakust_handles_handle_free(id) == SAKUST_BAD_ARGUMENT);
    REQUIRE(sakust_handles_fetch(id, &out) == SAKUST_BAD_ARGUMENT && !out.data && !out.length);
    REQUIRE(!sakust_handles_fetch(other, &out) && out.length == 3 && !memcmp(out.data, saved, 3));
    REQUIRE(!sakust_handles_handle_free(other));
    REQUIRE(sakust_handles_handle_free(other) == SAKUST_BAD_ARGUMENT);
    REQUIRE(!memcmp(kept.data, "keep", 5) && !memcmp(out.data, saved, 3));
    sakust_handles_buffer_free(&kept);
    sakust_handles_buffer_free(&out);
    REQUIRE(!meter_live);
    // Fail a copy after the handle was acquired. Only that handle is retired.
    static uint8_t huge[HEAP_LIMIT];
    REQUIRE(!sakust_handles_create("#x", 2, input, 4, &id));
    REQUIRE(sakust_handles_change(id, huge, sizeof(huge)) == SAKUST_RUNTIME_ERROR);
    REQUIRE(strstr(sakust_handles_last_error(), "memory"));
    REQUIRE(!meter_live && sakust_handles_handle_free(id) == SAKUST_BAD_ARGUMENT);
    // A large temporary input must not leave a loop-sized allocation in
    // every dormant heap. Failure leaves the original short key intact.
    static char temporary[128 * 1024];
    memset(temporary, 'a', sizeof(temporary));
    // Distinct ids sharing buckets must survive resizing and unordered removal.
    uint64_t ids[257];
    for (int i = 0; i < 257; ++i) {
        // Allocation of the first larger index fails once. Existing entries
        // and the new colliding entry must still be reachable before retry.
        block_resize = i == 64;
        REQUIRE(!sakust_handles_create("#x", 2, input, 4, &ids[i]));
        block_resize = 0;
        if (i == 64) {
            REQUIRE(sk_handle_slots == 64);
            REQUIRE(!sakust_handles_label(ids[0], &out) && out.length == 1 && out.data[0] == 'x');
            sakust_handles_buffer_free(&out);
        }
        if (i == 65) REQUIRE(sk_handle_slots == 128);
        REQUIRE(sakust_handles_fail(ids[i], temporary, sizeof(temporary), &n) == SAKUST_ERR);
        REQUIRE(strlen(sakust_handles_last_error()) == 1023);
    }
    REQUIRE(sk_handle_count == 257 && sk_handle_slots >= sk_handle_count);
    REQUIRE(meter_live < 512 * 1024);
    for (int i = 0; i < 257; ++i) {
        int slot = (i * 97) % 257;
        REQUIRE(!sakust_handles_label(ids[slot], &out) && out.length == 1 && out.data[0] == 'x');
        sakust_handles_buffer_free(&out);
        REQUIRE(!sakust_handles_handle_free(ids[slot]));
    }
    REQUIRE(!meter_live);
    REQUIRE(sk_handle_count == 0 && sk_handles == sk_handle_small);
    // Exhausting the serial must not silently reuse an old or negative id.
    sk_handle_serial = INT64_MAX - 1;
    REQUIRE(!sakust_handles_create("#x", 2, input, 4, &id) && id == INT64_MAX);
    REQUIRE(sakust_handles_create("#x", 2, input, 4, &empty) == SAKUST_RUNTIME_ERROR && !empty);
    REQUIRE(strstr(sakust_handles_last_error(), "exhausted"));
    REQUIRE(!sakust_handles_handle_free(id) && !meter_live);
    return 0;
}
