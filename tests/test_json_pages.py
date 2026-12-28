"""Check ownership of short decoded strings across worker and host heap swaps."""

from pathlib import Path
import subprocess
import tempfile
import unittest

from sakust.compiler import compile_source_file
from sakust.library import build_library
from sakust.native import compile_c_file


HERE = Path(__file__).resolve().parent
METER = '#define _POSIX_C_SOURCE 200809L\n#define SK_GC_STRESS 1\n' + (HERE / 'heap_meter.h').read_text('ascii') + '\n'
MODES = ('', '#define SK_JSON_RECORD_NO_PAGES 1\n', '#define SK_JSON_RECORD_NO_FAST 1\n')
IMPORTS = '''
    import std.json_record;
    import std.result;
'''
TYPES = '''
    struct Span { text: String; }
    struct Row { name: String; body: Joined<Span>; ok: Bool; }
    func show(row: Row) -> String { return row.name + ":" + row.body.value; }
'''
LIB = IMPORTS + TYPES + '''
    pub struct Index { saved: Array<Row>; }
    pub func make() -> Index { return Index { saved: [] }; }
    pub func append(index: Index, data: String) -> Result<Int, String> {
        let row = std.json_record.decode<Row>(data)?;
        var saved = index.saved;
        push(saved, row);
        return ::Ok(len(saved));
    }
    pub func read(index: Index, i: Int) -> String { return show(index.saved[i]); }
'''
HOST = r'''
#define CHECK(expr) do { if (!(expr)) { fprintf(stderr, "failed: %s\n", #expr); return 1; } } while (0)
static int append(uint64_t id, char label, int i) {
    char data[32768];
    int64_t count = -1;
    int n = snprintf(data, sizeof(data),
        "{\"name\":\"%c%d\\t\",\"body\":[\"a\\n\",{\"text\":\"%c%d\\u003f\"}],\"ok\":true}",
        label, i, label, i);
    CHECK(n > 5 && (size_t)n < sizeof(data));
    memset(data + n, ' ', sizeof(data) - n);
    CHECK(!sakust_index_append(id, data, sizeof(data), &count) && count == i + 1);
    // Both escaped strings have been read and the fragments joined when
    // the last member forces a rollback. Earlier values remain reachable.
    memcpy(data + n - 5, "null", 4);
    CHECK(sakust_index_append(id, data, sizeof(data), &count) == SAKUST_ERR && !count);
    CHECK(strstr(sakust_index_last_error(), "expected bool"));
    memset(data, 'x', sizeof(data));
    return 0;
}
static int check(uint64_t id, char label, int i) {
    char expected[96];
    int n = snprintf(expected, sizeof(expected), "%c%d\t:a\n%c%d?", label, i, label, i);
    sakust_buffer out = {0};
    CHECK(!sakust_index_read(id, i, &out));
    CHECK(out.length == (size_t)n && !memcmp(out.data, expected, n + 1));
    sakust_index_buffer_free(&out);
    return 0;
}
int main(void) {
    uint64_t a = 0, b = 0;
    CHECK(!sakust_index_make(&a) && !sakust_index_make(&b));
    for (int i = 0; i < 160; ++i) {
        CHECK(!append(a, 'A', i) && !append(b, 'B', i));
        CHECK(!check(b, 'B', 0) && !check(a, 'A', i));
        CHECK(!sk_gc.objects && !sk_gc.string_page);
#if !defined(SK_JSON_RECORD_NO_FAST) && !defined(SK_JSON_RECORD_NO_PAGES)
        sk_header *one = (*sk_handle_link(a))->heap.string_page;
        sk_header *two = (*sk_handle_link(b))->heap.string_page;
        CHECK(one && two && one != two && one->kind == SK_STRING_PAGE && two->kind == SK_STRING_PAGE);
#endif
    }
    for (int i = 159; i >= 0; --i) CHECK(!check(a, 'A', i));
    CHECK(!sakust_index_handle_free(a));
    for (int i = 160; i < 260; ++i) CHECK(!append(b, 'B', i));
    for (int i = 0; i < 260; ++i) CHECK(!check(b, 'B', i));
    CHECK(!sakust_index_handle_free(b));
    CHECK(!meter_live);
    return 0;
}
'''
COMPACT = r'''
#define CHECK(x) do { if (!(x)) { fprintf(stderr, "line %d case %zu: %s\n", __LINE__, serial, #x); return 1; } } while (0)
static size_t serial;

// Compare the exact consumed prefix with the ordinary selector. Raw bytes
// are allowed in this test because the stream validates UTF-8 separately.
static int trial(char *bytes, size_t n, unsigned depth) {
    ++serial;
    sk_string s = sk_view(bytes, n);
    sk_json_cursor p = {0};
    p.source = s;
    p.at = 1;
    sk_header *head = sk_gc.objects;
    int c = sk_json_space(&p);
    bool expected = sk_json_walk(&p, c, depth, SIZE_MAX);
    CHECK(sk_gc.objects == head);
    size_t cursor = 1;
    if (sk_record_compact(s, &cursor, depth)) {
        CHECK(expected && cursor == p.at);
    } else {
        CHECK(cursor == 1);
    }
    cursor = 1;
    CHECK(sk_record_skip(s, &cursor, depth) == expected);
    CHECK(cursor == (expected ? p.at : 1));
    CHECK(sk_gc.objects == head);
    return 0;
}

int main(void) {
    char hex[] = "01aF";
    for (int i = 0; i < 4; ++i) {
        char original = hex[i];
        for (unsigned v = 0; v < 256; ++v) {
            hex[i] = (char)v;
            int want = 0;
            for (int j = 0; j < 4; ++j) {
                unsigned value = (unsigned char)hex[j];
                if (value >= '0' && value <= '9') want = 16 * want + (int)value - '0';
                else if ((value | 32u) >= 'a' && (value | 32u) <= 'f')
                    want = 16 * want + (int)(value | 32u) - 'a' + 10;
                else { want = -1; break; }
            }
            CHECK(sk_json_hex4(sk_view(hex, 4), 0) == want);
        }
        hex[i] = original;
    }
    const char *cases[] = {
        "#   {\"\":[], \"a\":{}, \"b\": [true, false, null,-1.2e3,0,{},[1]]},tail",
        "#[{\"a\":1},{\"a\":2},{\"a\":3},[],{},\"\\uD83D\\uDE03\\n\\t\\r\"]\n]",
        "#{\"inner\":{\"aaa\":1,\"aba\":2},\"outer\":{\"x\":1,\"\\u0078\":2}}",
        "#{\"\":0,\"\":1}", "#[[{}],1,]", "# [1,-2e-,3]", "# [{\"x\":1,\"x\":2}]",
        "#[ [ [ [ [ [ [ [ [ [ [ [ {\"a\":0} ] ] ] ] ] ] ] ] ] ] ] ]",
        "#{\"foo\":1,\"fao\":2,\"fbo\":3,\"fco\":4}",
        "#{\"a\":0,\"b\":0,\"c\":1,\"d\":1,\"e\":2,\"f\":2,\"g\":3,\"h\":3,\"i\":4}"
    };
    char text[256];
    for (size_t i = 0; i < sizeof(cases) / sizeof(*cases); ++i) {
        size_t n = strlen(cases[i]);
        CHECK(n < sizeof(text));
        memcpy(text, cases[i], n);
        for (unsigned depth = 0; depth <= 64; ++depth) {
            for (size_t end = 1; end <= n; ++end) if (trial(text, end, depth)) return 1;
        }
        for (size_t j = 1; j < n; ++j) {
            char before = text[j];
            for (unsigned v = 0; v < 256; ++v) {
                text[j] = (char)v;
                if (trial(text, n, 1)) return 1;
            }
            text[j] = before;
        }
    }
    return 0;
}
'''


