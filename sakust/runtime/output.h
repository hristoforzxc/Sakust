// Serial stream processors can batch small records sent to a regular file.
// The caller is the only writer. Libraries, foreign adapters, pipes, consoles
// and WASI retain ordinary stdio. No managed address escapes into this buffer.
#ifndef __wasi__
#define SK_FILE_OUTPUT 1
static bool sk_output_regular;
static bool sk_output_failed;

// The stdio control bypasses batching but still reports flush errors and
// orders diagnostics after data when the two streams share a file.
#ifdef SK_NO_OUTPUT_BUFFER
#define sk_output_used 0
#define sk_drain_output() (!sk_output_failed)
#else
#define SK_OUTPUT_BLOCK 1
#ifndef SK_OUTPUT_BYTES
#define SK_OUTPUT_BYTES 65536
#endif
#if SK_OUTPUT_BYTES < 1
#error SK_OUTPUT_BYTES must be positive
#endif
static char sk_output_block[SK_OUTPUT_BYTES];
static size_t sk_output_used;

// Clear the count before reporting a short write. The runtime exit path
// must never repeat a partially published block or recurse on an I/O error.
static bool sk_drain_output(void) {
    size_t n = sk_output_used;
    sk_output_used = 0;
    if (n && fwrite(sk_output_block, 1, n, stdout) != n) sk_output_failed = true;
    return !sk_output_failed;
}
#endif

// Only the main thread can publish. Its writes precede diagnostics even
// if stdout and stderr refer to the same file. Never enter a caller's
// stream from a worker failure path or retry after a short write.
static bool sk_sync_output(void) {
#ifdef SK_PARALLEL
    if (sk_in_worker) return true;
#endif
    if (!sk_output_regular) return true;
    if (!sk_drain_output() || fflush(stdout) || ferror(stdout)) sk_output_failed = true;
    return !sk_output_failed;
}
#endif
