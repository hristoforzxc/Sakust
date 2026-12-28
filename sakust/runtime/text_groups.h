// Iterator views are disjoint. Their total length and their count fit in
// the source length even for CRLF and consecutive empty lines.
typedef struct { int64_t count; size_t bytes; } sk_group_sizes;

#if defined(SK_TEXT_SSE2) && !defined(SK_NO_LINE_BATCH)
// Count terminators and CRLF pairs without a branch or a new search for
// each line. The first byte in each vector inherits the preceding CR bit.
// A byte lane never accumulates more than 128 matches before widening.
static sk_group_sizes sk_measure_lines(sk_string text) {
    const __m128i zero = _mm_setzero_si128();
    const __m128i cr = _mm_set1_epi8('\r'), lf = _mm_set1_epi8('\n');
    __m128i prev = zero, separators = zero, pairs = zero;
    size_t i = 0;
    while (text.length - i >= 16) {
        size_t blocks = (text.length - i) / 16;
        if (blocks > 128) blocks = 128;
        __m128i a = zero, b = zero;
        for (size_t k = 0; k < blocks; ++k, i += 16) {
            __m128i v = _mm_loadu_si128((const __m128i *)(text.data + i));
            __m128i r = _mm_cmpeq_epi8(v, cr), n = _mm_cmpeq_epi8(v, lf);
            __m128i before = _mm_or_si128(_mm_slli_si128(r, 1), prev);
            prev = _mm_srli_si128(r, 15);
            a = _mm_sub_epi8(a, _mm_or_si128(r, n));
            b = _mm_sub_epi8(b, _mm_and_si128(before, n));
        }
        separators = _mm_add_epi64(separators, _mm_sad_epu8(a, zero));
        pairs = _mm_add_epi64(pairs, _mm_sad_epu8(b, zero));
    }
    uint64_t totals[2], joined[2];
    _mm_storeu_si128((__m128i *)totals, separators);
    _mm_storeu_si128((__m128i *)joined, pairs);
    size_t endings = (size_t)(totals[0] + totals[1]), both = (size_t)(joined[0] + joined[1]);
    for (; i < text.length; ++i) {
        char c = text.data[i];
        endings += c == '\r' || c == '\n';
        both += c == '\n' && i && text.data[i - 1] == '\r';
    }
    size_t count = endings - both;
    if (i && text.data[i - 1] != '\r' && text.data[i - 1] != '\n') ++count;
    sk_group_sizes result = {(int64_t)count, i - endings};
    return result;
}

