// Both MSVC programs process the same validated UTF-8 byte buffer.
#define _CRT_SECURE_NO_WARNINGS
#define NOMINMAX
#include <windows.h>
#include <fcntl.h>
#include <io.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>

static char *load(const wchar_t *path) {
    _setmode(_fileno(stdout), _O_BINARY);
    FILE *file = _wfopen(path, L"rb");
    if (!file || fseek(file, 0, SEEK_END)) exit(1);
    long length = ftell(file);
    if (length < 0 || fseek(file, 0, SEEK_SET)) exit(1);
    char *text = (char *)malloc((size_t)length + 1);
    if (!text || fread(text, 1, length, file) != (size_t)length || fclose(file)) exit(1);
    if (memchr(text, 0, length) || (length &&
        !MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, text, length, NULL, 0))) exit(1);
    text[length] = 0;
    return text;
}

static int space(char c) { return c == ' ' || (c >= '\t' && c <= '\r'); }
