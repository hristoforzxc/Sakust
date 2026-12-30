"""Persistent TCP registrations, aliases, level readiness and worker isolation."""

from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from sakust.compiler import build_executable, compile_source_file
from sakust.errors import CompileError


METER = ('#define _POSIX_C_SOURCE 200809L\n#define SK_GC_STRESS 1\n' +
         Path(__file__).with_name('heap_meter.h').read_text('ascii') + '\n')


LIFETIME = '''
    func main() {
        let a = std.selector.create();
        let b = std.selector.create();
        assert(a.ok && b.ok, "create");
        let sel = a.value;
        let other = b.value;
        let alias = sel;
        var events: Array<Event> = [];
        assert(!std.selector.wait_into(sel, events, 0).ok, "empty");
        let host = std.tcp.listen("127.0.0.1", 0);
        assert(host.ok, host.error);
        let listener = std.tcp.watch_listener(host.value);
        assert(std.selector.update(alias, listener, -9).ok, "register");
        assert(!std.selector.update(other, listener, 0).ok, "two owners");
        assert(!std.selector.remove(other, listener).ok, "wrong owner");
        assert(std.selector.wait_into(sel, events, 2).ok && len(events) == 0, "timeout");
        for i in 0..48 {
            let c = std.tcp.connect("127.0.0.1", host.port, 3000);
            assert(c.ok, c.error);
            assert(std.selector.wait_into(sel, events, 3000).ok, "accept wait");
            assert(len(events) == 1 && events[0].index == -9 && events[0].readable, "accept event");
            assert(!std.selector.wait_into(sel, events, -1).ok && len(events) == 0, "negative wait");
            assert(!std.selector.wait_into(sel, events, 2147483648).ok, "long wait");
            let p = std.tcp.accept(host.value, 3000);
            assert(p.ok, p.error);
            let pair = std.tcp.watch(p.value, true, true);
            let read = std.tcp.watch(p.value, true, false);
            let write = std.tcp.watch(p.value, false, true);
            assert(!std.selector.update(sel, std.tcp.watch(p.value, false, false), 0).ok, "no interest");
            assert(std.selector.update(sel, pair, i).ok, "rw");
            assert(std.selector.update(alias, pair, i + 1000).ok, "change index");
            assert(std.selector.wait_into(sel, events, std.tcp.forever()).ok, "write wait");
            assert(len(events) == 1 && events[0].writable && events[0].index == i + 1000, "write event");
            assert(std.selector.update(sel, read, i).ok, "r");
            assert(std.selector.wait_into(alias, events, 0).ok && len(events) == 0, "not writable");
            assert(std.tcp.write(c.value, encode_utf8("ab"), 3000).ok, "write two");
            assert(std.tcp.read_exact(p.value, 1, std.tcp.forever()).value == encode_utf8("a"), "read one");
            assert(std.selector.wait_into(alias, events, 3000).ok && len(events) == 1, "remaining");
            assert(std.tcp.read(p.value, 1, 0).value == encode_utf8("b"), "read two");
            assert(std.tcp.read(p.value, 1, 0).timeout, "zero timeout restored");
            assert(std.selector.remove(sel, write).ok && !std.selector.remove(sel, read).ok, "remove");
            assert(std.tcp.write(p.value, encode_utf8("x"), std.tcp.forever()).ok, "blocking");
            assert(std.tcp.read_exact(c.value, 1, 3000).value == encode_utf8("x"), "peer read");
            assert(std.selector.update(sel, pair, i).ok, "restore");
            assert(std.tcp.shutdown_write(p.value).ok && std.tcp.shutdown_write(p.value).ok, "half close");
            assert(!std.selector.update(sel, pair, 0).ok, "closed write side");
            assert(std.tcp.read(c.value, 1, 3000).done, "client sees EOF");
            assert(std.selector.update(other, std.tcp.watch(c.value, false, true), 0).ok, "write only");
            assert(std.tcp.write(c.value, encode_utf8("z"), std.tcp.forever()).ok, "last byte");
            assert(std.tcp.shutdown_write(c.value).ok, "finish client");
            assert(!std.selector.wait_into(other, events, 0).ok, "write watch removed");
            assert(std.selector.wait_into(sel, events, 3000).ok && len(events) == 1, "final read");
            assert(events[0].index == i && !events[0].writable, "read interest survived");
            assert(std.tcp.read(p.value, 1, 3000).value == encode_utf8("z"), "finish");
            for j in 0..2 {
                assert(std.selector.wait_into(sel, events, 3000).ok && len(events) == 1, "EOF readiness");
                assert(events[0].readable || events[0].hangup, "EOF flags");
                assert(std.tcp.read(p.value, 1, 0).done, "EOF");
            }
            assert(std.tcp.close(p.value).ok && std.tcp.close(c.value).ok, "close");
            assert(!std.selector.remove(sel, read).ok && !std.selector.update(sel, read, i).ok, "stale stream");
            assert(std.selector.wait_into(sel, events, 0).ok && len(events) == 0, "no stale event");
        }
        assert(std.selector.close(alias).ok && !std.selector.close(sel).ok, "shared lifetime");
        let newer = std.selector.create();
        assert(newer.ok && !std.selector.update(sel, listener, 0).ok, "stale selector");
        assert(std.selector.update(newer.value, listener, 0).ok, "still open");
        assert(std.tcp.stop(host.value).ok, "stop");
        assert(!std.selector.wait_into(newer.value, events, 0).ok, "listener gone");
        assert(std.selector.close(newer.value).ok && std.selector.close(other).ok, "release");
    }
'''