ESCAPE_BOUNDS = r'''
#define CHECK(expr) do { if (!(expr)) { fprintf(stderr, "line %d, case %zu: %s\n", __LINE__, serial, #expr); return 1; } } while (0)
static size_t serial;
// Independent scalar delimiter scan. Include the first bad control, a
// closing quote or the end of a truncated escape in the test corpus.
static size_t delimiter(const unsigned char *p, size_t i, size_t end) {
    while (i < end) {
        unsigned c = p[i];
        if (c == '"' || c < 32) break;
        ++i;
        if (c == '\\' && i < end) ++i;
    }
    return i;
}
static int trial(unsigned char *src, size_t begin, size_t first, size_t end) {
    ++serial;
    sk_string data = sk_view((const char *)src, end);
    size_t expected = delimiter(src, first, end) - begin;
    size_t bound = sk_json_escape_bound(data, begin, first);
    // A scalar build may omit the last incomplete backslash from the bound.
    CHECK(bound == expected || (bound + 1 == expected && begin + expected == end && src[end-1] == '\\'));
    unsigned char dst[4096];
    CHECK(bound < sizeof(dst) - 17);
    memset(dst, 0xfe, sizeof(dst));
    sk_json_Token token = sk_json_unescape_into(data, begin, first, (char *)dst + 1, bound);
    CHECK(dst[0] == 0xfe);
    for (size_t i = bound + 1; i < bound + 17; ++i) CHECK(dst[i] == 0xfe);
    sk_json_cursor parser = {0};
    parser.source = data;
    bool ok = sk_json_string_tail(&parser, first);
    CHECK(ok == !token.sk_f_error.length);
    if (ok) {
        CHECK(token.sk_f_data.length <= bound);
        CHECK((size_t)token.sk_f_next == begin + expected + 1);
        CHECK(parser.at == (size_t)token.sk_f_next);
    } else {
        CHECK(parser.result.sk_f_offset == token.sk_f_next);
        CHECK(sk_equal(parser.result.sk_f_error, token.sk_f_error));
    }
    return 0;
}
int main(void) {
    unsigned char bytes[4096];
    const char *ends[] = {"\"tail\"", "\n\"", "\\uD83E\\uDDCA\"", "\\uD83D\\u0111\"", "\\u0000\"",
                          "\\uZZZZ\"", "\\udcff\"", "\\x\"", "\001", "\\", "", "\\\\\\\"!\""};
    for (size_t k = 0; k < 32; ++k) {
        size_t begin = (k * 17) % 31;
        size_t first = begin + k;
        for (size_t n = 0; n <= 67; ++n) {
            memset(bytes, 's', sizeof(bytes));
            bytes[first] = '\\';
            bytes[first + 1] = 'n';
            size_t pos = first + 2 + (k * 7) % 33;
            memset(bytes + pos, '\\', n);
            pos += n;
            for (size_t j = 0; j < sizeof(ends) / sizeof(*ends); ++j) {
                size_t length = strlen(ends[j]);
                memcpy(bytes + pos, ends[j], length);
                for (size_t tail = 0; tail <= length; ++tail) {
                    CHECK(!trial(bytes, begin, first, pos + tail));
                }
            }
        }
        // Every unsigned byte can follow a slash in a speculative read,
        // before the UTF-8 validator sees the span. Include embedded NUL.
        for (unsigned c = 0; c <= 255; ++c) {
            memset(bytes, 'x', sizeof(bytes));
            bytes[first] = '\\';
            bytes[first + 1] = (unsigned char)c;
            bytes[first + 31] = '"';
            CHECK(!trial(bytes, begin, first, first + 64));
        }
    }
    return 0;
}
'''
PAGE_TAILS = r'''
#define CHECK(expr) do { if (!(expr)) { fprintf(stderr, "line %d: %s\n", __LINE__, #expr); return 1; } } while (0)
int main(void) {
    sk_record_mark initial = sk_record_checkpoint();
    sk_buffer *buf = sk_text_buffer(16384);
    memset(buf->data, ' ', 16384);
    sk_string data = sk_publish(buf, 16384, 16384);
    sk_record_page *page = sk_record_new_page(2048, 1);
    size_t capacity = page->header.bytes - sizeof(*page);
    memset(page->data, '#', capacity);
    const char escape[] = "\\uD83D\\uDE80\\n\\t!\"";
    const char expected[] = "\360\237\232\200\n\t!";
    memcpy(buf->data, escape, sizeof(escape));
    for (size_t room = 0; room <= sizeof(escape); ++room) {
        page->used = capacity - room;
        sk_record_mark saved = sk_record_checkpoint();
        for (size_t n = 1; n < sizeof(escape); ++n) {
            data.length = n;
            sk_json_Token got = sk_record_escape(data, 0, 0);
            if (n == sizeof(escape) - 1) {
                CHECK(!got.sk_f_error.length && (size_t)got.sk_f_next == n);
                CHECK(got.sk_f_data.length == sizeof(expected) - 1);
                CHECK(!memcmp(got.sk_f_data.data, expected, sizeof(expected)));
            } else {
                CHECK(got.sk_f_error.length && page->used == saved.used);
            }
            CHECK(page->data[saved.used - 1] == '#');
            sk_record_rollback(saved);
            CHECK(sk_gc.string_page == &page->header && page->used == saved.used);
        }
        memset(page->data + saved.used, '#', room);
    }
    // For every amount of remaining space, decode an adjacent retained
    // escape and two private escapes. The final move overlaps for short
    // prefixes. The previous string and its terminator must not change.
    const char input[] = "old\\t\"a\\n\"123456789\\t\"";
    memcpy(buf->data, input, sizeof(input));
    data.length = sizeof(input) - 1;
    for (size_t room = 0; room <= capacity; ++room) {
        page->used = capacity - room;
        if (page->used) page->data[page->used - 1] = '#';
        sk_record_mark start = sk_record_checkpoint();
        sk_json_Token old = sk_record_escape(data, 0, 3);
        CHECK(!old.sk_f_error.length);
        sk_record_mark saved = sk_record_checkpoint();
        for (size_t n = 1; n <= 14; n += 13) {
            sk_record_parts parts = {0};
            sk_json_Token first = sk_record_escape(data, 6, 7);
            sk_json_Token last = sk_record_escape(data, 10, 19);
            CHECK(!first.sk_f_error.length && !last.sk_f_error.length);
            sk_record_add_part(&parts, first.sk_f_data);
            sk_record_add_part(&parts, sk_subview(data, 0, n));
            sk_record_add_part(&parts, last.sk_f_data);
            sk_record_page *end = (sk_record_page *)sk_gc.string_page;
            size_t used = end->used;
            sk_string joined = sk_record_join(&parts, true);
            CHECK(joined.length == 12 + n && !memcmp(joined.data, "a\n", 2));
            CHECK(!memcmp(joined.data + 2, input, n));
            CHECK(!memcmp(joined.data + 2 + n, "123456789\t", 11));
            if (end->header.bytes - sizeof(*end) - used >= n + 2) {
                CHECK(joined.data == last.sk_f_data.data && end->used == used + n + 2);
            }
            CHECK(!memcmp(old.sk_f_data.data, "old\t", 5));
            sk_record_rollback(saved);
            CHECK(sk_gc.string_page == &saved.page->header && saved.page->used == saved.used);
            CHECK(!memcmp(old.sk_f_data.data, "old\t", 5));
        }
        sk_record_rollback(start);
        if (page->used) CHECK(page->data[page->used - 1] == '#');
    }
    // Eligibility depends on raw span, even with more than 1 KiB left.
    for (size_t n = 1023; n <= 1025; ++n) {
        page->used = 0;
        memcpy(buf->data, "\\t", 2);
        memset(buf->data + 2, 'a', n - 2);
        buf->data[n] = '"';
        data.length = n + 1;
        sk_json_Token got = sk_record_escape(data, 0, 0);
        CHECK(!got.sk_f_error.length && got.sk_f_data.length == n - 1);
        CHECK(got.sk_f_data.data[n - 1] == 0 && got.sk_f_data.data[0] == '\t');
        CHECK(got.sk_f_data.owner->kind == (n < 1024 ? SK_STRING_PAGE : SK_TEXT));
    }
    sk_record_rollback(initial);
    CHECK(!meter_live);
    return 0;
}
'''
WORKERS = IMPORTS + '''import std.task;
''' + TYPES + r'''
    func document(n: Int) -> String {
        var padding: Array<String> = [];
        for i in 0..320 { push(padding, "                                                                "); }
        return "{\"name\":\"" + str(n) + "\\t\",\"body\":[\"one\\n\",{\"text\":\"" + str(n) +
               "\\u003f\"}],\"ok\":true}" + join(padding, "");
    }
    func read(data: String) -> Array<Row> {
        var rows: Array<Row> = [];
        for i in 0..11 {
            match std.json_record.decode<Row>(data) {
                Ok(row) { push(rows, row); }
                Err(reason) { assert(false, reason); }
            }
        }
        return rows;
    }
    func verify(rows: Array<Row>, n: Int) {
        let expected = str(n) + "\t:one\n" + str(n) + "?";
        assert(len(rows) == 11, "row count");
        for row in rows { assert(show(row) == expected, "lost worker row"); }
    }
    func run() -> Result<Int, String> {
        let original = read(document(42));
        let job = task_start(document(91), read)?;
        let unused = task_start(document(92), read)?;
        var data: Array<String> = [];
        for i in 0..16 { push(data, document(i)); }
        let keep = parallel_map(data, 4, read);
        let joined = std.task.join(job)?;
        assert(std.task.discard(unused), "discard");
        for i in 0..4 {
            let other = parallel_map(data, 4, read);
            verify(other[15 - i], 15 - i);
            verify(read(document(i + 100)), i + 100);
        }
        verify(original, 42);
        verify(joined, 91);
        for i, rows in keep { verify(rows, i); }
        return ::Ok(len(keep));
    }
    func main() {
        match run() { Ok(count) { print(count); } Err(reason) { assert(false, reason); } }
    }
'''


class JsonPageTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='sakust pages ')
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.source = self.folder / 'index.sak'
        self.unit = self.folder / 'check.c'
        self.exe = self.folder / 'check.exe'

    def check_output(self, expected):
        p = subprocess.run([self.exe], cwd=self.folder, capture_output=True, timeout=45)
        self.assertEqual((p.returncode, p.stdout), (0, expected), p.stderr)
        self.assertRegex(p.stderr, rb'^heap peak=\d+ live=0\s*$')

    def test_host_heaps_survive_alternating_success_rollback_and_free(self):
        self.source.write_text(LIB, 'ascii')
        unit, _ = build_library(self.source, ('make', 'append', 'read'), self.folder / 'lib.c',
                                handle='Index', emit_c=True)
        for mode in MODES:
            with self.subTest(mode=mode):
                self.unit.write_text(METER + mode + unit.read_text('ascii') + HOST, 'ascii')
                compile_c_file(self.unit, self.exe)
                self.check_output(b'')

    def test_compact_skip_matches_selector_at_each_depth_and_byte(self):
        self.source.write_text(LIB, 'ascii')
        unit, _ = build_library(self.source, ('make', 'append', 'read'), self.folder / 'lib.c',
                                handle='Index', emit_c=True)
        for flags in ('', '#define SK_JSON_SCALAR 1\n'):
            with self.subTest(flags=flags):
                self.unit.write_text(flags + unit.read_text('ascii') + COMPACT, 'ascii')
                compile_c_file(self.unit, self.exe)
                run = subprocess.run([self.exe], cwd=self.folder, capture_output=True, timeout=45)
                self.assertEqual((run.returncode, run.stdout, run.stderr), (0, b'', b''))

    def test_raw_bounds_and_decoding_match_for_controls_escapes_and_cutoffs(self):
        self.source.write_text(LIB, 'ascii')
        unit, _ = build_library(self.source, ('make', 'append', 'read'), self.folder / 'lib.c',
                                handle='Index', emit_c=True)
        for flags in ('', '#define SK_JSON_SCALAR 1\n'):
            with self.subTest(flags=flags):
                self.unit.write_text(flags + unit.read_text('ascii') + ESCAPE_BOUNDS, 'ascii')
                compile_c_file(self.unit, self.exe)
                run = subprocess.run([self.exe], cwd=self.folder, capture_output=True, timeout=45)
                self.assertEqual((run.returncode, run.stdout, run.stderr), (0, b'', b''))

    def test_every_split_of_escaped_surrogate_pair_and_page_capacity_limit(self):
        self.source.write_text(LIB, 'ascii')
        unit, _ = build_library(self.source, ('make', 'append', 'read'), self.folder / 'lib.c',
                                handle='Index', emit_c=True)
        self.unit.write_text(METER + unit.read_text('ascii') + PAGE_TAILS, 'ascii')
        compile_c_file(self.unit, self.exe)
        self.check_output(b'')

    def test_worker_heaps_survive_parallel_map_join_discard_and_reuse(self):
        self.source.write_text(WORKERS, 'ascii')
        unit = compile_source_file(self.source)
        meter = METER + (HERE / 'parallel_meter.h').read_text('ascii') + '\n'
        for mode in MODES:
            with self.subTest(mode=mode):
                self.unit.write_text(meter + mode + unit.emit_c(), 'ascii')
                unit.link(self.unit, self.exe, 'native', ())
                self.check_output(b'16\n')
