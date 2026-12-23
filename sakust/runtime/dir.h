// No borrowed directory storage escapes the scan. Each call owns its cursor,
// including when several parallel_map workers read the same directory.
static sk_string sk_dir_join(sk_string parent, sk_string name) {
    if (!parent.length) return name;
    char last = parent.data[parent.length - 1];
    if (last == '/') return sk_concat(parent, name);
#ifdef _WIN32
    if (last == '\\') return sk_concat(parent, name);
    sk_string separator = SK_LITERAL("\\");
#else
    sk_string separator = SK_LITERAL("/");
#endif
    return sk_concat(parent, sk_concat(separator, name));
}

static sk_string sk_dir_child(sk_string path, sk_dir_Entry entry) {
    return sk_dir_join(path, entry.sk_f_name);
}

#ifdef _WIN32
static sk_string sk_dir_scan(sk_string path, sk_array *items, int64_t limit) {
    wchar_t *dir = sk_wide_from_utf8(path);
    if (!dir) return SK_LITERAL("could not open directory");
    // A bare drive is drive-relative. Appending a separator would list its root.
    bool bare = dir[0] && dir[1] == L':' && !dir[2];
    DWORD attr = GetFileAttributesW(dir);
    free(dir);
    if (bare || attr == INVALID_FILE_ATTRIBUTES || !(attr & FILE_ATTRIBUTE_DIRECTORY))
        return SK_LITERAL("could not open directory");

    wchar_t *pattern = sk_wide_from_utf8(sk_dir_join(path, SK_LITERAL("*")));
    if (!pattern) return SK_LITERAL("could not open directory");
    WIN32_FIND_DATAW data;
    HANDLE cursor = FindFirstFileW(pattern, &data);
    DWORD status = GetLastError();
    free(pattern);
    if (cursor == INVALID_HANDLE_VALUE)
        return status == ERROR_FILE_NOT_FOUND ? SK_LITERAL("") : SK_LITERAL("could not open directory");

    sk_string error = SK_LITERAL("");
    for (;;) {
        const wchar_t *name = data.cFileName;
        if (wcscmp(name, L".") && wcscmp(name, L"..")) {
            if (sk_array_len(items) >= limit) { error = SK_LITERAL("directory entry limit exceeded"); break; }
            char text[sizeof(data.cFileName) * 2];
            int size = WideCharToMultiByte(CP_UTF8, WC_ERR_INVALID_CHARS, name, -1,
                                           text, (int)sizeof(text), NULL, NULL);
            if (!size) { error = SK_LITERAL("directory name is not valid UTF-16"); break; }
            sk_dir_Entry item = {0};
            item.sk_f_name = sk_copy_text(sk_view(text, (size_t)size - 1));
            DWORD flags = data.dwFileAttributes;
            if (flags & FILE_ATTRIBUTE_REPARSE_POINT) item.sk_f_kind.sk_tag = sk_dir_Kind_Link;
            else if (flags & FILE_ATTRIBUTE_DIRECTORY) item.sk_f_kind.sk_tag = sk_dir_Kind_Directory;
            else if (flags & FILE_ATTRIBUTE_DEVICE) item.sk_f_kind.sk_tag = sk_dir_Kind_Other;
            else item.sk_f_kind.sk_tag = sk_dir_Kind_File;
            sk_array_push(items, &item, sizeof(item));
        }
        if (!FindNextFileW(cursor, &data)) {
            if (GetLastError() != ERROR_NO_MORE_FILES) error = SK_LITERAL("could not read directory");
            break;
        }
    }
    if (!FindClose(cursor) && !error.length) error = SK_LITERAL("could not close directory");
    return error;
}
#else
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <sys/stat.h>

static sk_string sk_dir_scan(sk_string path, sk_array *items, int64_t limit) {
    if (path.length == SIZE_MAX) return SK_LITERAL("directory path is too long");
    char *dir = malloc(path.length + 1);
    if (!dir) return SK_LITERAL("out of memory");
    memcpy(dir, path.data, path.length);
    dir[path.length] = 0;
    DIR *cursor = opendir(dir);
#ifdef __wasi__
    // wasi-libc reads the first chunk inside fdopendir. Some hosts support
    // path_open on a directory but do not implement fd_readdir.
    if (!cursor && errno == ENOSYS) {
        free(dir);
        return SK_LITERAL("WASI host does not support directory enumeration (fd_readdir)");
    }
#endif
    free(dir);
    if (!cursor) return SK_LITERAL("could not open directory");
    sk_string error = SK_LITERAL("");
    for (;;) {
        errno = 0;
        struct dirent *next = readdir(cursor);
        if (!next) {
            if (errno) error = SK_LITERAL("could not read directory");
            break;
        }
        const char *name = next->d_name;
        if (!strcmp(name, ".") || !strcmp(name, "..")) continue;
        if (sk_array_len(items) >= limit) { error = SK_LITERAL("directory entry limit exceeded"); break; }
        size_t n = strlen(name);
        if (!sk_valid_utf8(name, n)) { error = SK_LITERAL("directory name is not valid UTF-8"); break; }
        // d_type can be absent or DT_UNKNOWN. Inspect the entry itself even
        // for dangling links, without opening a FIFO or following a symlink.
        struct stat info;
        if (fstatat(dirfd(cursor), name, &info, AT_SYMLINK_NOFOLLOW)) {
            error = SK_LITERAL("could not inspect directory entry");
            break;
        }
        sk_dir_Entry item = {0};
        item.sk_f_name = sk_copy_text(sk_view(name, n));
        if (S_ISREG(info.st_mode)) item.sk_f_kind.sk_tag = sk_dir_Kind_File;
        else if (S_ISDIR(info.st_mode)) item.sk_f_kind.sk_tag = sk_dir_Kind_Directory;
        else if (S_ISLNK(info.st_mode)) item.sk_f_kind.sk_tag = sk_dir_Kind_Link;
        else item.sk_f_kind.sk_tag = sk_dir_Kind_Other;
        sk_array_push(items, &item, sizeof(item));
    }
    if (closedir(cursor) && !error.length) error = SK_LITERAL("could not close directory");
    return error;
}
#endif

static int sk_dir_compare(const void *a, const void *b) {
    return sk_compare_text(((const sk_dir_Entry *)a)->sk_f_name, ((const sk_dir_Entry *)b)->sk_f_name);
}

static sk_dir_Listing sk_dir_list(sk_string path, int64_t limit) {
    sk_array *items = sk_array_make(sizeof(sk_dir_Entry), sk_dir_Entry_trace, 0);
    sk_string error;
    if (limit < 0 || limit > 65536) error = SK_LITERAL("expected directory entry limit in 0..65536");
    else if (!path.length) error = SK_LITERAL("could not open directory");
    else error = sk_dir_scan(path, items, limit);
    if (error.length) sk_array_clear(items);
    else if (items->length > 1) qsort(items->data, items->length, sizeof(sk_dir_Entry), sk_dir_compare);
    sk_dir_Listing result = {!error.length, items, error};
    return result;
}
