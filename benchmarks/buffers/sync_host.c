// Appended to a --emit-c library. The host reuses its input window. Keep the
// previous result alive until a successful call returns an independent buffer.
static uint8_t events[65536 * 16];
#ifndef BENCH_HANDLE
static const uint8_t empty_state[32768 * 8];
#endif

int main(int argc, char **argv) {
#ifdef _WIN32
    if (_setmode(_fileno(stdin), _O_BINARY) < 0 || _setmode(_fileno(stdout), _O_BINARY) < 0) return 1;
#endif
    if (argc != 3) return 2;
    unsigned long chats = strtoul(argv[1], NULL, 10), batch = strtoul(argv[2], NULL, 10);
    if (!chats || chats > 32768 || !batch || batch > 65536 || 65536 % batch) return 3;
    size_t bytes = chats * 8;
    sakust_buffer state = {0};
    int result = 0;
#ifdef BENCH_HANDLE
    uint64_t session = 0;
    if (sakust_sync_start((uint16_t)chats, &session)) return 6;
#endif
    for (;;) {
        size_t size = fread(events, 1, sizeof(events), stdin);
        if (ferror(stdin) || size % 16) { result = 4; break; }
        if (!size) break;
        for (size_t i = 0; i < size; i += batch * 16) {
            size_t length = size - i < batch * 16 ? size - i : batch * 16;
#ifdef BENCH_HANDLE
            int64_t accepted = 0;
            int status = sakust_sync_apply(session, events + i, length, 1, &accepted);
            if (status) {
                fprintf(stderr, "%s\n", sakust_sync_last_error());
                result = status == SAKUST_ERR && !accepted ? 5 : 6;
                break;
            }
            if (accepted < 0 || (uint64_t)accepted > length / 16) { result = 7; break; }
#else
            sakust_buffer next = {0};
            const uint8_t *old = state.data ? state.data : empty_state;
            int status = sakust_sync_apply_batch(old, bytes, events + i, length, (uint16_t)chats, 1, &next);
            if (status) {
                fprintf(stderr, "%s\n", sakust_sync_last_error());
                result = status == SAKUST_ERR && !next.data && !next.length ? 5 : 6;
                break;
            }
            if (next.length != bytes || !next.data || next.data == old || next.data[bytes]) {
                if (next.data != old) sakust_sync_buffer_free(&next);
                result = 7;
                break;
            }
            sakust_sync_buffer_free(&state);
            state = next;
#endif
        }
        if (result) break;
    }
#ifdef BENCH_HANDLE
    if (!result && sakust_sync_snapshot(session, &state)) result = 6;
    if (sakust_sync_handle_free(session) && !result) result = 7;
#endif
    if (!result && (!state.data || state.length != bytes || state.data[bytes] || fwrite(state.data, 1, bytes, stdout) != bytes)) result = 8;
    sakust_sync_buffer_free(&state);
    return result;
}
