// Blocking Sakust API. No GC safe points inside either transport. The
// response buffer is private until a complete transfer is published as Bytes.
typedef struct {
    sk_buffer *buffer;
    size_t length, capacity, limit;
    sk_string error;
} sk_http_sink;

static bool sk_http_append(sk_http_sink *sink, const char *bytes, size_t n) {
    if (!n) return true;
    if (n > sink->limit - sink->length) {
        sink->error = SK_LITERAL("HTTP response exceeds byte limit");
        return false;
    }
    size_t needed = sink->length + n;
    if (needed > sink->capacity) {
        size_t capacity = sink->capacity ? sink->capacity * 2 : 4096;
        if (capacity < needed) capacity = needed;
        if (capacity > sink->limit) capacity = sink->limit;
        sk_buffer *buffer = sk_resize_buffer(sink->buffer, capacity);
        if (!buffer) {
            sink->error = SK_LITERAL("HTTP response allocation failed");
            return false;
        }
        sink->buffer = buffer;
        sink->capacity = capacity;
    }
    memcpy(sink->buffer->data + sink->length, bytes, n);
    sink->length = needed;
    return true;
}

// Content-Type is optional metadata. Match the WinHTTP buffer on both hosts.
enum { SK_HTTP_MEDIA_CAP = 1024 };

static sk_string sk_http_media(const char *media) {
    if (media) {
        for (size_t i = 0; i < SK_HTTP_MEDIA_CAP; ++i) {
            unsigned char c = (unsigned char)media[i];
            if (!c) return sk_copy_text(sk_trim(sk_view(media, i)));
            if (c > 127) break;
        }
    }
    return SK_LITERAL("");
}

static sk_http_Response sk_http_finish(sk_http_sink *sink, int status, const char *media) {
    sk_http_Response r = {false, 0, SK_LITERAL(""), SK_LITERAL(""), sink->error};
    if (!r.sk_f_error.length && (status < 200 || status > 599))
        r.sk_f_error = SK_LITERAL("HTTP response missing final status");
    if (r.sk_f_error.length) {
        free(sink->buffer);
        return r;
    }
    r.sk_f_ok = true;
    r.sk_f_status = status;
    r.sk_f_content_type = sk_http_media(media);
    if (sink->buffer) r.sk_f_body = sk_publish(sink->buffer, sink->length, sink->capacity);
    return r;
}

#ifdef _WIN32
#include <winhttp.h>

// WinHTTP synchronous timeouts can be several seconds late, and reset at
// each phase. Wait on one outstanding operation at a time with one deadline.
// Worker callbacks never enter Sakust or touch the managed heap.
typedef struct {
    HANDLE ready, closed;
    DWORD error, count;
} sk_http_waiter;

static void CALLBACK sk_http_notify(HINTERNET handle, DWORD_PTR context, DWORD event, void *info, DWORD n) {
    (void)handle;
    sk_http_waiter *w = (sk_http_waiter *)context;
    if (!w) return;
    if (event == WINHTTP_CALLBACK_STATUS_HANDLE_CLOSING) {
        SetEvent(w->closed);
        return;
    }
    if (event == WINHTTP_CALLBACK_STATUS_REQUEST_ERROR) {
        w->error = ((WINHTTP_ASYNC_RESULT *)info)->dwError;
    } else if (event == WINHTTP_CALLBACK_STATUS_READ_COMPLETE) {
        w->count = n;
    } else if (event != WINHTTP_CALLBACK_STATUS_SENDREQUEST_COMPLETE &&
               event != WINHTTP_CALLBACK_STATUS_HEADERS_AVAILABLE) {
        return;
    }
    SetEvent(w->ready);
}

static bool sk_http_wait(sk_http_waiter *w, ULONGLONG deadline) {
    ULONGLONG now = GetTickCount64();
    DWORD result = now >= deadline ? WAIT_TIMEOUT : WaitForSingleObject(w->ready, (DWORD)(deadline - now));
    if (result == WAIT_OBJECT_0) {
        if (!w->error) return true;
        SetLastError(w->error);
    } else if (result == WAIT_TIMEOUT) SetLastError(ERROR_WINHTTP_TIMEOUT);
    return false;
}

