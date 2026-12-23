"""Compare signed, two-place amounts with exact integers and decimal.Decimal."""

from decimal import Decimal, ROUND_HALF_EVEN
import os
from pathlib import Path
import random
import shutil
import subprocess
import tempfile
import unittest

from sakust.compiler import build_executable, compile_source_file
from sakust.source import CompileError


ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / 'examples/settle_csv.sak'
ZIG = shutil.which(os.environ.get('SAKUST_ZIG', 'zig'))
LO, HI = -(1 << 63), (1 << 63) - 1


def text(cents):
    return f'{Decimal(cents).scaleb(-2):.2f}' if LO <= cents <= HI else 'amount overflow'


class MoneyTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='sakust money ')
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.exe = self.base / 'app.exe'

    def compile(self, code):
        src = self.base / 'probe.sak'
        src.write_text('import std.money; import std.result;\n' + code, encoding='utf-8')
        return compile_source_file(src)

    def build(self, code):
        try:
            build_executable(self.compile(code), self.exe)
        except CompileError as e:
            self.fail(e.format())

    def invoke(self, *args, data=b'', code=0, error=b''):
        p = subprocess.run([self.exe, *args], cwd=self.base, input=data, capture_output=True, timeout=45)
        self.assertEqual((p.returncode, p.stderr), (code, error), p.stdout[:200])
        if code:
            self.assertEqual(p.stdout, b'')
        return p.stdout

    def test_parse_format_and_worker_round_trip_at_both_limits(self):
        self.build('''
            func normalize(s: String) -> String {
                match std.money.parse(s) {
                    Err(e) { return e; }
                    Ok(a) { return str(a.cents) + " " + std.money.format(a); }
                }
            }
            func main() {
                for s in parallel_map(lines(read_stdin()), 3, normalize) { print(s); }
            }
        ''')
        valid = [('0', 0), ('+1', 100), ('-0', 0), ('-0.00', 0), ('0009.1', 910), ('+000.07', 7),
                 ('-0.01', -1), ('-0.9', -90), ('-1.03', -103), ('0' * 5000 + '1.99', 199)]
        rng = random.Random(42)
        valid += [(text(n), n) for n in [LO, LO + 1, HI, HI - 1, *[rng.randint(LO, HI) for _ in range(2048)]]]
        bad = ['.', '0.', '.12', '-.3', '+', '-', '--1', '1..2', '1.0.1', '1.000', '1e2', '1,50',
               '00.1+', '1.-1', ' 1', '1 ', '１.２０', '₽2', '1\t2', 'NaN', '', 'x']
        large = ['92233720368547758.08', '-92233720368547758.09', '92233720368547759', '9' * 4096]
        data = '\n'.join([v for v, _ in valid] + bad + large) + '\n'
        want = [f'{n} {text(n)}' for _, n in valid] + ['invalid amount'] * len(bad) + ['amount overflow'] * len(large)
        self.assertEqual(self.invoke(data=data.encode()).decode().splitlines(), want)

    def test_checked_operations_against_unbounded_integer_products_and_sums(self):
        self.build('''
            func show(r: Result<std.money.Amount, String>) {
                match r { Ok(a) { print(std.money.format(a)); } Err(e) { print(e); } }
            }
            func main() {
                for s in lines(read_stdin()) {
                    let parts = split(s, " ");
                    let a = std.money.Amount { cents: parse_int(parts[0]) };
                    let b = std.money.Amount { cents: parse_int(parts[1]) };
                    show(std.money.add(a, b));
                    show(std.money.subtract(a, b));
                    show(std.money.multiply(a, b.cents));
                }
            }
        ''')
        edges = [LO, LO + 1, LO // 2, -2, -1, 0, 1, 2, HI // 2, HI - 1, HI]
        pairs = [(a, b) for a in edges for b in edges]
        rng = random.Random(123)
        for _ in range(500):
            b = rng.choice([-1, 1]) * rng.randint(2, 1 << 40)
            for bound in [LO, HI]:
                pairs.extend((bound // b + d, b) for d in [-1, 0, 1])
        data = ''.join(f'{a} {b}\n' for a, b in pairs).encode()
        want = [text(n) for a, b in pairs for n in [a + b, a - b, a * b]]
        self.assertEqual(self.invoke(data=data).decode().splitlines(), want)

    def test_basis_points_round_once_even_when_the_raw_product_would_overflow(self):
        self.build('''
            func main() {
                for s in lines(read_stdin()) {
                    let values = split(s, " ");
                    let a = std.money.Amount { cents: parse_int(values[0]) };
                    match std.money.basis_points(a, parse_int(values[1])) {
                        Ok(fee) { print(fee.cents); }
                        Err(e) { print(e); }
                    }
                }
            }
        ''')
        rng = random.Random(8362)
        pairs = [(rng.randint(LO, HI), rate) for rate in range(10001)]
        pairs += [(n, rate) for n in [LO, HI, LO + 1, HI - 1, -3, -1, 0, 1, 3, -10001, 10001, 10003]
                  for rate in [LO, -1, 0, 1, 4999, 5000, 5001, 9999, 10000, 10001, HI]]
        data = ''.join(f'{n} {rate}\n' for n, rate in pairs).encode()
        want = [str(int((Decimal(n) * rate / 10000).to_integral_value(rounding=ROUND_HALF_EVEN)))
                if 0 <= rate <= 10000 else 'expected 0..10000 basis points' for n, rate in pairs]
        self.assertEqual(self.invoke(data=data).decode().splitlines(), want)

    def test_amount_is_distinct_from_int(self):
        with self.assertRaisesRegex(CompileError, 'type mismatch'):
            self.compile('func main() { print(std.money.format(123)); }')


class SettlementTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory(prefix='sakust settlement ')
        cls.addClassCleanup(temp.cleanup)
        cls.root = Path(temp.name)
        cls.exe = build_executable(compile_source_file(APP), cls.root / 'settle.exe')

    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=self.root)
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.file = self.folder / 'отчёт.csv'

    def run_cli(self, *args, data=b'', code=0, error=b''):
        p = subprocess.run([self.exe, *args], cwd=self.folder, input=data, capture_output=True, timeout=30)
        self.assertEqual((p.returncode, p.stderr), (code, error), p.stdout[:120])
        if code:
            self.assertEqual(p.stdout, b'')
        self.assertEqual(list(self.folder.iterdir()), [self.file])
        return p.stdout

    def test_per_row_rounding_quotes_and_reversal_in_place(self):
        source = '\ufeffid,amount\r\n007,0.01\r\n007,0.01\r\n"чай,\r\n""A""",+0.03\r\nr,-0.03'
        self.file.write_bytes(source.encode())
        out = self.run_cli(self.file, self.file, '5000')
        self.assertEqual(out, b'{"rows":4,"amount":"0.02","fee":"0.00","net":"0.02"}\n')
        self.assertEqual(self.file.read_bytes(), ('id,amount,fee,net\n007,0.01,0.00,0.01\n007,0.01,0.00,0.01\n'
                         '"чай,\r\n""A""",0.03,0.02,0.01\nr,-0.03,-0.02,-0.01\n').encode())

    def test_invalid_arguments_and_late_errors_do_not_publish(self):
        self.file.write_bytes(b'previous')
        for args in [(), ('-', self.file, '1.5'), ('-', self.file, '-1'), ('-', self.file, '10001')]:
            self.run_cli(*args, code=2, error=b'usage: settle_csv INPUT|- OUTPUT BPS\n')
        for data, error in [(b'', 'expected CSV header: id,amount'), (b'amount,id\n', 'expected CSV header: id,amount'),
                            (b'id,amount\n,1', 'record 2: empty id'), (b'id,amount\nx,1,2', 'record 2: expected two fields'),
                            (b'id,amount\n"x\ny",3\nz,0.001', 'record 3: invalid amount'),
                            (b'id,amount\nx,92233720368547758.08', 'record 2: amount overflow'),
                            (b'id,amount\nx,92233720368547758.07\ny,0.01', 'record 3: amount overflow'),
                            (b'id,amount\nx,-92233720368547758.08\ny,-0.01', 'record 3: amount overflow')]:
            self.run_cli('-', self.file, '125', data=data, code=1, error=error.encode() + b'\n')
            self.assertEqual(self.file.read_bytes(), b'previous')
        original = b'id,amount\n' + b'ok,10.25\n' * 4096 + b'bad,1.2x'
        self.file.write_bytes(original)
        self.run_cli(self.file, self.file, '125', code=1, error=b'record 4098: invalid amount\n')
        self.assertEqual(self.file.read_bytes(), original)

    def test_empty_report_and_full_refund_of_minimum(self):
        self.assertEqual(self.run_cli('-', self.file, '0', data=b'id,amount'),
                         b'{"rows":0,"amount":"0.00","fee":"0.00","net":"0.00"}\n')
        self.assertEqual(self.file.read_bytes(), b'id,amount,fee,net\n')
        self.run_cli('-', self.file, '10000', data=b'id,amount\nx,-92233720368547758.08')
        self.assertEqual(self.file.read_bytes(), b'id,amount,fee,net\nx,-92233720368547758.08,-92233720368547758.08,0.00\n')

    def test_limits_apply_to_input_and_expanded_output_independently(self):
        source = b'id,amount\n'
        key = b'x' * (65536 - len(b',1.00,0.00,1.00'))
        self.run_cli('-', self.file, '0', data=source + key + b',1\n')
        original = b'id,amount,fee,net\n' + key + b',1.00,0.00,1.00\n'
        self.assertEqual(self.file.read_bytes(), original)
        self.run_cli('-', self.file, '0', data=source + key + b'X,1\n', code=1,
                     error=b'record 2: output record exceeds byte limit\n')
        self.assertEqual(self.file.read_bytes(), original)
        self.run_cli('-', self.file, '0', data=source + b'y,' + b'0' * 65533 + b'1')
        self.assertEqual(self.file.read_bytes(), b'id,amount,fee,net\ny,1.00,0.00,1.00\n')
        self.run_cli('-', self.file, '0', data=source + b'y,' + b'0' * 65534 + b'1', code=1,
                     error=b'record 2: CSV record exceeds byte limit\n')
        self.assertEqual(self.file.read_bytes(), b'id,amount,fee,net\ny,1.00,0.00,1.00\n')

    def test_failed_publication_keeps_destination_directory_and_no_temporary_file(self):
        self.file.mkdir()
        marker = self.file / 'kept'
        marker.write_bytes(b'yes')
        run = subprocess.run([self.exe, '-', self.file, '25'], cwd=self.folder, input=b'id,amount\nx,3',
                             capture_output=True, timeout=20)
        self.assertEqual((run.returncode, run.stdout), (1, b''))
        self.assertTrue(run.stderr)
        self.assertEqual(marker.read_bytes(), b'yes')
        self.assertEqual(list(self.folder.iterdir()), [self.file])

    @unittest.skipUnless(ZIG and shutil.which('node'), 'requires Zig and Node.js WASI')
    def test_wasi_rounding_and_rollback(self):
        wasm = build_executable(compile_source_file(APP), self.root / 'settle.wasm', 'wasm32-wasi')
        self.file.write_bytes(b'kept')
        dest = '/data/' + self.file.name
        for amount, code in [('2.045', 1), ('-123.45', 0)]:
            run = subprocess.run(['node', '--no-warnings', ROOT / 'tests/wasi.cjs', wasm, '-', dest, '5000'],
                                 cwd=self.folder, input=f'id,amount\nx,{amount}'.encode(), capture_output=True, timeout=30)
            self.assertEqual(run.returncode, code, run.stderr)
            self.assertEqual(self.file.read_bytes(), b'kept' if code else b'id,amount,fee,net\nx,-123.45,-61.72,-61.73\n')