// A transition from space to non-space starts a word, including at byte
// zero. Compute the token count and retained bytes independently.
static sk_group_sizes sk_measure_words(sk_string text) {
    const __m128i zero = _mm_setzero_si128();
    const __m128i space = _mm_set1_epi8(32), tab = _mm_set1_epi8(9), four = _mm_set1_epi8(4);
    __m128i prev = _mm_cvtsi32_si128(255), separators = zero, starts = zero;
    size_t i = 0;
    while (text.length - i >= 16) {
        size_t blocks = (text.length - i) / 16;
        if (blocks > 128) blocks = 128;
        __m128i a = zero, b = zero;
        for (size_t k = 0; k < blocks; ++k, i += 16) {
            __m128i v = _mm_loadu_si128((const __m128i *)(text.data + i));
            __m128i d = _mm_sub_epi8(v, tab);
            __m128i blank = _mm_or_si128(_mm_cmpeq_epi8(v, space), _mm_cmpeq_epi8(d, _mm_min_epu8(d, four)));
            __m128i before = _mm_or_si128(_mm_slli_si128(blank, 1), prev);
            prev = _mm_srli_si128(blank, 15);
            a = _mm_sub_epi8(a, blank);
            b = _mm_sub_epi8(b, _mm_andnot_si128(blank, before));
        }
        separators = _mm_add_epi64(separators, _mm_sad_epu8(a, zero));
        starts = _mm_add_epi64(starts, _mm_sad_epu8(b, zero));
    }
    uint64_t totals[2], counts[2];
    _mm_storeu_si128((__m128i *)totals, separators);
    _mm_storeu_si128((__m128i *)counts, starts);
    size_t blanks = (size_t)(totals[0] + totals[1]), count = (size_t)(counts[0] + counts[1]);
    for (; i < text.length; ++i) {
        bool blank = sk_space(text.data[i]);
        blanks += blank;
        count += !blank && (!i || sk_space(text.data[i - 1]));
    }
    sk_group_sizes result = {(int64_t)count, i - blanks};
    return result;
}
#elif defined(SK_TEXT_NEON) && !defined(SK_NO_LINE_BATCH)
// On AArch64 the previous vector supplies the missing lane at the left
// edge. Count CRLF starts or word starts with one cross-vector extract.
SK_INLINE sk_group_sizes sk_measure_neon(sk_string text, bool words) {
    const uint8x16_t zero = vdupq_n_u8(0);
    const uint8x16_t cr = vdupq_n_u8('\r'), lf = vdupq_n_u8('\n');
    uint8x16_t prev = words ? vdupq_n_u8(255) : zero;
    size_t i = 0, separators = 0, transitions = 0;
    while (text.length - i >= 16) {
        size_t blocks = (text.length - i) / 16;
        if (blocks > 128) blocks = 128;
        uint8x16_t a = zero, b = zero;
        for (size_t k = 0; k < blocks; ++k, i += 16) {
            uint8x16_t v = vld1q_u8((const uint8_t *)text.data + i);
            uint8x16_t flags = words ? sk_text_space_lanes(v) : vceqq_u8(v, cr);
            uint8x16_t before = vextq_u8(prev, flags, 15);
            prev = flags;
            uint8x16_t nl = vceqq_u8(v, lf);
            a = vsubq_u8(a, words ? flags : vorrq_u8(flags, nl));
            b = vsubq_u8(b, words ? vbicq_u8(before, flags) : vandq_u8(before, nl));
        }
        separators += vaddlvq_u8(a);
        transitions += vaddlvq_u8(b);
    }
    for (; i < text.length; ++i) {
        char c = text.data[i];
        if (words) {
            bool blank = sk_space(c);
            separators += blank;
            transitions += !blank && (!i || sk_space(text.data[i - 1]));
        } else {
            separators += c == '\r' || c == '\n';
            transitions += c == '\n' && i && text.data[i - 1] == '\r';
        }
    }
    size_t count = words ? transitions : separators - transitions;
    if (!words && i && text.data[i - 1] != '\r' && text.data[i - 1] != '\n') ++count;
    sk_group_sizes result = {(int64_t)count, i - separators};
    return result;
}

static sk_group_sizes sk_measure_lines(sk_string text) { return sk_measure_neon(text, false); }
static sk_group_sizes sk_measure_words(sk_string text) { return sk_measure_neon(text, true); }
#endif

SK_INLINE sk_group_sizes sk_measure_groups(sk_string text, bool (*next)(sk_string, size_t *, sk_string *)) {
#if defined(SK_TEXT_VECTOR) && !defined(SK_NO_LINE_BATCH)
    if (next == sk_next_line && text.length >= 32 &&
            (text.length < 1024 || sk_text_eol(text.data, 1024) != 1024)) return sk_measure_lines(text);
    if (next == sk_next_word && text.length >= 32) return sk_measure_words(text);
#endif
    sk_group_sizes result = {0, 0};
    size_t pos = 0;
    sk_string item;
    while (next(text, &pos, &item)) {
        ++result.count;
        result.bytes += item.length;
    }
    return result;
}

// Consume every delimiter in a block before loading another one. A CRLF
// spanning two blocks still counts as a single separator. An iterator runs
// for the measured number of lines, so even empty lines are unambiguous.
typedef struct { size_t at, edge; unsigned mask; } sk_line_cursor;

SK_INLINE size_t sk_strip_break(const char *s, size_t i) {
    if (i && s[i - 1] == '\n') --i;
    if (i && s[i - 1] == '\r') --i;
    return i;
}

SK_INLINE sk_line_cursor sk_start_lines(sk_string source, bool backwards) {
    size_t start = backwards ? sk_strip_break(source.data, source.length) : 0;
    sk_line_cursor state = {start, start, 0};
    return state;
}

#if defined(SK_TEXT_VECTOR) && !defined(SK_NO_LINE_BATCH)
SK_INLINE unsigned sk_text_last_bit(unsigned mask) {
#ifdef _MSC_VER
    unsigned long bit;
    _BitScanReverse(&bit, mask);
    return (unsigned)bit;
#else
    return 31u - (unsigned)__builtin_clz(mask);
#endif
}
#endif

