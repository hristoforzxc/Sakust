#include <stdlib.h>

static sk_env_Lookup sk_env_error(const char *message) {
    sk_env_Lookup result = {false, false, SK_LITERAL(""), SK_LITERAL("")};
    result.sk_f_error = sk_view(message, strlen(message));
    return result;
}

static sk_env_Lookup sk_env_get(sk_string name) {
    if (!name.length || memchr(name.data, 0, name.length) || memchr(name.data, '=', name.length))
        return sk_env_error("invalid environment variable name");
    if (!sk_valid_utf8(name.data, name.length))
        return sk_env_error("environment variable name is not valid UTF-8");

    sk_env_Lookup result = {true, false, SK_LITERAL(""), SK_LITERAL("")};
#ifdef _WIN32
    wchar_t *key = sk_wide_from_utf8(name);
    if (!key) return sk_env_error("could not convert environment variable name to UTF-16");
    const wchar_t *value = _wgetenv(key);
    free(key);
    if (!value) return result;
    int length = WideCharToMultiByte(CP_UTF8, WC_ERR_INVALID_CHARS, value, -1, NULL, 0, NULL, NULL);
    if (!length) return sk_env_error("environment value is not valid UTF-16");
    char *utf8 = malloc((size_t)length);
    if (!utf8) return sk_env_error("cannot allocate environment value");
    if (!WideCharToMultiByte(CP_UTF8, WC_ERR_INVALID_CHARS, value, -1, utf8, length, NULL, NULL)) {
        free(utf8);
        return sk_env_error("environment value is not valid UTF-16");
    }
    result.sk_f_value = sk_copy_text(sk_view(utf8, (size_t)length - 1));
    free(utf8);
#else
    if (name.length == SIZE_MAX) return sk_env_error("environment variable name is too long");
    char *key = malloc(name.length + 1);
    if (!key) return sk_env_error("cannot allocate environment variable name");
    memcpy(key, name.data, name.length);
    key[name.length] = 0;
    const char *value = getenv(key);
    free(key);
    if (!value) return result;
    size_t length = strlen(value);
    if (!sk_valid_utf8(value, length)) return sk_env_error("environment value is not valid UTF-8");
    result.sk_f_value = sk_copy_text(sk_view(value, length));
#endif
    result.sk_f_found = true;
    return result;
}
