import json
import math
import random
import statistics
import subprocess
import tempfile
import unittest
from pathlib import Path

from sakust.compiler import build_executable, compile_source_file
from sakust.errors import CompileError
from sakust.native import compile_c_file


ROOT = Path(__file__).resolve().parents[1]
PROJECT = ROOT / 'examples/metrics'


class DataToolTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.exe = self.root / 'main.exe'

    def compile(self, text):
        path = self.root / 'check.sak'
        path.write_text(text, encoding='utf-8')
        return compile_source_file(path)

    def test_stable_sort_permutation_aliases_and_binary_search(self):
        build_executable(self.compile('''
            import std.sort;
            func main() {
                var keys = lines(read_stdin());
                let order = std.sort.indices(keys);
                for index in order { print(index); }
                let copy = std.sort.sorted(keys);
                print(keys[0]);
                let alias = keys;
                std.sort.sort(keys);
                print(join(alias, "|"));
                print(join(copy, "|"));
                for s in ["", "aa", "z", "ё", "😀😀"] { print(std.sort.lower_bound(copy, s)); }
                var empty: Array<Int> = [];
                std.sort.sort(empty);
                print(std.sort.lower_bound(empty, 1));
                var nums = [3, 1, 1, -3, 6, 5, 2];
                std.sort.sort(nums);
                for n in nums { print(n); }
                print(std.sort.lower_bound(nums, 1));
                let floats = std.sort.sorted([2.5, -7.25, -0.5]);
                print(floats[0]);
                print("a" <= "a" && "a" < "ab" && "ё" >= "я" && "😺" > "ё");
            }
        '''), self.exe)
        import bisect
        rng = random.Random(701)
        keys = ['z', 'a', 'aa', 'A', '', 'а', 'ё', 'ё', '😀', '☃', '😺', '中']
        values = rng.choices(keys, k=10003)
        ordered = sorted(values)
        want = list(map(str, sorted(range(len(values)), key=values.__getitem__)))
        want += [values[0], '|'.join(ordered), '|'.join(ordered)]
        want += [str(bisect.bisect_left(ordered, s)) for s in ['', 'aa', 'z', 'ё', '😀😀']]
        want += ['0', '-3', '1', '1', '2', '3', '5', '6', '1', '-7.25', 'true']
        run = subprocess.run([self.exe], input=('\n'.join(values) + '\n').encode(), capture_output=True, timeout=15)
        self.assertEqual((run.returncode, run.stderr), (0, b''))
        self.assertEqual(run.stdout, ('\n'.join(want) + '\n').encode())

    def test_ordering_cannot_be_used_without_an_ordering_constraint(self):
        for declaration, error in [
            ('func f(x: Bool) { std.sort.sorted([x]); }', 'does not satisfy Ordered'),
            ('func f<T: Equatable>(x: T) { std.sort.sorted([x]); }', 'does not satisfy Ordered'),
            ('func f<T: Ordered>(x: T) { let a = x + x; }', 'requires numeric'),
        ]:
            with self.subTest(declaration=declaration), self.assertRaisesRegex(CompileError, error):
                self.compile('import std.sort; ' + declaration + ' func main() {}')

    def test_metrics_matches_python_statistical_reference_and_preserves_unicode_keys(self):
        build_executable(compile_source_file(PROJECT), self.exe)
        rng = random.Random(37)
        groups = {'': [], 'M': [], 'm': [], 'ёж': [], 'a"\\\nx': [], '🦊': []}
        rows = []
        for i in range(4000):
            key = rng.choice(list(groups))
            value = rng.randint(-9000, 9000) / 8
            groups[key].append(value)
            rows.append(json.dumps({'group': key, 'value': value, 'data': [None, True]}, ensure_ascii=i % 2 == 0))
        source = '\r\n'.join(rows).encode()
        run = subprocess.run([self.exe], input=source, capture_output=True, timeout=20)
        self.assertEqual((run.returncode, run.stderr), (0, b''))
        records = [json.loads(line) for line in run.stdout.splitlines()]
        self.assertEqual([r['group'] for r in records], sorted(groups))
        for record in records:
            xs = groups[record['group']]
            self.assertEqual((record['count'], record['min'], record['max']), (len(xs), min(xs), max(xs)))
            self.assertTrue(math.isclose(record['mean'], statistics.fmean(xs), abs_tol=1e-10))
        for data, line, reason in [(b'[]', 1, b'group'), (b'{"group":5}', 1, b'group'),
                                   (b'{"group":"x","value":"5"}', 1, b'value'),
                                   (b'{"group":"x","value":1e500}', 1, b'overflow'),
                                   (b'{"group":"x","value":1}\n{', 2, b'JSON'),
                                   (b'\xff', 1, b'UTF-8'), (b'\n', 1, b'JSON')]:
            with self.subTest(data=data):
                run = subprocess.run([self.exe], input=data, capture_output=True, timeout=15)
                self.assertEqual((run.returncode, run.stdout), (1, b''))
                self.assertIn(b'line %d:' % line, run.stderr)
                self.assertIn(reason, run.stderr)
        self.assertEqual(subprocess.check_output([self.exe], input=b'', timeout=10), b'')
        extreme = b'{"group":"a","value":1.7e308}\n{"group":"a","value":-1.7e308}'
        self.assertEqual(json.loads(subprocess.check_output([self.exe], input=extreme, timeout=10))['mean'], 0)

    def test_metrics_memory_tracks_groups_not_line_count(self):
        meter = (ROOT / 'tests/heap_meter.h').read_text(encoding='ascii')
        source = self.root / 'meter.c'
        source.write_text(meter + '\n' + compile_source_file(PROJECT).emit_c(), encoding='ascii')
        compile_c_file(source, self.exe)
        data = b'{"group":"alpha","value":-2.5}\n{"group":"alpha","value":3.5}\n' * 30000
        run = subprocess.run([self.exe], input=data, capture_output=True, timeout=20)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(json.loads(run.stdout), dict(group='alpha', count=60000, min=-2.5, max=3.5, mean=0.5))
        self.assertRegex(run.stderr, rb'^heap peak=\d+ live=0\s*$')
