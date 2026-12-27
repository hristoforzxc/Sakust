// Serial stream processors can batch small records sent to a regular file.
// The caller is the only writer. Libraries, foreign adapters, pipes, consoles
// and WASI retain ordinary stdio. No managed address escapes into this buffer.
#if !defined(__wasi__) && !defined(SK_NO_OUTPUT_BUFFER)
#define SK_FILE_OUTPUT 1
#ifndef SK_OUTPUT_BYTES
#define SK_OUTPUT_BYTES 65536
#endif
#if SK_OUTPUT_BYTES < 1
#error SK_OUTPUT_BYTES must be positive
#endif
static char sk_output_block[SK_OUTPUT_BYTES];
static size_t sk_output_used;
static bool sk_output_regular;

// Clear the count before reporting a short write. The runtime exit path
// must never repeat a partially published block or recurse on an I/O error.
static bool sk_drain_output(void) {
    size_t n = sk_output_used;
    sk_output_used = 0;
    return !n || fwrite(sk_output_block, 1, n, stdout) == n;
}

// Only the main thread can publish. Its writes precede diagnostics even
// if stdout and stderr refer to the same file. Never enter a caller's
// stream from a worker failure path or retry after a short write.
static bool sk_sync_output(void) {
#ifdef SK_PARALLEL
    if (sk_in_worker) return true;
#endif
    return !sk_output_regular || (sk_drain_output() && !fflush(stdout) && !ferror(stdout));
}
#endif
