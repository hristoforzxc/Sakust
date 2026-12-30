"""Compound writes evaluate a path once and recheck it after effects."""

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from sakust.compiler import build_executable, compile_source_file
from sakust.errors import CompileError
from sakust.formatter import format_source
from sakust.source import SourceFile


ROOT = Path(__file__).resolve().parents[1]
ZIG = shutil.which(os.environ.get('SAKUST_ZIG', 'zig'))
NODE = shutil.which('node')
PROGRAM = '''
    import std.result;
    struct Stats<T> { total: T; label: String; }
    struct Row { stats: Stats<Int>; data: Array<U8>; }
    func bump<T: Number>(a: Array<Stats<T>>, n: T) {
        a[0].total += n;
        a[0].total *= n;
    }
    func at(trace: Array<Int>, n: Int) -> Int {
        push(trace, n);
        return 0;
    }
    func key(trace: Array<Int>) -> String {
        push(trace, 1);
        return join(["a", "b"], "");
    }
    func resize(a: Array<Row>, trace: Array<Int>) -> Int {
        push(trace, 3);
        for i in 0..300 { push(a, a[0]); }
        a[0].stats.total = 100;
        a[0].stats.label = "changed";
        return 5;
    }
    func rehash(t: Map<String, String>, trace: Array<Int>) -> String {
        push(trace, 2);
        clear(t);
        for i in 0..400 { t[str(i)] = str(i + 1); }
        t["ab"] = "other";
        return join(["→", "new"], "");
    }
    func detach(a: Array<Row>) -> U8 {
        a[0].data = [9];
        for i in 0..40 { let temp = join([str(i), "scratch"], ""); }
        return 3;
    }
    func update(a: Array<Row>, input: String) -> Result<Int, String> {
        a[0].stats.total += std.result.integer(input)?;
        return ::Ok(a[0].stats.total);
    }
    func main() {
        var n = 7;
        n += 3 * 2;
        n -= 1;
        n *= 5;
        n /= 3;
        n %= 6;
        assert(n == 2, "operators");
        var f = 10.5;
        f /= 2.0;
        assert(f == 5.25, "Float");
        var s: Stats<U8> = Stats<U8> { total: 1, label: "A" };
        s.total += 2;
        s.label += "B";
        var generic = [s];
        bump(generic, to_u8(3));
        assert(s.label == "AB" && s.total == 3 && generic[0].total == 18, "generic copy");
        var a = [Row { stats: Stats<Int> { total: 10, label: "start" }, data: [8] }];
        var t: Map<String, Array<Row>> = {"ab": a};
        var trace: Array<Int> = [];
        t[key(trace)][at(trace, 2)].stats.total += resize(a, trace);
        assert(len(trace) == 3 && trace[0] == 1 && trace[1] == 2 && trace[2] == 3, "order");
        assert(a[0].stats.total == 15 && a[0].stats.label == "changed", "old value or sibling");
        let saved = a[0].data;
        t["ab"][0].data[0] -= detach(a);
        assert(saved[0] == 5 && a[0].data[0] == 9, "saved owner");
        clear(trace);
        var labels: Map<String, String> = {"ab": join(["o", "ld"], "")};
        labels[key(trace)] += rehash(labels, trace);
        assert(labels["ab"] == "old→new" && labels["12"] == "13", "saved text and key");
        assert(len(trace) == 2 && trace[0] == 1 && trace[1] == 2, "single lookup");
        var raw = [bytes_from([0, 255])];
        raw[0] += raw[0];
        assert(raw[0] == bytes_from([0, 255, 0, 255]), "bytes");
        var m: Map<Int, U32> = {0: 8};
        m[0] *= 11;
        m[0] /= 4;
        m[0] %= 6;
        assert(m[0] == 4, "integer map");
        match update(a, "no") {
            Ok(v) { assert(false, "accepted"); }
            Err(e) { assert(a[0].stats.total == 15, "partial update"); }
        }
        match update(a, "7") {
            Ok(v) { print(v); }
            Err(e) { assert(false, e); }
        }
        var word = "";
        for i in 0..300 { word += "x"; }
        assert(len(word) == 300, "growth");
    }
'''


class CompoundTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='sakust compound ')
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def compile(self, text):
        path = self.root / 'main.sak'
        path.write_text(text, 'utf-8')
        return compile_source_file(path)

    def build(self, text):
        try:
            app = self.compile(text)
        except CompileError as error:
            self.fail(error.format())
        unit, exe = self.root / 'updates.c', self.root / 'updates.exe'
        unit.write_text('#define SK_GC_STRESS 1\n' + app.emit_c(), 'ascii')
        app.link(unit, exe, 'native', ())
        return exe

    def test_order_aliases_relocation_gc_and_early_return(self):
        run = subprocess.run([self.build(PROGRAM)], capture_output=True, timeout=20)
        self.assertEqual((run.returncode, run.stdout, run.stderr), (0, b'22\n', b''))

    @unittest.skipUnless(ZIG and NODE, 'need Zig and Node for WASI')
    def test_checked_updates_on_wasm32(self):
        app = build_executable(self.compile(PROGRAM), self.root / 'updates.wasm', 'wasm32-wasi')
        run = subprocess.run([NODE, '--no-warnings', ROOT / 'tests/wasi.cjs', app], capture_output=True, timeout=20)
        self.assertEqual((run.returncode, run.stdout, run.stderr), (0, b'22\n', b''))

    def test_bounds_before_rhs_and_after_mutation_and_arithmetic_failures(self):
        exe = self.build('''
            func empty(a: Array<Int>) -> Int { clear(a); print(1); return 2; }
            func remove(m: Map<Int, Int>) -> Int { map_remove(m, 0); print(2); return 3; }
            func main() {
                var a = [1];
                var m: Map<Int, Int> = {0: 3};
                let op = arg_at(0);
                if op == "bad" { a[-1] += empty(a); }
                if op == "missing" { m[1] += remove(m); }
                if op == "short" { a[0] += empty(a); }
                if op == "removed" { m[0] += remove(m); }
                if op == "large" { a[0] += 9223372036854775807; }
                if op == "zero" { m[0] /= 0; }
                if op == "rem" { m[0] %= 0; }
                if op == "mul" { var u: Array<U32> = [4294967295]; u[0] *= 4294967295; }
                if op == "small" { var u: U8 = 0; u -= 1; }
            }
        ''')
        for name, output, error in [
            ('bad', b'', b'Array index out of bounds'), ('short', b'1\n', b'Array index out of bounds'),
            ('missing', b'', b'Map key not found'), ('removed', b'2\n', b'Map key not found'),
            ('large', b'', b'Int addition overflow'), ('zero', b'', b'division by zero'),
            ('rem', b'', b'division by zero'), ('mul', b'', b'U32 multiplication overflow'), ('small', b'', b'U8'),
        ]:
            with self.subTest(name=name):
                run = subprocess.run([exe, name], capture_output=True, timeout=10)
                self.assertEqual((run.returncode, run.stdout), (70, output), run.stderr)
                self.assertIn(error, run.stderr)

    def test_types_mutability_and_privacy(self):
        for code, error in [
            ('let x = 1; x += 1;', 'immutable'), ('let a = [1]; a[0] -= 2;', 'immutable'),
            ('let r = make(); r.n += 1;', 'immutable'), ('make().n += 2;', 'start with a variable'),
            ('var x = 1; x *= 0.5;', 'Int'), ('var a = [true]; a[0] -= false;', 'numeric'),
            ('var a = [1.0]; a[0] %= 1.0;', 'requires Int'), ('var x = "a"; x *= "b";', 'numeric'),
            ('var r = make(); r.n += 256;', 'U8'), ('var x = 1; x + 1 += 2;', 'assignment target'),
            ('var x = 1; let y = x += 2;', "expected ';'"),
        ]:
            with self.subTest(code=code), self.assertRaisesRegex(CompileError, error):
                self.compile('struct R { n: U8; } func make() -> R { return R { n: 0 }; } func main(){' + code + '}')
        (self.root / 'hidden.sak').write_text('''
            struct Inner { n: Int; }
            pub struct Outer { item: Inner; }
            pub func make() -> Outer { return Outer { item: Inner { n: 1 } }; }
        ''', 'utf-8')
        with self.assertRaisesRegex(CompileError, 'private'):
            self.compile('import hidden; func main() { var r = [hidden.make()]; r[0].item.n += 1; }')

    def test_formatter_and_optimizations(self):
        path = self.root / 'main.sak'
        src = 'func main(){var a=[2];a[0]+=\n1;a[0]-=-1;a[0]*=2;a[0]/=2;a[0]%=3;}'
        formatted = format_source(SourceFile(path, src))
        self.assertIn('a[0] +=\n        1;', formatted)
        for line in ('a[0] -= -1;', 'a[0] *= 2;', 'a[0] /= 2;', 'a[0] %= 3;'):
            self.assertIn(line, formatted)
        self.assertEqual(format_source(SourceFile(path, formatted)), formatted)
        code = self.compile('''
            func add(m: Map<Int, Int>, key: Int) { m[key] += 1; }
            func main() { var m: Map<Int, Int> = {0: 3}; add(m, 0); print(m[0]); }
        ''').emit_c()
        body = code.split('sk_fn_3_add(')[2].split('\n}')[0]
        self.assertEqual(body.count('sk_map_change('), 1)
        self.assertNotIn('sk_map_index(', body)
        short = 'func main() { var s = ""; for i in 0..15 { s += "abc"; } print(s); }'
        self.assertEqual(self.compile(short).emit_c(), self.compile(short.replace('s +=', 's = s +')).emit_c())
