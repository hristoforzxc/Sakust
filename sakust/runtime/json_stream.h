// A reader about to refill no longer holds a stale cursor or a stack
// reference to the old window. Its next call to read_block polls the
// ordinary roots. Saved values can still keep the old window alive.
static void sk_json_stream_retire(sk_fs_Reader file, int64_t size) {
    if (sk_fs_reader(file)) sk_fs_stream_budget((size_t)size);
}

// Hold a short unfinished token outside the managed input window. Only
// the reader's own next refill can consume this private copy. No user code
// runs between the two operations. Failure leaves the fragments path intact.
static bool sk_json_stream_hold(sk_fs_Reader file, sk_string bytes) {
#ifndef SK_JSON_STREAM_NO_PREFIX
    if (!bytes.length || bytes.length > SK_JSON_PREFIX_MAX) return false;
    sk_fs_entry *e = sk_fs_reader(file);
    if (!e || !e->json) return false;
    if (bytes.length > e->json->capacity) {
        size_t n = SK_JSON_PREFIX_RESERVE;
        while (n < bytes.length) n *= 2;
        sk_json_scratch *more = realloc(e->json, sizeof(*more) + n);
        if (!more) return false;
        e->json = more;
        more->capacity = n;
    }
    memcpy(e->json->prefix, bytes.data, bytes.length);
    return true;
#else
    (void)file;
    (void)bytes;
    return false;
#endif
}

// Unlike a raw read, this reader requests collection when dropping the
// consumed window. Do not request another one just after publishing it.
static sk_fs_Chunk sk_json_stream_read_block(sk_fs_Reader file, int64_t size, int64_t prefix) {
    sk_fs_Chunk result = {false, SK_LITERAL(""), SK_LITERAL("closed file handle"), false};
    sk_fs_entry *e = sk_fs_reader(file);
    if (!e) return result;
    if ((uint64_t)prefix > SK_JSON_PREFIX_MAX ||
        (prefix && (!e->json || (size_t)prefix > e->json->capacity)))
        sk_runtime_error("invalid JSON stream prefix");
    sk_string held = prefix ? sk_view(e->json->prefix, (size_t)prefix) : SK_LITERAL("");
    // Keep the allocation size stable when a larger prefix is carried.
    // Even for a smaller window, at least half the read remains fresh.
    size_t reserve = held.length < SK_JSON_PREFIX_RESERVE ? SK_JSON_PREFIX_RESERVE : held.length;
    int64_t extra = (int64_t)(reserve - SK_JSON_PREFIX_RESERVE);
    if (size > 0 && size <= 16777216) size -= extra > size / 2 ? size / 2 : extra;
    result.sk_f_error = sk_stream_fill(&e->stream, size, &result.sk_f_value, false, held, reserve);
    result.sk_f_ok = result.sk_f_error.length == 0;
    result.sk_f_done = result.sk_f_ok && result.sk_f_value.length == held.length;
#if !defined(SK_JSON_STREAM_NO_PREFIX) || defined(SK_JSON_PAGE_CACHE)
    if (!e->json && e->stream.regular && result.sk_f_value.length == (size_t)size)
        e->json = calloc(1, sizeof(*e->json));
#endif
    return result;
}

// Read just the punctuation preceding an array element. No refill, polling,
// cursor movement or user code is allowed until the caller commits the read.
// The regular prefix parser diagnoses every incomplete or invalid prefix.
#if !defined(SK_JSON_RECORD_NO_FAST) && !defined(SK_JSON_STREAM_NO_WINDOW) && !defined(SK_JSON_STREAM_NO_ARRAY)
#define SK_JSON_STREAM_ARRAY 1
typedef struct {
    sk_json_stream_Position *cursor;
    sk_json_stream_Frame *frame;
    size_t start;
    unsigned depth;
    sk_string span;
} sk_record_slot;

SK_INLINE bool sk_json_stream_element(const sk_json_stream_State *state, sk_record_slot *slot, bool scalars) {
    const sk_array *frames = state->sk_f_frames;
    if (state->sk_f_errors->length || state->sk_f_limit < 1 || state->sk_f_limit > 16777216 ||
        frames->length <= 1 || frames->length > 65 || !state->sk_f_pos->length) return false;
    unsigned depth = (unsigned)frames->length - 1;
    sk_json_stream_Frame *frame = (sk_json_stream_Frame *)frames->data + depth;
    sk_json_stream_Position *p = (sk_json_stream_Position *)state->sk_f_pos->data;
    if (frame->sk_f_close != ']' || p->sk_f_eof || (uint64_t)p->sk_f_index >= p->sk_f_data.length) return false;
    sk_string data = p->sk_f_data;
    size_t start = (size_t)p->sk_f_index;
    sk_record_space(data, &start);
    if (frame->sk_f_seen) {
        if (!sk_record_take(data, &start, SK_LITERAL(","))) return false;
        sk_record_space(data, &start);
    }
    if (start == data.length) return false;
    char c = data.data[start];
    // Numbers and literals may continue in the next block. Only closed
    // strings and containers can be committed without more lookahead.
    if (c != '{' && c != '[' && c != '"' &&
        (!scalars || (c != 'f' && c != 't' && c != 'n' && c != '-' && (c < '0' || c > '9')))) return false;
    size_t count = data.length - start;
    if ((uint64_t)state->sk_f_limit < count) count = (size_t)state->sk_f_limit;
    slot->frame = frame;
    slot->cursor = p;
    slot->start = start;
    slot->depth = depth;
    slot->span = sk_subview(data, start, count);
    return true;
}

