// Signed, little-endian, 16-bit PCM. The input need not be aligned.
#include <stddef.h>
#include <stdint.h>

int64_t sakust_ffi_peak16(const uint8_t *data, size_t length) {
    if (length % 2) return -1;
    int32_t peak = 0;
    for (size_t i = 0; i < length; i += 2) {
        int32_t x = data[i] + 256 * data[i + 1];
        if (x >= 32768) x -= 65536;
        if (x < 0) x = -x;
        if (x > peak) peak = x;
    }
    return peak;
}