SK_INLINE sk_string sk_take_line(sk_string text, sk_line_cursor *p) {
    size_t start = p->at, end;
#if defined(SK_TEXT_VECTOR) && !defined(SK_NO_LINE_BATCH)
    while (!p->mask && text.length - p->edge >= 32) {
        p->mask = sk_line_bits(text.data + p->edge);
        p->edge += 32;
    }
    if (p->mask) {
        unsigned bit = sk_text_first_bit(p->mask);
        p->mask &= p->mask - 1;
        end = p->edge - 32 + bit;
        p->at = end + 1;
        if (text.data[end] == '\r' && p->at < text.length && text.data[p->at] == '\n') {
            if (p->at == p->edge) ++p->edge;
            else p->mask &= p->mask - 1;
            ++p->at;
        }
        return sk_subview(text, start, end - start);
    }
#endif
    end = p->edge;
    while (end < text.length && text.data[end] != '\n' && text.data[end] != '\r') ++end;
    p->at = end;
    if (p->at < text.length && text.data[p->at++] == '\r' && p->at < text.length && text.data[p->at] == '\n') ++p->at;
    p->edge = p->at;
    return sk_subview(text, start, end - start);
}

SK_INLINE sk_string sk_take_previous_line(sk_string text, sk_line_cursor *p) {
    size_t end = p->at, start;
#if defined(SK_TEXT_VECTOR) && !defined(SK_NO_LINE_BATCH)
    while (!p->mask && p->edge >= 32) {
        p->edge -= 32;
        p->mask = sk_line_bits(text.data + p->edge);
    }
    if (p->mask) {
        unsigned bit = sk_text_last_bit(p->mask);
        start = p->edge + bit + 1;
        p->at = sk_strip_break(text.data, start);
        if (p->at < p->edge) {
            p->edge = p->at;
            p->mask = 0;
        } else {
            p->mask &= (1u << (unsigned)(p->at - p->edge)) - 1;
        }
        return sk_subview(text, start, end - start);
    }
#endif
    start = p->edge;
    while (start && text.data[start - 1] != '\n' && text.data[start - 1] != '\r') --start;
    p->edge = p->at = sk_strip_break(text.data, start);
    return sk_subview(text, start, end - start);
}

SK_INLINE bool sk_next_batch_line(sk_string text, sk_line_cursor *p, sk_string *line) {
    if (p->at >= text.length) return false;
    *line = sk_take_line(text, p);
    return true;
}

// Unlike lines, split yields a final empty field after a trailing separator
// and also one field for an empty source. Validate before any consumer runs.
static void sk_check_separator(sk_string sep) {
    if (!sep.length) sk_runtime_error("split: empty separator");
}

// Store pending matches in a bit mask across iterations. Even a delimiter
// at the last byte is followed by one final field. A multi-byte delimiter
// instead advances by the full match length, never by an overlapping prefix.
typedef struct { size_t at, edge; unsigned mask; } sk_field_cursor;

SK_INLINE bool sk_next_field(sk_string text, sk_string sep, sk_field_cursor *p, sk_string *field) {
    size_t start = p->at;
    if (start == SIZE_MAX) return false;
    size_t match;
#if defined(SK_TEXT_VECTOR) && !defined(SK_NO_LINE_BATCH)
    if (sep.length == 1) {
        while (!p->mask && text.length - p->edge >= 16) {
            p->mask = sk_match_bits(text.data + p->edge, sep.data[0]);
            p->edge += 16;
        }
        if (p->mask) {
            match = p->edge - 16 + sk_text_first_bit(p->mask);
            p->mask &= p->mask - 1;
        } else {
            match = p->edge;
            while (match < text.length && text.data[match] != sep.data[0]) ++match;
            if (match < text.length) p->edge = match + 1;
        }
    } else
#endif
    {
        match = sk_find(text, sep, start);
    }
    *field = sk_subview(text, start, match - start);
    p->at = match == text.length ? SIZE_MAX : match + sep.length;
    return true;
}

static sk_group_sizes sk_measure_fields(sk_string text, sk_string sep) {
    sk_group_sizes result = {1, text.length};
    if (sep.length == 1) {
        size_t n = sk_count_delimiters(text.data, text.length, sep.data[0]);
        if ((uint64_t)n == INT64_MAX) sk_runtime_error("Array is too large");
        result.count += (int64_t)n;
        result.bytes -= n;
        return result;
    }
    size_t pos = 0;
    while ((pos = sk_find(text, sep, pos)) != text.length) {
        if (result.count == INT64_MAX) sk_runtime_error("Array is too large");
        ++result.count;
        result.bytes -= sep.length;
        pos += sep.length;
    }
    return result;
}