static sk_http_Response sk_http_transfer(bool secure, sk_string host, int64_t port, sk_string target,
                                         bool posting, sk_string media, sk_string payload,
                                         int64_t max_bytes, int64_t timeout_ms) {
    sk_http_sink sink = {NULL, 0, 0, (size_t)max_bytes, SK_LITERAL("")};
    wchar_t *server = sk_wide_from_utf8(host), *path = sk_wide_from_utf8(target);
    HINTERNET session = NULL, connection = NULL, request = NULL;
    DWORD status = 0, size = sizeof(status), error = 0;
    DWORD disabled = WINHTTP_DISABLE_COOKIES | WINHTTP_DISABLE_REDIRECTS | WINHTTP_DISABLE_AUTHENTICATION;
    DWORD flags = WINHTTP_FLAG_ESCAPE_DISABLE | WINHTTP_FLAG_ESCAPE_DISABLE_QUERY;
    if (secure) flags |= WINHTTP_FLAG_SECURE;
    wchar_t header[288], content_type[SK_HTTP_MEDIA_CAP];
    char type[SK_HTTP_MEDIA_CAP] = {0}, chunk[16384];
    ULONGLONG expected = 0;
    bool check_length = false;
    int ms = (int)timeout_ms;
    ULONGLONG deadline = GetTickCount64() + (ULONGLONG)timeout_ms;
    sk_http_waiter waiter = {0};
    DWORD_PTR context = (DWORD_PTR)&waiter;
    bool registered = false;
    if (!server || !path) {
        sink.error = SK_LITERAL("invalid HTTP URL");
        goto cleanup;
    }
    session = WinHttpOpen(L"Sakust/0.2", WINHTTP_ACCESS_TYPE_NO_PROXY, WINHTTP_NO_PROXY_NAME,
                          WINHTTP_NO_PROXY_BYPASS, WINHTTP_FLAG_ASYNC);
    if (!session || !WinHttpSetTimeouts(session, ms, ms, ms, ms)) goto failed;
    connection = WinHttpConnect(session, server, (INTERNET_PORT)port, 0);
    if (!connection) goto failed;
    request = WinHttpOpenRequest(connection, posting ? L"POST" : L"GET", path, NULL,
                                 WINHTTP_NO_REFERER, WINHTTP_DEFAULT_ACCEPT_TYPES, flags);
    if (!request || !WinHttpSetOption(request, WINHTTP_OPTION_DISABLE_FEATURE, &disabled, sizeof(disabled)))
        goto failed;
    waiter.ready = CreateEventW(NULL, FALSE, FALSE, NULL);
    if (!waiter.ready) goto failed;
    waiter.closed = CreateEventW(NULL, FALSE, FALSE, NULL);
    if (!waiter.closed || !WinHttpSetOption(request, WINHTTP_OPTION_CONTEXT_VALUE, &context, sizeof(context)))
        goto failed;
    if (WinHttpSetStatusCallback(request, sk_http_notify, WINHTTP_CALLBACK_FLAG_ALL_COMPLETIONS |
                                 WINHTTP_CALLBACK_FLAG_HANDLES, 0) == WINHTTP_INVALID_STATUS_CALLBACK) goto failed;
    registered = true;
    if (posting) {
        // send() limits this value to 255 printable ASCII bytes, including for slices.
        const wchar_t prefix[] = L"Content-Type: ";
        size_t pos = sizeof(prefix) / sizeof(*prefix) - 1;
        memcpy(header, prefix, sizeof(prefix));
        for (size_t i = 0; i < media.length; ++i) header[pos++] = (wchar_t)media.data[i];
        header[pos] = 0;
    }
    if (!WinHttpSendRequest(request, posting ? header : NULL, posting ? (DWORD)-1 : 0,
                            payload.length ? (void *)payload.data : NULL,
                            (DWORD)payload.length, (DWORD)payload.length, context) ||
        !sk_http_wait(&waiter, deadline) || !WinHttpReceiveResponse(request, NULL) ||
        !sk_http_wait(&waiter, deadline)) goto failed;
    if (!WinHttpQueryHeaders(request, WINHTTP_QUERY_STATUS_CODE | WINHTTP_QUERY_FLAG_NUMBER,
                             NULL, &status, &size, NULL)) goto failed;
    size = sizeof(content_type);
    if (WinHttpQueryHeaders(request, WINHTTP_QUERY_CONTENT_TYPE, NULL, content_type, &size, NULL)) {
        size_t n = size / sizeof(*content_type);
        for (size_t i = 0; i < n; ++i) {
            if (content_type[i] > 127) { type[0] = 0; break; }
            type[i] = (char)content_type[i];
        }
    } else if (GetLastError() != ERROR_WINHTTP_HEADER_NOT_FOUND && GetLastError() != ERROR_INSUFFICIENT_BUFFER) {
        goto failed;
    }
    // A 304 may advertise the length of the cached representation, not a body.
    if (status != 204 && status != 304) {
        size = sizeof(expected);
        check_length = WinHttpQueryHeaders(request, WINHTTP_QUERY_CONTENT_LENGTH | WINHTTP_QUERY_FLAG_NUMBER64,
                                           NULL, &expected, &size, NULL) != 0;
        if (!check_length && GetLastError() != ERROR_WINHTTP_HEADER_NOT_FOUND) goto failed;
        if (check_length && expected > sink.limit) {
            sink.error = SK_LITERAL("HTTP response exceeds byte limit");
            goto cleanup;
        }
        for (;;) {
            if (!WinHttpReadData(request, chunk, sizeof(chunk), NULL) || !sk_http_wait(&waiter, deadline)) goto failed;
            if (!waiter.count) break;
            if (!sk_http_append(&sink, chunk, waiter.count)) goto cleanup;
        }
        if (check_length && sink.length != expected) sink.error = SK_LITERAL("HTTP incomplete response");
    }
    goto cleanup;
failed:
    error = GetLastError();
    if (error == ERROR_WINHTTP_TIMEOUT) sink.error = SK_LITERAL("HTTP timeout");
    else if (error == ERROR_WINHTTP_SECURE_FAILURE) sink.error = SK_LITERAL("HTTPS certificate check failed");
    else sink.error = sk_concat(SK_LITERAL("HTTP WinHTTP error "), sk_str_int(error));
cleanup:
    // Closing cancels outstanding I/O. The POST slice, read buffer and waiter
    // must remain valid until WinHTTP's last callback, even on timeout.
    if (request && !WinHttpCloseHandle(request) && registered) sk_runtime_error("cannot close HTTP request");
    if (registered && WaitForSingleObject(waiter.closed, INFINITE) != WAIT_OBJECT_0)
        sk_runtime_error("cannot release HTTP request");
    if (waiter.ready) CloseHandle(waiter.ready);
    if (waiter.closed) CloseHandle(waiter.closed);
    if (connection) WinHttpCloseHandle(connection);
    if (session) WinHttpCloseHandle(session);
    free(server);
    free(path);
    return sk_http_finish(&sink, (int)status, type);
}

