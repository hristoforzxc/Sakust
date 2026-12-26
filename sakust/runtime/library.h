// Call boundaries for native libraries. Each host thread owns its heap, open
// handles, jump target and last error. No process-wide hooks are installed.
#include <setjmp.h>
#ifdef _WIN32
#define SK_EXPORT __declspec(dllexport)
#else
#define SK_EXPORT __attribute__((visibility("default")))
#endif

static SK_LOCAL jmp_buf sk_lib_return;
static SK_LOCAL bool sk_lib_active;
static SK_LOCAL char sk_lib_error[1024];

static void sk_lib_message(size_t start, const char *data, size_t length) {
    size_t available = sizeof(sk_lib_error) - 1 - start;
    if (length > available) {
        length = available;
        // Do not truncate a valid message in the middle of a UTF-8 scalar.
        while (length && (data[length] & 0xc0) == 0x80) --length;
    }
    if (length) memcpy(sk_lib_error + start, data, length);
    sk_lib_error[start + length] = 0;
}

static void sk_runtime_error(const char *message) {
    sk_lib_message(0, message, strlen(message));
    longjmp(sk_lib_return, 1);
}

static void sk_lib_assertion(const char *location, const char *text, size_t length) {
    sk_lib_message(0, location, strlen(location));
    sk_lib_message(strlen(sk_lib_error), ": assertion failed: ", sizeof(": assertion failed: ") - 1);
    sk_lib_message(strlen(sk_lib_error), text, length);
    longjmp(sk_lib_return, 1);
}
