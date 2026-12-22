import subprocess
import tempfile
import unittest
from pathlib import Path

from sakust.compiler import build_executable, compile_source_file
from sakust.errors import CompileError


class GenericCallTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def compile(self, text):
        source = self.root / 'main.sak'
        source.write_text(text, encoding='utf-8')
        return compile_source_file(source)

    def output(self, text):
        program = self.compile(text)
        exe = build_executable(program, self.root / 'generic.exe')
        return subprocess.check_output([exe], timeout=10)

    def test_explicit_arguments_guide_empty_collections_and_reuse_inferred_instances(self):
        program = self.compile('''
            import std.queue;
            struct Job { id: Int; }
            func identity<T>(x: T) -> T { return x; }
            func empty<T>() -> Array<T> { return []; }
            func forward<T>() -> Array<T> { return empty<T>(); }
            func main() {
                let jobs = std.queue.empty<Job>();
                std.queue.add(jobs, Job { id: 41 });
                var rows = forward<Map<String, Array<Job>>>();
                push(rows, identity<Map<String, Array<Job>>>({}));
                var lookup = rows[0];
                lookup["a"] = identity<Array<Job>>([]);
                var values = lookup["a"];
                push(values, std.queue.take(jobs));
                let x = identity(rows[0]["a"]);
                if identity<Int>(x[0].id) < 42 { print(x[0].id); }
                let a = 3; let b = 4;
                print(a < b && b > (a));
            }
        ''')
        names = [s.declaration.name for s in program.checked.signatures.values()
                 if s.declaration.specialization_of == 'identity']
        self.assertCountEqual(names, ['identity<Array<Job>>', 'identity<Map<String, Array<Job>>>', 'identity<Int>'])
        exe = build_executable(program, self.root / 'nested.exe')
        self.assertEqual(subprocess.check_output([exe], timeout=10), b'41\ntrue\n')

    def test_numeric_and_equality_constraints_across_modules(self):
        (self.root / 'math.sak').write_text('''
            pub func largest<T: Number>(a: T, b: T) -> T { if a > b { return a; } return b; }
            pub func same<T: Equatable>(a: T, b: T) -> Bool { return a == b; }
            pub func sum<T: Number>(xs: Array<T>, initial: T) -> T {
                var total = initial;
                for x in xs { total = total + x; }
                return total;
            }
        ''', encoding='utf-8')
        self.assertEqual(self.output('''
            import math;
            func magnitude<N: Number>(x: N) -> N { return math.largest<N>(x, -x); }
            func positive<N: Number>(x: N) -> Bool { return math.same(magnitude(x), x); }
            func main() {
                print(magnitude(-7));
                print(positive(-2.5));
                print(math.sum([1.5, 2.0], 0.5));
                print(math.same("a" + "b", "ab"));
                print(math.same<Bool>(true, false));
                print(math.sum<Int>([], 42));
            }
        '''), b'7\nfalse\n4\ntrue\nfalse\n42\n')

    def test_two_comparisons_are_not_one_call_with_two_type_arguments(self):
        self.assertEqual(self.output('''
            struct Item { n: Int; }
            func both(x: Bool, y: Bool) -> Bool { return x && y; }
            func second<A, B>(x: A, y: B) -> B { return y; }
            func test(a: Int, b: Int) { print(both(a<b,b>(a))); }
            func main() {
                let a = 1; let b = 2;
                print(both(a < b, b > (a)));
                let items = [a<b, b>(a)];
                print(items[1]);
                let x = Item { n: 1 };
                print(both(x.n < b, b > (x.n)));
                test(b, a);
                print(second<Item, Item>(x, x).n);
            }
        '''), b'true\ntrue\ntrue\nfalse\n1\n')

    def test_invalid_bindings_even_inside_unused_template(self):
        for text, error in [
            ('func f<T>() -> Array<T> { return []; } func main() { f(); }', 'cannot infer'),
            ('func f<T>(x: T) {} func main() { f<Int, Bool>(1); }', 'expects 1 type argument'),
            ('func f() {} func main() { f<Int>(); }', 'not generic'),
            ('func main() { len<Int>([]); }', 'not generic'),
            ('func f<T>(x: T) {} func main() { f<Unknown>(1); }', 'unknown type'),
            ('func f<T>(x: T) {} func main() { f<Unit>(print(1)); }', 'Unit'),
            ('func f<T>(x: T) {} func main() { f<String>(1); }', 'expected String, found Int'),
            ('func f<T: Missing>(x: T) {} func main() {}', 'unknown constraint'),
            ('func f<T: Number>(x: T) {} func main() { f("bad"); }', 'does not satisfy Number'),
            ('func f<T: Number>(x: T) {} func g<T>(x: T) { f(x); } func main() {}', 'does not satisfy Number'),
            ('func f<T: Equatable>(x: T) {} func main() { f([1]); }', 'does not satisfy Equatable'),
            ('func f<T: Number>(x: T) -> T { return x % x; } func main() {}', 'requires Int'),
            ('func f<T>() -> Array<T> { f<Array<T>>(); return []; } func main() {}', 'grow type arguments'),
        ]:
            with self.subTest(text=text), self.assertRaisesRegex(CompileError, error):
                self.compile(text)

    def test_constrained_integer_operations_keep_overflow_checks(self):
        program = self.compile('''
            func double<T: Number>(x: T) -> T { return x + x; }
            func main() { print(double(4611686018427387904)); }
        ''')
        exe = build_executable(program, self.root / 'overflow.exe')
        result = subprocess.run([exe], capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 70)
        self.assertIn(b'addition overflow', result.stderr)