#else
#include <curl/curl.h>

static size_t sk_http_write(char *bytes, size_t size, size_t count, void *arg) {
    if (size && count > SIZE_MAX / size) return 0;
    size_t n = size * count;
    return sk_http_append(arg, bytes, n) ? n : 0;
}

static bool sk_http_initialized;

static void sk_http_init_once(void) {
    if (curl_global_init(CURL_GLOBAL_DEFAULT) != CURLE_OK) return;
    if (atexit(curl_global_cleanup)) { curl_global_cleanup(); return; }
    sk_http_initialized = true;
}

static bool sk_http_init(void) {
#ifdef SK_PARALLEL
    static pthread_once_t once = PTHREAD_ONCE_INIT;
    if (pthread_once(&once, sk_http_init_once)) return false;
#else
    if (!sk_http_initialized) sk_http_init_once();
#endif
    return sk_http_initialized;
}

static sk_http_Response sk_http_transfer(bool secure, sk_string host, int64_t port, sk_string target,
                                         bool posting, sk_string media, sk_string payload,
                                         int64_t max_bytes, int64_t timeout_ms) {
    sk_http_sink sink = {NULL, 0, 0, (size_t)max_bytes, SK_LITERAL("")};
    CURL *curl = sk_http_init() ? curl_easy_init() : NULL;
    if (!curl) {
        sink.error = SK_LITERAL("HTTP initialization failed");
        return sk_http_finish(&sink, 0, NULL);
    }
    struct curl_slist *headers = NULL;
    char url[8256], header[288], *type = NULL;
    long status = 0;
    CURLcode rc = CURLE_OK;
    int n = snprintf(url, sizeof(url), "%s://%.*s:%d%.*s", secure ? "https" : "http",
                     (int)host.length, host.data, (int)port, (int)target.length, target.data);
    if (n < 0 || (size_t)n >= sizeof(url)) {
        sink.error = SK_LITERAL("invalid HTTP URL");
        goto cleanup;
    }
#define SK_HTTP_SET(key, value) do { rc = curl_easy_setopt(curl, key, value); if (rc) goto cleanup; } while (0)
    SK_HTTP_SET(CURLOPT_URL, url);
    SK_HTTP_SET(CURLOPT_PATH_AS_IS, 1L);
    SK_HTTP_SET(CURLOPT_PROXY, "");
    SK_HTTP_SET(CURLOPT_USERAGENT, "Sakust/0.2");
    SK_HTTP_SET(CURLOPT_FOLLOWLOCATION, 0L);
    SK_HTTP_SET(CURLOPT_NOSIGNAL, 1L);
    SK_HTTP_SET(CURLOPT_TIMEOUT_MS, (long)timeout_ms);
    SK_HTTP_SET(CURLOPT_WRITEFUNCTION, sk_http_write);
    SK_HTTP_SET(CURLOPT_WRITEDATA, &sink);
    if (posting) {
        snprintf(header, sizeof(header), "Content-Type: %.*s", (int)media.length, media.data);
        headers = curl_slist_append(NULL, header);
        if (!headers) { rc = CURLE_OUT_OF_MEMORY; goto cleanup; }
        SK_HTTP_SET(CURLOPT_HTTPHEADER, headers);
        SK_HTTP_SET(CURLOPT_POSTFIELDSIZE_LARGE, (curl_off_t)payload.length);
        SK_HTTP_SET(CURLOPT_POSTFIELDS, payload.data);
    }
#undef SK_HTTP_SET
    rc = curl_easy_perform(curl);
    if (!rc) rc = curl_easy_getinfo(curl, CURLINFO_RESPONSE_CODE, &status);
    if (!rc) rc = curl_easy_getinfo(curl, CURLINFO_CONTENT_TYPE, &type);
cleanup:
    if (rc && !sink.error.length) {
        if (rc == CURLE_OPERATION_TIMEDOUT) sink.error = SK_LITERAL("HTTP timeout");
        else if (rc == CURLE_PEER_FAILED_VERIFICATION) sink.error = SK_LITERAL("HTTPS certificate check failed");
        else sink.error = sk_concat(SK_LITERAL("HTTP libcurl error "), sk_str_int(rc));
    }
    // CURLINFO_CONTENT_TYPE is owned by the easy handle.
    sk_http_Response result = sk_http_finish(&sink, (int)status, type);
    curl_easy_cleanup(curl);
    curl_slist_free_all(headers);
    return result;
}
#endif
