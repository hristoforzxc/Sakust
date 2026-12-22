import math
import random
import subprocess
import tempfile
import unittest
from pathlib import Path

from sakust.compiler import build_executable, compile_source_file
from sakust.errors import CompileError


class NumberTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def program(self, text):
        source = self.root / 'numbers.sak'
        source.write_text(text, encoding='utf-8')
        return compile_source_file(source)

    def test_decimal_slices_round_trip_including_exponents_and_subnormals(self):
        exe = build_executable(self.program('''
            func main() {
                for s in lines(read_stdin()) {
                    let data = "[" + s + "91";
                    let r: FloatResult = try_parse_float(slice(data, 1, len(data) - 2));
                    if r.ok { print(float_text(r.value)); }
                    else { print(r.error); }
                }
            }
        '''), self.root / 'float.exe')
        rng = random.Random(2048)
        good = ['+0', '-0.0', '+12.7500', '-42', '001.2', '1e-2', '7E+5', '0e99999',
                '1.7976931348623157e308', '5e-324', '0.' + '0' * 290 + '125', '9' * 200 + 'e-200']
        good += [repr(math.ldexp(rng.uniform(-1, 1), rng.randint(-1010, 1020))) for _ in range(500)]
        bad = ['', ' 1', '1 ', '+', '-', '.5', '1.', '3.e2', '1e', '1e+', '1.5.6', 'NaN',
               'inf', 'Infinity', '0x1p2', '1_2', '5,2', '９', '1e3000junk']
        large = ['1e309', '-1.9E+308', '5' * 400]
        tiny = ['-1e-9999', '1e-324']
        data = '\n'.join(good + bad + large + tiny).encode()
        rows = subprocess.check_output([exe], input=data, timeout=10).decode().splitlines()
        self.assertEqual(len(rows), len(good + bad + large + tiny))
        self.assertEqual([float(s).hex() for s in rows[:len(good)]], [float(s).hex() for s in good])
        for reason, error in zip(['invalid'] * len(bad) + ['overflow'] * len(large) + ['underflow'] * len(tiny),
                                 rows[len(good):]):
            self.assertIn(reason, error)

    def test_integer_conversion_range_is_checked_before_casting(self):
        exe = build_executable(self.program('''
            func main() {
                if arg_count() == 1 { print(to_int(parse_float(arg_at(0)))); return; }
                print(to_int(12.99)); print(to_int(-12.99));
                print(to_int(-9223372036854775808.0));
                print(to_int(9223372036854774784.0));
                print(to_float(9007199254740993) == 9007199254740992.0);
                for x in [1.0 / 0.0, 0.0 / 0.0, -1.0 / 0.0, to_float(9223372036854775807)] {
                    let r: IntResult = try_to_int(x);
                    print(is_finite(x)); print(r.ok);
                }
            }
        '''), self.root / 'convert.exe')
        self.assertEqual(subprocess.check_output([exe], timeout=10),
                         b'12\n-12\n-9223372036854775808\n9223372036854774784\ntrue\n' +
                         b'false\nfalse\n' * 3 + b'true\nfalse\n')
        for arg, why in [('9223372036854775808', b'Int range'), ('-9223372036854777856', b'Int range'),
                         ('1e999', b'overflow'), ('not a number', b'invalid')]:
            run = subprocess.run([exe, arg], capture_output=True, timeout=10)
            self.assertEqual((run.returncode, run.stdout), (70, b''))
            self.assertIn(why, run.stderr)

    def test_numeric_builtins_require_explicit_conversions(self):
        for body, message in [
            ('print(to_float(1.0));', 'expected Int'), ('print(to_int(1));', 'expected Float'),
            ('print(parse_float(1));', 'expected String'), ('let f: Float = try_parse_float("1");', 'FloatResult'),
            ('print(is_finite(true));', 'expected Float'), ('print(float_text("1"));', 'expected Float'),
        ]:
            with self.subTest(body=body), self.assertRaisesRegex(CompileError, message):
                self.program('func main() { ' + body + ' }')
