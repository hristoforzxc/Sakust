"""Run the same clock and calendar code on native targets and WASI."""

from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import random
import shutil
import subprocess
import tempfile
import time
import unittest

from sakust.compiler import build_executable, compile_source_file
from sakust.source import CompileError


ROOT = Path(__file__).resolve().parents[1]
ZIG = shutil.which(os.environ.get('SAKUST_ZIG', 'zig'))
NODE = shutil.which('node')
EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)


CLOCK = (ROOT / 'tests/clock.sak').read_text(encoding='utf-8')


CALENDAR = '''
import std.datetime;

func main() {
    while true {
        let line = try_read_line();
        if line.done { break; }
        assert(line.ok, line.error);
        if arg_count() == 0 {
            let parsed = std.datetime.parse_rfc3339(line.value);
            if !parsed.ok { assert(parsed.error != "", "missing reason"); print("invalid"); continue; }
            let text = std.datetime.format_utc(parsed.value);
            assert(text.ok, text.error);
            print(str(parsed.value) + " " + text.value);
        } else {
            let text = std.datetime.format_utc(parse_int(line.value));
            if text.ok { print(text.value); }
            else { assert(text.error != "", "missing reason"); print("invalid"); }
        }
    }
}
'''


class TimeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='sakust time ')
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def build(self, source, target='native'):
        path = self.root / 'app.sak'
        path.write_text(source, encoding='utf-8')
        try:
            compiled = compile_source_file(path)
        except CompileError as e:
            self.fail(e.format())
        exe = self.root / ('app.wasm' if target == 'wasm32-wasi' else 'app.exe')
        build_executable(compiled, exe, target)
        return [NODE, '--no-warnings', ROOT / 'tests/wasi.cjs', exe] if target == 'wasm32-wasi' else [exe]

    def clocks(self, cmd):
        wall = time.time_ns() // 1_000_000
        start = time.monotonic()
        p = subprocess.run(cmd, cwd=self.root, capture_output=True, timeout=12)
        elapsed = time.monotonic() - start
        end = time.time_ns() // 1_000_000
        self.assertEqual((p.returncode, p.stderr), (0, b''))
        before, zero, waited, expired, used, *workers, after = map(int, p.stdout.splitlines())
        self.assertTrue(wall - 1000 <= before <= end + 1000, before)
        self.assertTrue(wall - 1000 <= after <= end + 1000, after)
        self.assertGreaterEqual(elapsed, .035)
        self.assertEqual((zero, expired), (0, 0))
        self.assertGreaterEqual(waited, 40)
        self.assertLessEqual(waited, elapsed * 1000 + 5)
        self.assertGreaterEqual(used, waited)
        self.assertEqual(len(workers), 4)
        for measured, requested in zip(workers, [0, 3, 11, 7]):
            self.assertGreaterEqual(measured, requested)

    def test_native_clocks_including_parallel_workers(self):
        self.clocks(self.build(CLOCK))

    def test_no_negative_or_narrowed_timeout(self):
        cmd = self.build(CLOCK)
        for operation in ['sleep', 'after']:
            for value in ['-1', '2147483648', '9223372036854775807']:
                with self.subTest(operation=operation, value=value):
                    r = subprocess.run([*cmd, operation, value], capture_output=True, timeout=5)
                    self.assertEqual((r.returncode, r.stdout), (70, b''))
                    self.assertIn(b'milliseconds', r.stderr)

    @unittest.skipUnless(ZIG and NODE, 'requires Zig and Node.js WASI')
    def test_wasi_clock_and_timer(self):
        self.clocks(self.build(CLOCK, 'wasm32-wasi'))

    def lines(self, cmd, inputs, expected):
        data = ('\n'.join(inputs) + '\n').encode()
        p = subprocess.run(cmd, cwd=self.root, input=data, capture_output=True, timeout=30)
        self.assertEqual((p.returncode, p.stderr), (0, b''))
        actual = p.stdout.decode().splitlines()
        self.assertEqual(len(actual), len(inputs))
        for entry, got, want in zip(inputs, actual, expected, strict=True):
            self.assertEqual(got, want, entry)

    def test_dates_and_numeric_offsets_against_integer_datetime_arithmetic(self):
        cmd = self.build(CALENDAR)
        cases = ['0001-01-01T00:00:00Z', '1969-12-31T23:59:59.999Z', '1970-01-01T00:00:00Z',
                 '1970-01-01T01:00:00+01:00', '1999-12-31T23:59:59.1-02:30',
                 '2000-02-29T00:00:00.01+23:59', '9999-12-31T23:59:59.999Z']
        rng = random.Random(2718)
        for _ in range(2500):
            instant = EPOCH + timedelta(milliseconds=rng.randrange(-62135400000000, 253402100000000))
            offset = timezone(timedelta(minutes=rng.randint(-1439, 1439)))
            cases.append(instant.astimezone(offset).isoformat(timespec='milliseconds'))
        expected, millis, timestamps = [], [], []
        for case in cases:
            instant = datetime.fromisoformat(case).astimezone(timezone.utc)
            n = str((instant - EPOCH) // timedelta(milliseconds=1))
            text = instant.isoformat(timespec='milliseconds').replace('+00:00', 'Z')
            expected.append(n + ' ' + text)
            millis.append(n)
            timestamps.append(text)
        self.lines(cmd, cases, expected)
        self.lines([*cmd, 'format'], millis, timestamps)

    def test_rejects_invalid_dates_precision_trailing_input_and_overflow(self):
        cmd = self.build(CALENDAR)
        good = '2024-02-29T23:59:59.123+01:30'
        invalid = ['', '☕', '2024-02-29', '2024-02-29T23:59:59', '2024-02-29T23:59:59.Z',
                   '2024-02-29T23:59:59.0000Z', '1900-02-29T12:00:00Z', '2100-02-29T00:00:00Z',
                   '0000-01-01T00:00:00Z', '0001-01-01T00:00:00.000+00:01',
                   '9999-12-31T23:59:59.999-00:01', '2024-12-01T00:00:00+2400',
                   '2020-04-31T00:00:00Z', '2021-13-01T00:00:00Z', '2021-00-00T00:00:00Z',
                   '2024-01-01T24:00:00Z', '2024-01-01T00:60:00Z', '2024-01-01T00:00:60Z',
                   '2024-01-01T00:00:00+24:00', '2024-01-01T00:00:00-00:60', good + ' ', good + 'Z']
        invalid.extend(good[:i] for i in range(1, len(good)))
        invalid.extend(good[:i] + 'я' + good[i+1:] for i in range(len(good)))
        self.lines(cmd, invalid, ['invalid'] * len(invalid))
        self.lines([*cmd, 'format'], ['-9223372036854775808', '-62135596800001',
                                      '253402300800000', '9223372036854775807'], ['invalid'] * 4)
