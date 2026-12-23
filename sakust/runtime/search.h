// Offsets are relative to the view. The start may come from an untrusted Int
// and must be checked before narrowing to size_t on wasm32.
static int64_t sk_search_byte(sk_string data, int64_t value, int64_t start) {
    if (value < 0 || value > 255 || start < 0 || (uint64_t)start >= data.length) return -1;
    const char *found = memchr(data.data + (size_t)start, (int)value, data.length - (size_t)start);
    return found ? (int64_t)((uintptr_t)found - (uintptr_t)data.data) : -1;
}