MANY = '''
    func main() {
        let l = std.tcp.listen("127.0.0.1", 0);
        let s = std.selector.create();
        assert(l.ok && s.ok, "open");
        var clients: Array<Stream> = [];
        var peers: Array<Stream> = [];
        var events: Array<Event> = [];
        let selector = s.value;
        let watch = std.tcp.watch_listener(l.value);
        assert(std.selector.update(selector, watch, -1).ok, "add listener");
        let n = 301;
        for i in 0..n {
            let c = std.tcp.connect("127.0.0.1", l.port, 5000);
            assert(c.ok, c.error);
            assert(std.selector.wait_into(selector, events, 5000).ok, "accept");
            assert(len(events) == 1 && events[0].index == -1, "listener only");
            let p = std.tcp.accept(l.value, 5000);
            assert(p.ok, p.error);
            push(clients, c.value);
            push(peers, p.value);
            assert(std.selector.update(selector, std.tcp.watch(p.value, true, false), i).ok, "add");
        }
        let pair = encode_utf8("xy");
        for round in 0..2 {
            for i in 0..n {
                let j = (i * 67 + round) % n;
                assert(std.tcp.write(clients[j], pair, 3000).ok, "send");
                for k in 0..2 {
                    assert(std.selector.wait_into(selector, events, 3000).ok, "poll");
                    assert(len(events) == 1 && events[0].index == j && events[0].readable, "level");
                    assert(std.selector.wait_into(selector, events, 0).ok && len(events) == 1, "repeat");
                    assert(std.tcp.read(peers[j], 1, 0).value == slice(pair, k, k + 1), "partial");
                }
            }
            for i in 0..n { assert(std.tcp.write(clients[i], pair, 3000).ok, "all"); }
            var seen = array_filled(n, false);
            var count = 0;
            while count < n {
                assert(std.selector.wait_into(selector, events, 3000).ok && len(events) > 0, "many");
                for e in events {
                    let i = e.index;
                    assert(i >= 0 && i < n && !seen[i] && e.readable, "duplicate");
                    seen[i] = true;
                    assert(std.tcp.read_exact(peers[i], 2, 3000).value == pair, "all delivered");
                    count = count + 1;
                }
            }
            assert(std.selector.wait_into(selector, events, 2).ok && len(events) == 0, "drained");
        }
        for i in 0..n {
            assert(std.tcp.shutdown_write(clients[i]).ok, "finish");
            assert(std.selector.wait_into(selector, events, 3000).ok && len(events) == 1, "close event");
            assert(events[0].index == i && std.tcp.read(peers[i], 1, 0).done, "EOF");
            assert(std.tcp.close(peers[i]).ok && std.tcp.close(clients[i]).ok, "remove");
        }
        assert(std.selector.wait_into(selector, events, 2).ok && len(events) == 0, "no stale events");
        // Exercise implicit cleanup of the selector and its live listener.
    }
'''


