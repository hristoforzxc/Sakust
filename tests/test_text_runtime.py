import subprocess
import tempfile
import unittest
from pathlib import Path

from sakust.compiler import build_executable, compile_source_file
from sakust.native import compile_c_file


class TextRuntimeTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.exe = self.root / 'main.exe'

    def compile(self, text):
        path = self.root / 'main.sak'
        path.write_text(text, encoding='utf-8')
        return compile_source_file(path)

    def run_ok(self, *args):
        result = subprocess.run([self.exe, *args], capture_output=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def test_printing_short_rows_has_bounded_heap_use(self):
        program = self.compile('''
            func main() {
                for i in 0..2048 { print("row=" + str(i) + "," + str(-i)); }
            }
        ''')
        # Supply a small allocation budget to the generated C, excluding libc internals.
        # The budget permits startup but fails on per-row number/concat allocations.
        c = self.root / 'budget.c'
        c.write_text('''
            #include <stdlib.h>
            static void *limited(size_t bytes) {
                static unsigned calls;
                return ++calls > 64 ? NULL : malloc(bytes);
            }
            #define malloc limited
        ''' + program.emit_c(), encoding='ascii')
        compile_c_file(c, self.exe)
        self.assertEqual(self.run_ok(), ''.join(f'row={i},{-i}\n' for i in range(2048)).encode())

    def test_nested_print_preserves_order_slices_and_full_int_range(self):
        program = self.compile('''
            func trace(v: Int) -> Int { print(v); return v; }
            func main() {
                let part = slice(".ёж.", 1, 5);
                let high = str(9223372036854775807);
                let low = str(-9223372036854775808);
                print(part + (str(trace(1)) + ":" + str(trace(2))) + high + low);
                print(str(-9223372036854775808) + "=" + str(9223372036854775807));
                print("" + arg_at(0) + ("" + part) + str(0));
                print("" + "");
            }
        ''')
        build_executable(program, self.exe)
        for n in (0, 1, 505, 511, 512, 4097):
            value = 'x' * n
            with self.subTest(n=n):
                self.assertEqual(self.run_ok(value), (
                    '1\n2\nёж1:29223372036854775807-9223372036854775808\n'
                    '-9223372036854775808=9223372036854775807\n' + value + 'ёж0\n\n').encode())

    def test_print_must_not_emit_a_prefix_when_the_last_operand_fails(self):
        build_executable(self.compile('''
            func main() { print("before"); print("hidden" + str(1 / arg_count())); }
        '''), self.exe)
        run = subprocess.run([self.exe], capture_output=True, timeout=15)
        self.assertEqual((run.returncode, run.stdout), (70, b'before\n'))
        self.assertIn(b'division by zero', run.stderr)

    def test_map_accumulation_rehashes_and_evaluates_mutating_calls_in_order(self):
        build_executable(self.compile('''
            func overwrite_cat(m: Map<String, Int>, n: Int) -> Int {
                print(n);
                m["cat"] = n;
                return 1;
            }
            func bump<K>(m: Map<K, Int>, key: K, amount: Int) {
                m[key] = get_or(m, key, 3) + amount;
            }
            func main() {
                var m: Map<String, Int> = {};
                let k = slice("scats", 1, 4);
                m[k] = get_or(m, k, overwrite_cat(m, 8)) + 2;
                print(m[k]);
                m[k] = get_or(m, k, 0) + overwrite_cat(m, 50);
                print(m[k]);
                let other = "dog";
                m[k] = get_or(m, other, 20) + 1;
                let src = {"cat": 41};
                m[k] = get_or(src, k, 0) + 1;
                print(m[k]);
                for i in 0..3000 { bump(m, str(i), i); }
                for i in 0..3000 { bump(m, str(i), -i); }
                var total = 0;
                for key, count in m { total = total + count; }
                print(total);
                print(len(m));
                var a = {false: 10};
                bump(a, true, 5);
                bump(a, false, -6);
                print(a[true] + a[false]);
                var b: Map<Int, Int> = {};
                for i in 0..2000 { bump(b, -i, i); }
                bump(b, -19, 7);
                print(b[-19]);
            }
        '''), self.exe)
        self.assertEqual(self.run_ok(), b'8\n10\n50\n11\n42\n9042\n3001\n12\n29\n')

    def test_map_accumulation_checks_overflow_on_both_paths(self):
        build_executable(self.compile('''
            func main() {
                let key = arg_at(0);
                var m = {"existing": 9223372036854775807};
                m[key] = get_or(m, key, 9223372036854775807) + 1;
            }
        '''), self.exe)
        for key in ('existing', 'missing'):
            with self.subTest(key=key):
                run = subprocess.run([self.exe, key], capture_output=True, timeout=15)
                self.assertEqual(run.returncode, 70, run.stderr)
                self.assertIn(b'addition overflow', run.stderr)

    def test_word_keys_match_plain_map_operations_across_rehashes_and_repeated_hits(self):
        build_executable(self.compile('''
            func before(m: Map<String, Int>, key: String) -> Int {
                m[key] = get_or(m, key, 0) + 1;
                return 0;
            }
            func main() {
                let text = read_stdin();
                var m: Map<String, Int> = {"A": 10};
                for word in words(text) { m[word] = get_or(m, word, 3) + 2; }
                for word in words(text) { m[word] = get_or(m, word, before(m, word)) + 1; }
                for name, count in m { print(name + ":" + str(m[name])); }
            }
        '''), self.exe)
        words = ['A', 'café', 'ёж', 'a\u00a0b', '🎲', 'x' * 160] + [str(i) for i in range(2000)]
        data = (' \f\v' + '\t'.join(words + words[::-1]) + '\r\nA').encode()
        expected = ''.join(f'{word}:{22 if word == "A" else 11}\n' for word in words)
        self.assertEqual(subprocess.check_output([self.exe], input=data, timeout=10), expected.encode())
