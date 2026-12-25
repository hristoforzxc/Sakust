"""Verify the order_release package, including rollback and its publication boundary."""

import csv
import io
import os
from pathlib import Path
import random
import shutil
import subprocess
import tempfile
import unittest

from sakust.bundle import Bundle, pack
from sakust.compiler import build_executable, compile_source_file


ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / 'examples/order_release'
ZIG = shutil.which(os.environ.get('SAKUST_ZIG', 'zig'))
USAGE = 'usage: order_release SOURCE CANDIDATE OUTPUT'
HEADER = b'sku,id,qty,note\n'
SOURCE = (b'id,buyer,sku,qty,note\n"007",Alice,"tea,green",2,"box ""B"""\n'
          b'7,Bob,coffee,3,"top\nshelf"\n010,Carol,cocoa,1,\n')
REPORT = HEADER + b'"tea,green",007,2,"box ""B"""\ncoffee,7,3,"top\nshelf"\ncocoa,010,1,\n'
BOM = b'\xef\xbb\xbf'


def table(rows, quoting):
    stream = io.StringIO(newline='')
    csv.writer(stream, quoting=quoting).writerows(rows)
    return stream.getvalue().encode()


class OrderReleaseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory(prefix='sakust release ')
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        # Run the shipped sources after restoring into a fresh project.
        archive, digest = pack(PACKAGE, cls.root / 'release.sakpkg')
        restored = cls.root / 'copy'
        Bundle.read(archive, digest).restore(restored)
        cls.program = compile_source_file(restored)
        cls.exe = build_executable(cls.program, cls.root / 'release.exe')

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=self.root)
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.source = self.folder / 'Заказы 1.csv'
        self.candidate = self.folder / 'Кандидат.csv'
        self.dest = self.folder / 'Склад.csv'
        self.source.write_bytes(SOURCE)
        self.candidate.write_bytes(REPORT)
        self.dest.write_bytes(b'old report')

    def invoke(self, error='', *, rows=3, units=6, dest=None, args=None, meter=None):
        code = 2 if error == USAGE else int(bool(error))
        target = dest or self.dest
        if args is None:
            args = [self.source, self.candidate, target]
        before = {p: p.read_bytes() if p.is_file() else None for p in self.folder.iterdir()}
        run = subprocess.run([meter or self.exe, *args], cwd=self.folder, input=b'', capture_output=True, timeout=60)
        self.assertEqual(run.returncode, code, run.stderr[:200])
        self.assertEqual(run.stdout, b'' if code else b'{"rows":%d,"units":%d}\n' % (rows, units))
        expected = (error + '\n').encode() if error else b''
        if meter:
            self.assertTrue(run.stderr.startswith(expected), run.stderr)
            self.assertRegex(run.stderr[len(expected):], rb'^heap peak=[1-9]\d* live=0\s*$')
        else:
            self.assertEqual(run.stderr, expected)
        self.assertEqual(set(self.folder.iterdir()), set(before) if code else set(before) | {target})
        for path, contents in before.items():
            if contents is None:
                self.assertTrue(path.is_dir())
            elif code or path != target:
                self.assertEqual(path.read_bytes(), contents)

    def test_replay_in_place_and_rollback(self):
        self.dest.unlink()
        # Redundant quoting and record terminators are syntax, not field values.
        candidate = BOM + REPORT.replace(b'sku,id,qty,note\n', b'"sku",id,qty,note\r\n')
        self.candidate.write_bytes(candidate.replace(b'010', b'"010"').rstrip(b'\n'))
        for output in (self.dest, self.dest, self.candidate, self.candidate):
            self.invoke(dest=output)
            self.assertEqual(output.read_bytes(), REPORT)
        self.candidate.write_bytes(REPORT + b'bad')
        self.invoke('record 5: extra candidate record', dest=self.candidate)

    def test_field_changes_and_permutations_with_unchanged_totals(self):
        for old, new, message in [
            (b'007', b'7', '2: id mismatch'), (b'coffee', b'tea', '3: sku mismatch'),
            (b'top\nshelf', b'top\r\nshelf', '3: note mismatch'), (b'010,1,', b'010,01,', '4: qty mismatch'),
            (b'cocoa,010,1,', b'cocoa,010,1,extra', '4: note mismatch'),
            (b'coffee,7,3,"top\nshelf"\ncocoa,010,1,', b'cocoa,010,1,\ncoffee,7,3,"top\nshelf"', '3: sku mismatch'),
            (b',7,3,"top\nshelf"\ncocoa,010,1,', b',7,2,"top\nshelf"\ncocoa,010,2,', '3: qty mismatch'),
        ]:
            with self.subTest(old=old):
                self.assertEqual(REPORT.count(old), 1)
                self.candidate.write_bytes(REPORT.replace(old, new))
                self.invoke('record ' + message)

    def test_headers_widths_and_both_eof_directions(self):
        for data, message in [
            (b'', '1: missing source header'), (b'id,sku,note', '1: missing source column qty'),
            (b'id,qty,sku,note,x,x', '1: duplicate source column'),
            (b'id,qty,sku,note,', '1: empty source column name'),
            (SOURCE.replace(b'Carol,', b''), '4: wrong source width'),
            (SOURCE + b'11,Bill,plum,2,', '5: missing candidate record'),
        ]:
            with self.subTest(source=message):
                self.source.write_bytes(data)
                self.invoke('record ' + message)
        self.source.write_bytes(SOURCE)
        for data, message in [
            (b'', '1: expected candidate header sku,id,qty,note'),
            (REPORT.replace(b'sku,id', b'id,sku'), '1: expected candidate header sku,id,qty,note'),
            (REPORT.replace(b',1,\n', b',1\n'), '4: wrong candidate width'),
            (REPORT.removesuffix(b'cocoa,010,1,\n'), '4: missing candidate record'),
            (REPORT + b'plum,11,2,', '5: extra candidate record'),
        ]:
            with self.subTest(candidate=message):
                self.candidate.write_bytes(data)
                self.invoke('record ' + message)
        self.source.write_bytes(HEADER)
        self.candidate.write_bytes(HEADER)
        self.invoke(rows=0, units=0)
        self.assertEqual(self.dest.read_bytes(), HEADER)

    def test_identical_but_invalid_rows_and_checked_addition(self):
        maximum = b'9223372036854775807'
        for data, message in [
            (b',007,2,', '2: empty sku or id'), (b'tea,,2,', '2: empty sku or id'),
            *((b'tea,007,' + qty + b',', '2: invalid quantity')
              for qty in (b'', b'0', b'-1', b' 2', b'2.0', b'9223372036854775808')),
            (b'tea,007,' + maximum + b',\ncoffee,7,1,', '3: unit count overflow'),
        ]:
            with self.subTest(data=data):
                self.source.write_bytes(HEADER + data)
                self.candidate.write_bytes(HEADER + data)
                self.invoke('record ' + message)
        data = HEADER + b'tea,007,+01,\ncoffee,7,9223372036854775806,\n'
        self.source.write_bytes(data)
        self.candidate.write_bytes(data)
        self.invoke(rows=2, units=int(maximum))
        self.assertEqual(self.dest.read_bytes(), data)

    def test_bad_csv_in_either_stream_and_reencoded_byte_limit(self):
        for tail, error in [(b'"open', 'unterminated CSV quote'), (b'\xff', 'CSV record is not valid UTF-8'),
                            (b'\0', 'CSV record contains a NUL byte'), (b'x' * 65537, 'CSV record exceeds byte limit')]:
            for path, label in [(self.source, 'source'), (self.candidate, 'candidate')]:
                with self.subTest(file=label, reason=error):
                    self.source.write_bytes(SOURCE)
                    self.candidate.write_bytes(REPORT)
                    path.write_bytes(path.read_bytes() + tail)
                    self.invoke(f'record 5: {label}: {error}')
        # An initial BOM inside a data record is quoted when the writer re-encodes it.
        row = BOM + b'x' * (65536 - len(BOM) - len(b',a,1,') - 2) + b',a,1,'
        for path in self.source, self.candidate:
            path.write_bytes(HEADER + row)
        self.invoke(rows=1, units=1)
        self.assertEqual(self.dest.read_bytes(), HEADER + b'"' + row[:-5] + b'",a,1,\n')
        for path in self.source, self.candidate:
            path.write_bytes(HEADER + row + b'x')
        self.invoke('record 2: output record exceeds byte limit')

    def test_random_source_layouts_and_quotes_against_python(self):
        rng = random.Random(4837)
        names = ['sku', 'id', 'qty', 'note', 'buyer', 'extra', 'Qty']
        tokens = ['001', 'a"b', 'чай', 'е\u0308', 'ё', '000', 'a,b', '☕', 'a\rb', 'a\nb', 'x\r\ny', '\ufeffx']
        for _ in range(8):
            columns = rng.sample(names, len(names))
            original = [columns]
            projected = [names[:4]]
            units = 0
            for i in range(93):
                row = {key: rng.choice(tokens) for key in names}
                row['qty'] = f'{rng.randint(1, 999):04}'
                if i % 3 == 0:
                    row['note'] = ''
                original.append([row[key] for key in columns])
                projected.append([row[key] for key in names[:4]])
                units += int(row['qty'])
            self.source.write_bytes(BOM + table(original, csv.QUOTE_MINIMAL))
            self.candidate.write_bytes(table(projected, csv.QUOTE_ALL))
            self.invoke(rows=93, units=units)
            parsed = list(csv.reader(io.StringIO(self.dest.read_bytes().decode(), newline=''), strict=True))
            self.assertEqual(parsed, projected)

    def test_paths_missing_files_and_failed_replace(self):
        for args in [[], [self.source], [self.source, self.candidate], ['', self.candidate, self.dest],
                     [self.source, '', self.dest], [self.source, self.candidate, ''],
                     [self.source, self.candidate, self.source], [self.source, self.candidate, self.dest, 'x']]:
            self.invoke(USAGE, args=args)
        blocked = self.folder / 'directory'
        blocked.mkdir()
        self.invoke('could not replace destination file', dest=blocked)
        self.invoke('could not create temporary file beside destination', dest=self.folder / 'absent' / 'out')
        self.candidate.unlink()
        self.invoke('candidate: could not open file for reading')
        self.source.unlink()
        self.invoke('source: could not open file for reading')

    def test_change_unread_tail_during_comparison(self):
        # Hook the first staged write, after both headers were parsed. Keep the
        # changed byte well beyond either stream's stdio read-ahead buffer.
        cfile, exe = self.root / 'edit.c', self.root / 'edit.exe'
        prefix = r'''#define _POSIX_C_SOURCE 200809L
#include <stdio.h>
#include <stdlib.h>
static int edit_tail(const char *path) {
    FILE *f = fopen(path, "r+b");
    if (!f) return 0;
    int ok = !fseek(f, -2L, SEEK_END) && fputc('B', f) != EOF;
    return !fclose(f) && ok;
}
static size_t write_and_edit(const void *data, size_t size, size_t count, FILE *out) {
    static int changed;
    if (!changed++ && (!edit_tail("candidate.csv") || (getenv("EDIT_BOTH") && !edit_tail("source.csv")))) return 0;
    return fwrite(data, size, count, out);
}
#define fwrite write_and_edit
'''
        cfile.write_text(prefix + self.program.emit_c(), 'ascii')
        self.program.link(cfile, exe, 'native', ())
        source, candidate = self.folder / 'source.csv', self.folder / 'candidate.csv'
        data = HEADER + (b'tea,007,1,' + 8192 * b'x' + b'A\n') * 64
        changed = data[:-2] + b'B\n'
        for both in (False, True):
            env = os.environ.copy()
            env.pop('EDIT_BOTH', None)
            if both:
                env['EDIT_BOTH'] = '1'
            source.write_bytes(data)
            candidate.write_bytes(data)
            result = subprocess.run([exe, source, candidate, self.dest], cwd=self.folder, env=env,
                                    input=b'', capture_output=True, timeout=20)
            self.assertEqual(source.read_bytes(), changed if both else data)
            self.assertEqual(candidate.read_bytes(), changed)
            # An equal change to both tails is detectable only with an external snapshot or lock.
            self.assertEqual(result.returncode, 0 if both else 1, result.stderr)
            self.assertEqual(result.stdout, b'{"rows":64,"units":64}\n' if both else b'')
            self.assertEqual(result.stderr, b'' if both else b'record 65: note mismatch\n')
            self.assertEqual(self.dest.read_bytes(), changed if both else b'old report')

    def test_inputs_changed_after_close_are_never_reread(self):
        # Deterministically simulate a writer changing both inputs after validation
        # and before publication. No sleeps, races or production test hooks.
        cfile, exe = self.root / 'replay.c', self.root / 'replay.exe'
        prefix = r'''#define _POSIX_C_SOURCE 200809L
#include <stdio.h>
static int change_inputs(FILE *stream) {
    static int closed;
    int result = fclose(stream);
    if (++closed == 2) {
        FILE *a = fopen("source.csv", "wb"), *b = fopen("candidate.csv", "wb");
        if (!a || !b) return EOF;
        fputs("changed source", a);
        fputs("changed candidate", b);
        if (fclose(a) || fclose(b)) return EOF;
    }
    return result;
}
#define fclose change_inputs
'''
        cfile.write_text(prefix + self.program.emit_c(), 'ascii')
        self.program.link(cfile, exe, 'native', ())
        source, candidate = self.folder / 'source.csv', self.folder / 'candidate.csv'
        source.write_bytes(SOURCE)
        candidate.write_bytes(REPORT)
        result = subprocess.run([exe, source, candidate, self.dest], cwd=self.folder, input=b'',
                                capture_output=True, timeout=20)
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, b'{"rows":3,"units":6}\n', b''))
        self.assertEqual(source.read_bytes(), b'changed source')
        self.assertEqual(candidate.read_bytes(), b'changed candidate')
        self.assertEqual(self.dest.read_bytes(), REPORT)

    def test_two_large_inputs_with_metered_heap_and_late_rejection(self):
        cfile, meter = self.root / 'meter.c', self.root / 'meter.exe'
        prefix = '#define _POSIX_C_SOURCE 200809L\n#define SK_GC_STRESS 1\n'
        cfile.write_text(prefix + (ROOT / 'tests/heap_meter.h').read_text('ascii') + '\n' + self.program.emit_c(), 'ascii')
        self.program.link(cfile, meter, 'native', ())
        count = 8193
        data = HEADER + (b'tea,007,2,"first\n' + 256 * b'x' + b'"\n') * count
        self.assertGreater(len(data), 2**21)
        self.source.write_bytes(data)
        self.candidate.write_bytes(data)
        self.invoke(rows=count, units=count * 2, meter=meter)
        self.assertEqual(self.dest.read_bytes(), data)
        self.candidate.write_bytes(data[:-3] + b'y"\n')
        self.invoke('record 8194: note mismatch', meter=meter)

    @unittest.skipUnless(ZIG and shutil.which('node'), 'requires Zig and Node.js WASI')
    def test_wasi_release_and_rollback(self):
        wasm = build_executable(self.program, self.root / 'release.wasm', 'wasm32-wasi')
        paths = ['source.csv', 'candidate.csv', 'output.csv']
        source, candidate, output = [self.folder / name for name in paths]
        cmd = ['node', '--no-warnings', ROOT / 'tests/wasi.cjs', wasm, *('/data/' + name for name in paths)]
        source.write_bytes(SOURCE)
        output.write_bytes(b'old')
        for code, data in [(1, REPORT.replace(b'010', b'10')), (0, REPORT)]:
            candidate.write_bytes(data)
            before = set(self.folder.iterdir())
            run = subprocess.run(cmd, cwd=self.folder, capture_output=True, timeout=30)
            self.assertEqual(run.returncode, code, run.stderr)
            self.assertEqual(run.stdout, b'' if code else b'{"rows":3,"units":6}\n')
            self.assertEqual(run.stderr, b'record 4: id mismatch\n' if code else b'')
            self.assertEqual(output.read_bytes(), b'old' if code else REPORT)
            self.assertEqual(set(self.folder.iterdir()), before)
