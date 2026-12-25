// Windows x64 console entry point for the private CPython runtime.
// Keep the current directory and the caller's original Unicode arguments.
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <wchar.h>

typedef int (__cdecl *python_main)(int, wchar_t **);

int wmain(int argc, wchar_t **argv) {
    static wchar_t path[32768];
    static const wchar_t *const required[] = {
        L"runtime\\python314._pth", L"runtime\\python314.zip",
        L"runtime\\sakust\\__init__.py", L"runtime\\sakust\\__main__.py",
        L"runtime\\python314.dll"
    };
    DWORD length = GetModuleFileNameW(NULL, path, _countof(path));
    wchar_t *file = length && length < _countof(path) ? wcsrchr(path, L'\\') : NULL;
    if (!file) {
        fputs("sakust: cannot locate the launcher\n", stderr);
        return 1;
    }
    for (size_t i = 0; i < _countof(required); i++) {
        size_t size = wcslen(required[i]) + 1;
        if ((size_t)(file + 1 - path) + size > _countof(path)) {
            fputs("sakust: runtime path too long\n", stderr);
            return 1;
        }
        memcpy(file + 1, required[i], size * sizeof(*file));
        DWORD attrs = GetFileAttributesW(path);
        if (attrs == INVALID_FILE_ATTRIBUTES || (attrs & FILE_ATTRIBUTE_DIRECTORY)) {
            fputs("sakust: bundled Python runtime incomplete. Extract the entire archive.\n", stderr);
            return 1;
        }
    }
    // The last required file is the DLL. Resolve its dependencies only next to it or in System32.
    HMODULE dll = LoadLibraryExW(path, NULL, LOAD_LIBRARY_SEARCH_DLL_LOAD_DIR | LOAD_LIBRARY_SEARCH_SYSTEM32);
    if (!dll) {
        fprintf(stderr, "sakust: cannot load the bundled Python runtime (Windows error %lu). "
                        "Extract the entire archive.\n", GetLastError());
        return 1;
    }
    python_main start = (python_main)GetProcAddress(dll, "Py_Main");
    if (!start) {
        fputs("sakust: incompatible Python runtime\n", stderr);
        return 1;
    }
    wchar_t *flags[] = {L"-I", L"-B", L"-X", L"utf8", L"-m", L"sakust"};
    int count = argc + (int)_countof(flags);
    wchar_t **args = calloc((size_t)count + 1, sizeof(*args));
    if (!args) {
        fputs("sakust: out of memory\n", stderr);
        return 1;
    }
    args[0] = argv[0];
    memcpy(args + 1, flags, sizeof(flags));
    memcpy(args + 1 + _countof(flags), argv + 1, (size_t)(argc - 1) * sizeof(*args));
    int status = start(count, args);
    free(args);
    return status;
}
