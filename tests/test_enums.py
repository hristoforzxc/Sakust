"""Closed variants: checked construction, exhaustive branches and active GC roots."""

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from sakust.compiler import build_executable, compile_source_file
from sakust.source import CompileError


ROOT = Path(__file__).resolve().parents[1]
ZIG = shutil.which(os.environ.get('SAKUST_ZIG', 'zig'))
NODE = shutil.which('node')


class EnumTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory(prefix='sakust variants ')
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)

    def compile(self, text):
        source = self.root / 'main.sak'
        source.write_text(text, encoding='utf-8')
        return compile_source_file(source)

    def output(self, text):
        try:
            program = self.compile(text)
        except CompileError as error:
            self.fail(error.format())
        source = self.root / 'generated.c'
        source.write_text('#define SK_GC_STRESS 1\n' + program.emit_c(), encoding='ascii')
        exe = self.root / 'app.exe'
        program.link(source, exe, 'native', ())
        p = subprocess.run([exe], capture_output=True, timeout=10)
        self.assertEqual((p.returncode, p.stderr), (0, b''), p.stderr)
        return p.stdout

    def test_one_evaluation_payload_scope_and_returns_in_any_order(self):
        got = self.output('''
            enum Reading { Missing; Value(Int); Invalid(String); }
            func read(x: Int) -> Reading {
                print(x);
                if x < 0 { return Reading::Invalid(copy_text("negative")); }
                if x == 0 { return Reading::Missing; }
                return Reading::Value(x + 2);
            }
            func report(x: Int) -> String {
                match read(x) {
                    Invalid(x) { return x; }
                    Value(x) { return str(x); }
                    Missing { return "missing"; }
                }
            }
            func main() { for n in [1, -1, 0] { print(report(n)); } }
        ''')
        self.assertEqual(got, b'1\n3\n-1\nnegative\n0\nmissing\n')

    def test_loop_exits_cleanup_and_changes_to_loop_counter(self):
        got = self.output('''
            enum Step { Next; Stop; Add(Int); }
            func step(n: Int) -> Step {
                if n == 1 { return Step::Next; }
                if n > 3 { return Step::Stop; }
                return Step::Add(n);
            }
            func main() {
                var i = 0;
                while i < 10 {
                    i = i + 1;
                    defer print(i);
                    match step(i) {
                        Next { defer print("skip"); continue; }
                        Add(n) { defer print(n + 10); }
                        Stop { defer print("stop"); break; }
                    }
                    print("body");
                }
                var k = 0;
                while k < 9 {
                    k = k + 1;
                    match step(k) { Add(n) { k = 12; } Next {} Stop {} }
                }
                print(k);
            }
        ''')
        self.assertEqual(got, b'skip\n1\n12\nbody\n2\n13\nbody\n3\nstop\n4\n12\n')

    def test_match_snapshot_survives_overwrite_collection_and_deferred_call(self):
        got = self.output('''
            enum Row<T> { Number(Int); Text(T); Empty; }
            func keep<T>(item: T) -> Row<T> { return Row<T>::Text(item); }
            func churn() { for i in 0..30 { copy_text("temporary"); } }
            func main() {
                var value = keep(slice(copy_text("!live?"), 1, 5));
                var cells = {"a": value, "b": Row<String>::Number(123)};
                value = Row<String>::Empty;
                churn();
                match cells["a"] {
                    Number(n) { print(n); }
                    Empty { print("wrong"); }
                    Text(t) {
                        cells["a"] = value;
                        defer print(t); defer churn(); churn(); print(t);
                    }
                }
                match cells["b"] { Text(t) {} Empty {} Number(n) { print(n); } }
            }
        ''')
        self.assertEqual(got, b'live\nlive\n123\n')

    def test_generics_across_modules_nested_variants_and_recursive_arrays(self):
        (self.root / 'data.sak').write_text('''
            pub enum Node<T> { Leaf(T); Branch(Array<Node<T>>); }
            pub func leaf<T>(x: T) -> Node<T> { return Node<T>::Leaf(x); }
            pub func first<T>(n: Node<T>, fallback: T) -> T {
                match n {
                    Leaf(v) { return v; }
                    Branch(xs) {
                        if len(xs) == 0 { return fallback; }
                        return first(xs[0], fallback);
                    }
                }
            }
        ''', encoding='utf-8')
        got = self.output('''
            import data;
            struct Local { name: String; }
            enum Box<T> { Wrap(T); }
            func main() {
                let single = data.leaf(Local { name: copy_text("local") });
                let v = data.Node<Local>::Branch([single]);
                print(data.first(v, Local { name: "?" }).name);
                let empty = Node<String>::Branch([]);
                print(data.first(empty, "fallback"));
                let boxes = [Box<data.Node<Int>>::Wrap(data.leaf(42))];
                match boxes[0] {
                    Wrap(n) { match n { Branch(xs) {} Leaf(v) { print(v); } } }
                }
            }
        ''')
        self.assertEqual(got, b'local\nfallback\n42\n')

    def test_parallel_transfer_marks_only_active_payload_and_checks_all_cases(self):
        got = self.output('''
            enum Input { IntValue(Int); Skip; }
            enum Output { ArrayValue(Array<String>); Count(Int); }
            func convert(x: Input) -> Output {
                match x {
                    Skip { return Output::Count(17); }
                    IntValue(n) { return Output::ArrayValue(["id=" + str(n)]); }
                }
            }
            func main() {
                let xs = [Input::IntValue(3), Input::Skip, Input::IntValue(4), Input::Skip];
                let rows = parallel_map(xs, 2, convert);
                for r in rows {
                    copy_text("pressure");
                    match r { Count(n) { print(n); } ArrayValue(a) { print(a[0]); } }
                }
            }
        ''')
        self.assertEqual(got, b'id=3\n17\nid=4\n17\n')
        with self.assertRaisesRegex(CompileError, 'cannot share Array'):
            self.compile('''
                enum Hidden<T> { Safe; Unsafe(T); }
                func work(x: Hidden<Array<Int>>) -> Int { return 0; }
                func main() { parallel_map([Hidden<Array<Int>>::Safe], 2, work); }
            ''')
        with self.assertRaisesRegex(CompileError, 'worker cannot call.*print'):
            self.compile('''
                enum Flag { Yes; No; }
                func work(x: Flag) -> Int {
                    match x { Yes { return 1; } No { defer print(0); return 0; } }
                }
                func main() { parallel_map([Flag::Yes], 1, work); }
            ''')

    def test_contextual_variants_use_the_expected_type_even_with_overlapping_names(self):
        (self.root / 'items.sak').write_text('''
            pub enum Cell<T> { Value(T); Empty; }
            pub func make<T>(x: T) -> Cell<T> { return ::Value(x); }
            pub func use(cell: Cell<String>) -> String {
                match cell { Value(v) { return v; } Empty { return "-"; } }
            }
        ''', encoding='utf-8')
        self.assertEqual(self.output('''
            import items;
            import std.result;
            enum Cell { Value(Bool); Empty; }
            struct Row { id: Cell; value: items.Cell<String>; }
            func wrap<T>(s: items.Cell<T>) -> items.Cell<items.Cell<T>> { return ::Value(s); }
            func parse(text: String) -> Result<items.Cell<Int>, String> {
                if text == "" { return ::Ok(::Empty); }
                return ::Ok(::Value(std.result.integer(text)?));
            }
            func main() {
                var r = Row { id: ::Value(true), value: ::Empty };
                match r.id { Value(v) { print(v); } Empty {} }
                r.value = ::Value(copy_text("one"));
                var a: Array<items.Cell<String>> = [r.value, ::Empty];
                push(a, ::Value("three"));
                a[1] = ::Value("two");
                var m: Map<Int, items.Cell<String>> = {0: ::Value("old")};
                m[0] = ::Empty;
                for x in a { print(items.use(x)); }
                print(items.use(m[0]));
                print(items.use(::Value("four")));
                let nested = wrap<String>(::Value("five"));
                match nested { Value(v) { print(items.use(v)); } Empty {} }
                for v in [items.make("six"), ::Empty] { print(items.use(v)); }
                for text in ["12", "", "X"] {
                    match parse(text) {
                        Ok(c) { match c { Empty { print("empty"); } Value(n) { print(n); } } }
                        Err(s) { print(s); }
                    }
                }
            }
        '''), b'true\none\ntwo\nthree\n-\nfour\nfive\nsix\n-\n12\nempty\ninvalid decimal Int\n')

    def test_contextual_variant_needs_an_enum_context_and_checks_its_payload(self):
        header = 'enum A { Value(Int); Empty; } enum B { Other; } func id<T>(x:T) -> T {return x;} func main(){ '
        for statement, message in [
            ('let a = ::Empty;', 'cannot infer the enum type'),
            ('let b = [::Empty, A::Value(5)];', 'cannot infer the enum type'),
            ('let a: A = id(::Empty);', 'cannot infer the enum type'),
            ('let a: Int = ::Value(1);', 'requires an enum, found Int'),
            ('let a: B = ::Empty;', "unknown variant 'Empty' on enum 'B'"),
            ('let a: A = ::Value(false);', 'expected Int, found Bool'),
            ('let a: A = ::Value;', 'requires a payload'),
            ('let a: A = ::Empty(3);', 'has no payload'),
        ]:
            with self.subTest(statement=statement), self.assertRaisesRegex(CompileError, message):
                self.compile(header + statement + '}')

    def test_invalid_patterns_and_construction_are_compile_errors(self):
        header = 'enum Item { Empty; Some(Int); } func main() { let x = Item::Empty; '
        for stmt, error in [
            ('match x { Empty {} }', 'missing.*Some'),
            ('match x { Some(i) {} Empty {} Empty {} }', 'duplicate.*Empty'),
            ('match x { Other {} }', 'unknown variant.*Other'),
            ('match x { Empty(v) {} Some(i) {} }', 'Empty.*no payload'),
            ('match x { Empty {} Some {} }', 'Some.*binding'),
            ('match x { Empty {} Some(v) { v = 4; } }', 'immutable'),
            ('match x { Empty {} Some(v) {} } print(v);', 'unknown variable'),
            ('match 3 { Empty {} }', 'match requires an enum'),
            ('let y = Item::Other;', 'unknown variant.*Other'),
            ('let y = Item::Some;', 'Some.*payload'),
            ('let y = Item::Empty(1);', 'Empty.*no payload'),
            ('let y = Item::Some(false);', 'expected Int, found Bool'),
            ('let y = Item {Some: 3};', 'enum.*constructor'),
            ('let y = x.Some;', 'match'), ('var y = x; y.Some = 1;', 'match'),
        ]:
            with self.subTest(stmt=stmt), self.assertRaisesRegex(CompileError, error):
                self.compile(header + stmt + '}')

    def test_declarations_and_incomplete_returns_are_rejected_even_when_unused(self):
        for decl, error in [
            ('enum E {}', 'at least one variant'),
            ('enum E { A; A(Int); }', 'duplicate variant'),
            ('enum E { A(Unit); }', 'payload.*Unit'),
            ('enum E { Next(E); }', 'recursive value type'),
            ('enum E<T> { Next(Array<E<Array<T>>>); }', 'grow type arguments'),
            ('struct E { a: Int; } func f() { E::a(3); }', 'requires an enum'),
            ('enum E { A; B; } func f(e: E) -> Int { match e { A { return 1; } B {} } }', 'may finish'),
            ('enum E<T> { A; B(T); } func f<T>(x: E<T>) { match x { A {} } }', 'missing.*B'),
            ('enum E { A; } func f() { match E::A { A { break; } } }', 'inside a loop'),
        ]:
            with self.subTest(decl=decl), self.assertRaisesRegex(CompileError, error):
                self.compile(decl + ' func main() {}')

    def test_private_payload_cannot_be_constructed_or_extracted_across_modules(self):
        (self.root / 'api.sak').write_text('''
            struct Secret { id: Int; }
            pub enum Token { Data(Array<Secret>); None; }
            pub func read() -> Token { return Token::Data([]); }
        ''', encoding='utf-8')
        for stmt in ['api.Token::Data([]);', 'let t: api.Token = ::Data([]);',
                     'match api.read() { Data(xs) { print(len(xs)); } None {} }']:
            with self.subTest(stmt=stmt), self.assertRaisesRegex(CompileError, "'Secret' is private"):
                self.compile('import api; func main() { ' + stmt + ' }')

    def test_contextual_names_still_work_as_calls_and_bindings(self):
        got = self.output('''
            func match(n: Int) -> Int { return n + 1; }
            enum Flag { On; Off; }
            func main() {
                var enum = 0; let match = Flag::On;
                match(3); enum = match(enum);
                match (match) { On { print(enum); } Off {} }
            }
        ''')
        self.assertEqual(got, b'1\n')

    def test_postfix_match_subjects_and_ordinary_match_indexing(self):
        got = self.output('''
            enum Op { Add(Int); }
            struct Box { next: Op; }
            func match(n: Int) -> Box { return Box {next: Op::Add(n)}; }
            func main() {
                var match = [Op::Add(0)];
                match[0] = Op::Add(1);
                match (match)[0] { Add(n) { print(n); } }
                match [Op::Add(2)][0] { Add(n) { print(n); } }
                match {1: Op::Add(3)}[1] { Add(n) { print(n); } }
                match (match(4)).next { Add(n) { print(n); } }
                match(5).next;
                match[0];
            }
        ''')
        self.assertEqual(got, b'1\n2\n3\n4\n')

    def test_standard_option_and_result_do_not_use_sentinels(self):
        got = self.output('''
            import std.option;
            import std.result;
            func main() {
                let xs = [0, 9];
                for i in [-1, 0, 1, 2] {
                    match std.option.at(xs, i) { Some(n) { print(n); } None { print("absent"); } }
                }
                let m = {"yes": false};
                print(std.option.unwrap_or(std.option.get(m, "yes"), true));
                print(std.option.unwrap_or(std.option.get(m, "no"), true));
                for text in ["-9223372036854775808", "0", "", "9223372036854775808"] {
                    match std.result.integer(text) { Err(err) { print(err); } Ok(n) { print(n); } }
                }
                let first = std.result.collect([Result<String, Int>::Ok(""), Result<String, Int>::Err(0),
                                                Result<String, Int>::Err(42)]);
                match first { Ok(v) { print("wrong"); } Err(n) { print(n); } }
                let ok = std.result.collect([std.result.integer("2"), std.result.integer("-8")]);
                match ok { Ok(v) { print(v[0] - v[1]); } Err(e) { print(e); } }
                let empty: Array<Result<Int, String>> = [];
                match std.result.collect(empty) { Ok(v) { print(len(v)); } Err(e) { print(e); } }
                match std.result.decimal("-2.5e1") { Ok(v) { assert(v == -25.0, "decimal"); } Err(e) { print(e); } }
                match std.result.decimal("1e400") { Err(e) { print(e); } Ok(v) { print(v); } }
            }
        ''')
        self.assertEqual(got, b'absent\n0\n9\nabsent\nfalse\ntrue\n-9223372036854775808\n0\n'
                              b'invalid decimal Int\nInt parsing overflow\n0\n10\n0\nFloat parsing overflow\n')

    @unittest.skipUnless(ZIG and NODE, 'requires Zig and Node.js WASI')
    def test_wasi_replays_ledger_and_rejects_invalid_variant(self):
        project = ROOT / 'examples/ledger'
        wasm = build_executable(compile_source_file(project), self.root / 'ledger.wasm', 'wasm32-wasi')
        command = [NODE, '--no-warnings', ROOT / 'tests/wasi.cjs', wasm]
        events = (project / 'events.jsonl').read_bytes().rstrip() + b'\n'
        expected = (project / 'expected.jsonl').read_bytes()
        ok = subprocess.run(command, input=events * 2, capture_output=True, timeout=20)
        self.assertEqual((ok.returncode, ok.stdout, ok.stderr), (0, expected, b''))
        bad = subprocess.run(command, input=events + b'{"id":"x","item":"a","delta":0}',
                             capture_output=True, timeout=20)
        self.assertEqual((bad.returncode, bad.stdout, bad.stderr), (1, b'', b'line 5: zero delta\n'))