// When the array is observable, reserve exactly its final length. All
// slots are initialized before the next GC poll. No user callback can run
// between the sizing pass and the traversal of the same immutable bytes.
static sk_array *sk_collect(sk_string text, bool (*next)(sk_string, size_t *, sk_string *)) {
    sk_group_sizes sizes = sk_measure_groups(text, next);
    sk_array *array = sk_array_allocate(sizeof(sk_string), sk_trace_string, (uint64_t)sizes.count);
    sk_string *items = (sk_string *)array->data;
    sk_line_cursor lines = sk_start_lines(text, false);
    size_t pos = 0;
    for (size_t i = 0; i < array->length; ++i) {
        if (next == sk_next_line) items[i] = sk_take_line(text, &lines);
        else if (!next(text, &pos, &items[i])) sk_runtime_error("invalid iterator");
    }
    return array;
}

static sk_array *sk_words(sk_string text) { return sk_collect(text, sk_next_word); }
static sk_array *sk_lines(sk_string text) { return sk_collect(text, sk_next_line); }

static sk_array *sk_split(sk_string text, sk_string sep) {
    sk_check_separator(sep);
    sk_group_sizes sizes = sk_measure_fields(text, sep);
    sk_array *array = sk_array_allocate(sizeof(sk_string), sk_trace_string, (uint64_t)sizes.count);
    sk_string *items = (sk_string *)array->data;
    sk_field_cursor cursor = {0};
    for (size_t i = 0; i < array->length; ++i) {
        if (!sk_next_field(text, sep, &cursor, &items[i])) sk_runtime_error("invalid iterator");
    }
    return array;
}

// Joining views has the same integer and target-size limits as joining
// a materialized array. A length query must keep those checks on wasm32.
SK_INLINE int64_t sk_group_length(sk_group_sizes sizes, sk_string sep) {
    if (sizes.count < 2) return (int64_t)sizes.bytes;
    int64_t length = sk_add(sk_mul(sizes.count - 1, sk_len(sep)), (int64_t)sizes.bytes);
    sk_check_text_size((uint64_t)length);
    return length;
}

SK_INLINE int64_t sk_record_length(sk_string source, int64_t count, sk_string sep) {
    sk_group_sizes sizes = {count, source.length};
    return sk_group_length(sizes, sep);
}

// The input is immutable, and the separator expression has already run.
// No materialized array is needed, even when the separator aliases text.
SK_INLINE sk_string sk_join_groups(sk_string source, sk_string sep,
                                   bool (*next)(sk_string, size_t *, sk_string *)) {
    if (next == sk_next_line && sep.length == 1 && sep.data[0] == '\n' &&
            !memchr(source.data, '\r', source.length)) {
        size_t n = source.length;
        if (n && source.data[n - 1] == '\n') --n;
        return sk_subview(source, 0, n);
    }
    sk_group_sizes sizes = sk_measure_groups(source, next);
    if (!sizes.count) return SK_LITERAL("");
    if (sizes.count == 1) {
        sk_string item;
        size_t pos = 0;
        if (!next(source, &pos, &item)) sk_runtime_error("invalid iterator");
        return item;
    }
    size_t n = (size_t)sk_group_length(sizes, sep);
    sk_buffer *buffer = sk_text_buffer(n);
    char *out = buffer->data;
    sk_line_cursor lines = sk_start_lines(source, false);
    size_t pos = 0;
    for (int64_t i = 0; i < sizes.count; ++i) {
        sk_string part;
        if (next == sk_next_line) part = sk_take_line(source, &lines);
        else if (!next(source, &pos, &part)) sk_runtime_error("invalid iterator");
        if (i && sep.length) {
            memcpy(out, sep.data, sep.length);
            out += sep.length;
        }
        if (part.length) memcpy(out, part.data, part.length);
        out += part.length;
    }
    return sk_publish(buffer, n, n);
}

static sk_string sk_join_records(sk_string source, int64_t count, sk_string sep) {
    if (count < 2 || !sep.length) return source;
    size_t width = source.length / (size_t)count;
    size_t n = (size_t)sk_record_length(source, count, sep);
    sk_buffer *buffer = sk_text_buffer(n);
    char *out = buffer->data;
    for (size_t i = 0; i < source.length; i += width) {
        if (i) {
            memcpy(out, sep.data, sep.length);
            out += sep.length;
        }
        memcpy(out, source.data + i, width);
        out += width;
    }
    return sk_publish(buffer, n, n);
}
