static void sk_free_program_arguments(void) {
#ifdef _WIN32
    // POSIX and WASI borrow argv; wmain creates new UTF-8 buffers.
    for (int64_t i = 0; i < sk_program_argc; ++i) free((void *)sk_program_argv[i].data);
#endif
    free(sk_program_argv);
}

static FILE *sk_open(sk_string path, bool write) {
#ifdef _WIN32
    wchar_t *name = sk_wide_from_utf8(path);
    FILE *file = name ? _wfopen(name, write ? L"wb" : L"rb") : NULL;
#else
    // A path may be a slice without a trailing NUL.
    if (path.length == SIZE_MAX) return NULL;
    char *name = malloc(path.length + 1);
    if (!name) return NULL;
    memcpy(name, path.data, path.length);
    name[path.length] = '\0';
    FILE *file = fopen(name, write ? "wb" : "rb");
#endif
    free(name);
    return file;
}

// Check the shortest UTF-8 encoding of scalar values U+0000..U+10FFFF.
// The text reader diagnoses embedded NUL separately.
static bool sk_valid_utf8(const char *data, size_t length) {
    const unsigned char *bytes = (const unsigned char *)data;
    size_t i = 0;
    while (i < length) {
        while (length - i >= 8) {
            uint64_t chunk;
            memcpy(&chunk, bytes + i, sizeof(chunk));
            if (chunk & UINT64_C(0x8080808080808080)) break;
            i += 8;
        }
        if (i == length) break;
        unsigned char lead = bytes[i++];
        if (lead < 0x80) continue;
        if (lead < 0xc2 || lead > 0xf4) return false;
        if (lead < 0xe0) {
            if (i == length || (bytes[i++] & 0xc0) != 0x80) return false;
            continue;
        }
        size_t extra = lead < 0xf0 ? 2 : 3;
        if (length - i < extra) return false;
        if ((lead == 0xe0 && bytes[i] < 0xa0) || (lead == 0xed && bytes[i] >= 0xa0) ||
            (lead == 0xf0 && bytes[i] < 0x90) || (lead == 0xf4 && bytes[i] >= 0x90)) return false;
        for (size_t j = 0; j < extra; ++j) {
            if ((bytes[i++] & 0xc0) != 0x80) return false;
        }
    }
    return true;
}
