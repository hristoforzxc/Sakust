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
                i = sk_json_run(data, i);
                if (i == data.length) break;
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