SK_INLINE bool sk_json_stream_array(const sk_json_stream_State *state, sk_record_slot *slot) {
    return sk_json_stream_element(state, slot, false);
}
#endif

// Locate a single value within one immutable input window. The caller has
// consumed leading space and owns the depth and byte budgets. This scanner
// never accepts a value as JSON: the decoder checks UTF-8 and the document
// parser still checks every token, delimiter, key and escape. In particular,
// keep scanning past invalid controls to preserve the first limit error.
static sk_json_stream_Boundary sk_json_stream_scan(sk_string data, int64_t start, int64_t remaining,
                                                   int64_t nesting, bool scalar, sk_json_stream_Boundary b) {
    if (start < 0 || (uint64_t)start > data.length || remaining < 0)
        sk_runtime_error("invalid JSON stream window");
    size_t i = (size_t)start;
    size_t n = data.length;
    if ((uint64_t)remaining < n - i) data.length = i + (size_t)remaining;
    if (scalar) {
        // A delimiter immediately after the last allowed byte is legal.
        while (i < n) {
            char c = data.data[i];
            if (c == ',' || c == ']' || c == '}' || c == ' ' || c == '\t' || c == '\r' || c == '\n') {
                b.sk_f_complete = true;
                break;
            }
            if (i == data.length) break;
            ++i;
        }
    } else {
        while (i < data.length) {
            if (b.sk_f_quoted) {
                if (b.sk_f_escaped) {
                    b.sk_f_escaped = false;
                    ++i;
                }
#ifdef SK_JSON_VECTOR
                size_t begin = i;
                i = sk_json_string_stop(data, i);
                if (i == data.length) {
                    size_t back = i;
                    while (back > begin && data.data[back - 1] == '\\') --back;
                    b.sk_f_escaped = ((i - back) & 1) != 0;
                    break;
                }
#else
                i = sk_json_run(data, i);
                if (i == data.length) break;
#endif
                char c = data.data[i++];
                if (c == '\\') b.sk_f_escaped = true;
                else if (c == '"') {
                    b.sk_f_quoted = false;
                    if (!b.sk_f_depth) { b.sk_f_complete = true; break; }
                }
            } else {
                char c = data.data[i++];
                if (c == '"') b.sk_f_quoted = true;
                else if (c == '[' || c == '{') {
                    if (++b.sk_f_depth > nesting) break;
                } else if ((c == ']' || c == '}') && !--b.sk_f_depth) {
                    b.sk_f_complete = true;
                    break;
                }
            }
        }
    }
    b.sk_f_index = (int64_t)i;
    return b;
}

// A whole element shorter than the per-token limit also fits every
// individual scalar and object-name budget inside it. For numbers and
// literals the next byte has to prove the token actually ends here.
// A larger element may still fit token by token, so fall back to next().
static bool sk_json_stream_skip_buffered(sk_json_stream_State state) {
#if defined(SK_JSON_STREAM_ARRAY) && !defined(SK_JSON_STREAM_NO_SKIP)
    sk_record_slot slot;
    while (sk_json_stream_element(&state, &slot, true)) {
        sk_json_stream_Position *p = slot.cursor;
        sk_string data = p->sk_f_data;
        char c = slot.span.data[0];
        bool scalar = c != '{' && c != '[' && c != '"';
        size_t pos = 0;
        if (sk_record_skip(slot.span, &pos, slot.depth)) {
            if (!scalar) {
                if (!sk_valid_text(slot.span.data, pos)) return false;
            } else if (slot.start + pos < data.length) {
                char next = data.data[slot.start + pos];
                if (next != ',' && next != ']' && next != '}' && next != ' ' && next != '\t' &&
                    next != '\n' && next != '\r') return false;
            } else break;
            slot.frame->sk_f_seen = true;
            p->sk_f_index = (int64_t)(slot.start + pos);
            continue;
        }
        // Only retry an unfinished token. A complete malformed value must
        // be diagnosed in place. The caller can keep the preceding comma,
        // so the frame and its byte offsets need no speculative changes.
        if (!p->sk_f_index || data.length - (size_t)p->sk_f_index > SK_JSON_PREFIX_MAX ||
            slot.span.length != data.length - slot.start) return false;
        sk_json_stream_Boundary b = {0};
        b = sk_json_stream_scan(data, (int64_t)slot.start, state.sk_f_limit,
                                64 - slot.depth, scalar, b);
        return !b.sk_f_complete && b.sk_f_depth <= 64 - slot.depth;
    }
#else
    (void)state;
#endif
    return false;
}