GROUP = '''
    func main() {
        let l = std.tcp.listen("127.0.0.1", 0);
        let s = std.selector.create();
        assert(l.ok && s.ok, "open");
        var clients: Array<Stream> = [];
        var peers: Array<Stream> = [];
        var events: Array<Event> = [];
        let sel = s.value;
        for i in 0..96 {
            let c = std.tcp.connect("127.0.0.1", l.port, 5000);
            assert(c.ok, c.error);
            let p = std.tcp.accept(l.value, 5000);
            assert(p.ok, p.error);
            push(clients, c.value);
            push(peers, p.value);
            assert(std.selector.update(sel, std.tcp.watch(p.value, true, false), i).ok, "watch");
        }
        assert(std.selector.wait_into(sel, events, 2).ok && len(events) == 0, "idle");
'''


WAVE = GROUP + '''
        for i in 0..6 {
            assert(std.tcp.write(clients[i], encode_utf8("!"), 3000).ok, "write");
            // Confirm all six streams have queued data without draining it.
            let watch = std.tcp.watch(peers[i], true, false);
            assert(std.tcp.wait_into([watch], events, 3000).ok && len(events) == 1, "queued");
        }
        var seen = array_filled(6, false);
        var count = 0;
        while count < 6 {
            assert(std.selector.wait_into(sel, events, 500).ok && len(events) > 0, "lost readiness");
            for e in events {
                assert(e.index >= 0 && e.index < 6 && !seen[e.index] && e.readable, "duplicate");
                assert(std.tcp.read(peers[e.index], 1, 0).value == encode_utf8("!"), "wrong byte");
                seen[e.index] = true;
                count += 1;
            }
        }
        assert(std.selector.wait_into(sel, events, 2).ok && len(events) == 0, "drained");
        assert(std.selector.close(sel).ok, "close");
        for i in 0..96 {
            // The selector and any inherited event association are gone.
            assert(std.tcp.write(peers[i], encode_utf8("x"), std.tcp.forever()).ok, "direct write");
            assert(std.tcp.read(clients[i], 1, 3000).value == encode_utf8("x"), "direct read");
        }
    }
'''


PARTIAL = r'''
static int partial_batches;
static void verify_partial(void) {
    if (partial_batches < 2) abort();
}
static int partial_poll(sk_tcp_pollfd *items, int count, int64_t deadline) {
    static bool registered;
    if (!registered && atexit(verify_partial)) abort();
    registered = true;
    int n = sk_tcp_poll(items, count, deadline);
    if (n <= 1) return n;
    ++partial_batches;
    bool emitted = false;
    for (int i = 0; i < count; ++i) {
        if (emitted) items[i].revents = 0;
        else if (items[i].revents) emitted = true;
    }
    return 1;
}
#define sk_tcp_poll partial_poll
#define WSAWaitForMultipleEvents(n, s, all, ms, alert) \
    (partial_batches ? WSA_WAIT_TIMEOUT : WSAWaitForMultipleEvents(n, s, all, ms, alert))
'''


class SelectorTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='sakust selector ')
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def compile(self, body):
        src = self.root / 'main.sak'
        src.write_text('import std.tcp; import std.selector;\n' + body, 'utf-8')
        return compile_source_file(src)

    def check(self, body, flags='', *, meter=True, hooks=''):
        try:
            app = self.compile(body)
        except CompileError as exc:
            self.fail(exc.format())
        base = METER if meter else '#define SK_GC_STRESS 1\n'
        c, exe = self.root / 'main.c', self.root / 'main.exe'
        code = app.emit_c()
        if hooks:
            marker = '// Persistent, thread-local TCP readiness.'
            self.assertEqual(code.count(marker), 1)
            code = code.replace(marker, hooks + '\n' + marker)
        c.write_text(base + flags + code, 'ascii')
        app.link(c, exe, 'native', ())
        proc = subprocess.run([exe], capture_output=True, timeout=60)
        self.assertEqual((proc.returncode, proc.stdout), (0, b''), proc.stderr)
        if meter:
            self.assertRegex(proc.stderr, rb'^heap peak=\d+ live=0\s*$')
        else:
            self.assertEqual(proc.stderr, b'')

    def test_lifetimes_interest_changes_half_close_and_timeouts(self):
        for flags in ('', '#define SK_SELECTOR_POLL 1\n'):
            with self.subTest(flags=flags):
                self.check(LIFETIME, flags)

    def test_sparse_and_simultaneous_events_across_batches_and_groups(self):
        for flags in ('', '#define SK_SELECTOR_POLL 1\n'):
            with self.subTest(flags=flags):
                self.check(MANY, flags)

    def test_poll_stamp_wrap_keeps_full_width_keys_and_free_slots(self):
        self.check('''
            func main() {
                let host = std.tcp.listen("127.0.0.1", 0);
                let sel = std.selector.create();
                assert(host.ok && sel.ok, "open");
                let watch = std.tcp.watch_listener(host.value);
                let key = 9223372036854775807;
                assert(std.selector.update(sel.value, watch, key).ok, "high key");
                let c = std.tcp.connect("127.0.0.1", host.port, 5000);
                let p = std.tcp.accept(host.value, 5000);
                assert(c.ok && p.ok, "connected");
                assert(std.tcp.close(c.value).ok && std.tcp.close(p.value).ok, "free both");
                var ready: Array<Event> = [];
                assert(std.tcp.wait_into([watch], ready, 0).ok && len(ready) == 0, "wrap");
                assert(!std.tcp.wait_into([watch, watch], ready, 0).ok, "duplicate");
                let c2 = std.tcp.connect("127.0.0.1", host.port, 5000);
                assert(c2.ok && std.selector.wait_into(sel.value, ready, 5000).ok, "ready");
                assert(len(ready) == 1 && ready[0].index == key, "truncated");
                let p2 = std.tcp.accept(host.value, 5000);
                assert(p2.ok && !std.tcp.close(p.value).ok && !std.tcp.close(c.value).ok, "stale");
                assert(std.tcp.wait_into([watch], ready, 0).ok, "both slots reused");
            }
        ''', hooks=r'''
static sk_tcp_Status wrap_poll(const sk_array *w, sk_array *a, int64_t ms) {
    static unsigned calls;
    if (!calls++) {
        if (sk_tcp_state.used != 3 || !sk_tcp_state.vacant) abort();
        sk_tcp_state.round = UINT32_MAX;
        sk_tcp_state.entries[0].watch = 1;
    }
    sk_tcp_Status result = sk_tcp_wait_into(w, a, ms);
    if (sk_tcp_state.round != calls || sk_tcp_state.used != 3) abort();
    return result;
}
#define sk_tcp_wait_into wrap_poll
''')

    def test_persistent_watch_example(self):
        source = Path(__file__).resolve().parents[1] / 'examples/watches.sak'
        exe = build_executable(compile_source_file(source), self.root / 'watches.exe', 'native')
        result = subprocess.run([exe], capture_output=True, timeout=30, check=True)
        self.assertEqual(result.stdout.splitlines(), [b'303', b'101', b'303', b'202'])
        self.assertEqual(result.stderr, b'')

    def test_worker_cleanup_and_caller_registration(self):
        self.check('''
            func local(port: Int) -> Int {
                let s = std.selector.create();
                let l = std.tcp.listen("127.0.0.1", port);
                assert(l.ok && s.ok, "callback");
                assert(std.selector.update(s.value, std.tcp.watch_listener(l.value), 0).ok, "register");
                return l.port;
            }
            func main() {
                let sel = std.selector.create();
                let l = std.tcp.listen("127.0.0.1", 0);
                assert(l.ok && sel.ok, "open");
                assert(std.selector.update(sel.value, std.tcp.watch_listener(l.value), 12).ok, "main");
                let ports = parallel_map(array_filled(16, 0), 4, local);
                for port in ports {
                    let again = parallel_map([port, port, port], 1, local);
                    assert(again[2] == port, "callback leaked registration");
                }
                let c = std.tcp.connect("127.0.0.1", l.port, 3000);
                var events: Array<Event> = [];
                assert(c.ok && std.selector.wait_into(sel.value, events, 3000).ok, "main wait");
                assert(len(events) == 1 && events[0].index == 12, "lost caller");
            }
        ''', meter=False)

    def test_selector_cannot_cross_worker_boundary(self):
        for decl, call, message in (
            ('func f(v: Selector) -> Int { return 0; }', 'task_start(std.selector.create().value, f)', 'cannot share'),
            ('func f(v: Int) -> Array<Created> { return []; }', 'parallel_map([0], 1, f)', 'cannot return'),
            ('func f(v: Selector) -> Int { return v.token.id; }', '', 'private'),
        ):
            with self.subTest(decl=decl), self.assertRaisesRegex(CompileError, message):
                self.compile('import std.task; import std.result; ' + decl + ' func main() {' +
                             (call + ';' if call else '') + '}')

    def test_allocation_failures_preserve_membership_and_allow_retry(self):
        self.check('''
            func main() {
                assert(!std.selector.create().ok, "first create rejected");
                let sel = std.selector.create();
                let l = std.tcp.listen("127.0.0.1", 0);
                assert(l.ok && sel.ok, "retry");
                assert(std.selector.update(sel.value, std.tcp.watch_listener(l.value), 8).ok, "add");
                let c = std.tcp.connect("127.0.0.1", l.port, 3000);
                assert(c.ok, c.error);
                var events: Array<Event> = [];
                for i in 0..2 {
                    assert(!std.selector.wait_into(sel.value, events, 0).ok && len(events) == 0, "rejected");
                }
                assert(std.selector.wait_into(sel.value, events, 3000).ok, "retry");
                assert(len(events) == 1 && events[0].index == 8, "lost socket");
            }
        ''', r'''
#define SK_SELECTOR_POLL 1
#undef calloc
#undef realloc
static void *reject_create(size_t count, size_t size, const char *fn) {
    static int attempt;
    if (!strcmp(fn, "sk_selector_create") && !attempt++) return NULL;
    return meter_zero(count, size);
}
static void *reject_resize(void *p, size_t n, const char *fn) {
    static int attempt;
    if (!strcmp(fn, "sk_selector_room") && (++attempt == 1 || attempt == 3)) return NULL;
    return meter_resize(p, n);
}
#define calloc(n, s) reject_create(n, s, __func__)
#define realloc(p, n) reject_resize(p, n, __func__)
''')

    def test_large_set_interest_transitions_and_half_close(self):
        body = GROUP + '''
            for i in 0..92 {
                let j = (i * 37) % 92;
                let w = std.tcp.watch(peers[j], false, true);
                let rw = std.tcp.watch(peers[j], true, true);
                let r = std.tcp.watch(peers[j], true, false);
                assert(std.selector.update(sel, w, 200 + j).ok, "write only");
                for k in 0..2 {
                    assert(std.selector.wait_into(sel, events, 3000).ok && len(events) == 1, "ready");
                    assert(events[0].index == 200 + j && events[0].writable, "write event");
                }
                assert(std.selector.update(sel, rw, j).ok, "both");
                assert(std.selector.update(sel, r, j).ok, "read");
                assert(std.selector.wait_into(sel, events, 0).ok && len(events) == 0, "stale write");
                assert(std.selector.update(sel, rw, 300 + j).ok, "watch again");
                assert(std.tcp.shutdown_write(peers[j]).ok, "half close");
                assert(std.tcp.read(clients[j], 1, 3000).done, "EOF");
                assert(std.tcp.write(clients[j], encode_utf8("x"), 3000).ok, "response");
                assert(std.selector.wait_into(sel, events, 3000).ok && len(events) == 1, "read after shutdown");
                assert(events[0].index == 300 + j && events[0].readable && !events[0].writable, "flags");
                assert(std.tcp.read(peers[j], 1, 0).value == encode_utf8("x"), "response byte");
                assert(!std.selector.update(sel, w, j).ok, "closed side");
            }
            for j in 92..96 {
                let w = std.tcp.watch(peers[j], false, true);
                assert(std.selector.update(sel, w, j).ok, "write only");
                assert(std.tcp.shutdown_write(peers[j]).ok && !std.selector.remove(sel, w).ok, "remove");
            }
            assert(std.selector.wait_into(sel, events, 2).ok && len(events) == 0, "stale writers");
        }
        '''
        for flags in ('', '#define SK_SELECTOR_POLL 1\n'):
            with self.subTest(flags=flags):
                self.check(body, flags)

    @unittest.skipUnless(sys.platform == 'win32', 'Winsock grouped events')
    def test_grouped_poll_may_return_partial_batches_without_more_notifications(self):
        # Each call simulates a successful, incomplete WSAPoll. Once the
        # first batch has arrived no new notifications will be available.
        self.check(WAVE, hooks=PARTIAL)

    @unittest.skipUnless(sys.platform == 'win32', 'Winsock grouped events')
    def test_partial_batches_cannot_starve_a_peer_behind_a_busy_socket(self):
        # Do not consume *any* bytes before every socket has been reported.
        # 0 and 61 (and 1 and 62) share a Windows notification group.
        body = GROUP + '''
            let ids = [0, 1, 2, 3, 4, 5, 61, 62];
            for i in ids {
                assert(std.tcp.write(clients[i], encode_utf8("!"), 3000).ok, "write");
                let w = std.tcp.watch(peers[i], true, false);
                assert(std.tcp.wait_into([w], events, 3000).ok && len(events) == 1, "queued");
            }
            var seen = array_filled(96, false);
            for turn in 0..96 {
                assert(std.selector.wait_into(sel, events, 0).ok && len(events) == 1, "lost level");
                assert(events[0].readable, "wrong interest");
                seen[events[0].index] = true;
            }
            for i in ids {
                assert(seen[i], "starved by another ready socket");
                assert(std.tcp.read(peers[i], 1, 0).value == encode_utf8("!"), "byte");
            }
            assert(std.selector.wait_into(sel, events, 0).ok && len(events) == 0, "drained");
        }
        '''
        for flags in ('', '#define SK_SELECTOR_POLL 1\n'):
            with self.subTest(flags=flags):
                self.check(body, flags, hooks=PARTIAL)

    @unittest.skipUnless(sys.platform == 'win32', 'Winsock grouped events')
    def test_failed_promotion_rolls_back_events_and_registrations(self):
        for fail in ('CREATE', 'SELECT'):
            with self.subTest(fail=fail):
                self.check(WAVE, '#define REJECT_' + fail + ' 1\n', hooks=r'''
static int live_events, subscriptions, rejected;
static void verify_rollback(void) {
    if (rejected != 1 || live_events || subscriptions) abort();
}
static WSAEVENT test_create_event(void) {
    if (!live_events && atexit(verify_rollback)) abort();
#ifdef REJECT_CREATE
    if (live_events == 17) { ++rejected; return WSA_INVALID_EVENT; }
#endif
    WSAEVENT ev = WSACreateEvent();
    if (ev != WSA_INVALID_EVENT) ++live_events;
    return ev;
}
static BOOL test_close_event(WSAEVENT ev) {
    if (!WSACloseEvent(ev)) return FALSE;
    --live_events;
    return TRUE;
}
static SOCKET selected[96];
static int test_select(SOCKET fd, WSAEVENT ev, long events) {
#ifdef REJECT_SELECT
    if (events && subscriptions == 13) { ++rejected; return SOCKET_ERROR; }
#endif
    if (WSAEventSelect(fd, ev, events)) return SOCKET_ERROR;
    if (events) selected[subscriptions++] = fd;
    else for (int i = 0; i < subscriptions; ++i) {
        if (selected[i] == fd) { selected[i] = selected[--subscriptions]; break; }
    }
    return 0;
}
#define WSACreateEvent test_create_event
#define WSACloseEvent test_close_event
#define WSAEventSelect test_select
''')
