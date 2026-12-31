"""Bulk binary fields, direct stream ownership, and immutable result lifetimes."""

import os
from pathlib import Path
import random
import re
import shutil
import subprocess
import tempfile
import unittest

from sakust.compiler import build_executable, compile_source_file
from sakust.native import compile_c_file
from sakust.source import CompileError


ROOT = Path(__file__).resolve().parents[1]
ZIG = shutil.which(os.environ.get('SAKUST_ZIG', 'zig'))
NODE = shutil.which('node')
METER = '#define _POSIX_C_SOURCE 200809L\n' + (ROOT / 'tests/heap_meter.h').read_text('ascii') + '\n'
KINDS = ('i16', 'u16', 'i32', 'u32', 'i64')


def program():
    checks = []
    for kind in KINDS:
        width = int(kind[1:]) // 8
        for suffix, opposite in [('le', 'be'), ('be', 'le')]:
            name = kind + suffix
            scalar = 'v' if kind == 'i64' else 'to_int(v)'
            checks.append(f'''
                if mode == "{name}" {{
                    var a = std.binary.decode_{name}(payload);
                    let alias = a;
                    let saved = std.binary.encode_{name}(a);
                    assert(len(a) * {width} == len(payload), "length");
                    assert(len(std.binary.encode_{name}(a)) == len(saved), "view length");
                    for i, v in a {{
                        assert({scalar} == std.binary.{name}(payload, {width} * i), "field mismatch");
                    }}
                    write_stdout_bytes(std.binary.encode_{kind}{opposite}(a));
                    if len(a) > 0 {{ a[0] = 1; }}
                    clear(a);
                    reserve(a, 10000);
                    push(a, 2);
                    assert(len(alias) == 1, "resized");
                    assert(payload == saved, "immutable");
                    write_stdout_bytes(saved);
                    write_stdout_bytes(std.binary.encode_{name}(alias));
                    return;
                }}
            ''')
    return '''
        import std.binary;

        func main() {
            let mode = arg_at(0);
            if mode == "stdin" {
                var a = std.binary.decode_i64le(read_stdin_bytes());
                write_stdout_bytes(std.binary.encode_i64le(a));
                return;
            }
            if mode == "file" {
                var a = std.binary.decode_i32be(read_bytes(arg_at(1)));
                push(a, -2);
                write_stdout_bytes(std.binary.encode_i32le(a));
                return;
            }
            if mode == "prefix" {
                let line = try_read_line();
                assert(line.ok && line.value == "header", "header");
                var a = std.binary.decode_u16be(read_stdin_bytes());
                push(a, 65535);
                write_stdout_bytes(std.binary.encode_u16le(a));
                return;
            }
            if mode == "bytes" {
                var a = byte_array(read_stdin_bytes());
                let alias = a;
                let old = take_bytes(a);
                push(a, 111);
                write_stdout_bytes(old);
                write_stdout_bytes(bytes_from(alias));
                return;
            }
            let data = read_stdin_bytes();
            let payload = slice(data, 1, len(data) - 1);
        ''' + ''.join(checks) + '''
            assert(false, "unexpected mode");
        }
    '''


def flip(data, width):
    return b''.join(data[i:i + width][::-1] for i in range(0, len(data), width))


class BinaryArraysTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.root = Path(temp.name)
        path = cls.root / 'array.sak'
        path.write_text(program(), encoding='utf-8')
        try:
            cls.app = compile_source_file(path)
        except CompileError as exc:
            raise AssertionError(exc.format()) from exc
        cls.raw = b'\0' * 8 + b'\xff' * 8 + b'\x80' + bytes(6) + b'\x80' + random.Random(392).randbytes(8192)

    def build(self, flags='', change_hint=False):
        source = self.app.emit_c()
        if change_hint:
            self.assertIn('sk_file_hint(file, length)', source)
            source = source.replace('sk_file_hint(file, length)', '(size_t)strtoul(getenv("HINT"), NULL, 10)')
        c, app = self.root / 'bin.c', self.root / 'bin.exe'
        c.write_text(flags + source, encoding='ascii')
        compile_c_file(c, app)
        return [app]

    def invoke(self, cmd, data, expected, *, file=False, meter=False, hint=0):
        path = self.root / 'in.dat'
        path.write_bytes(data)
        with path.open('rb') as f:
            run = subprocess.run(cmd, input=None if file else data, stdin=f if file else None,
                                 cwd=self.root, capture_output=True, timeout=30, env={**os.environ, 'HINT': str(hint)})
        self.assertEqual(run.returncode, 0, (cmd, run.stderr))
        if run.stdout != expected:
            self.fail(f'{cmd}: expected {len(expected)} bytes, got {len(run.stdout)}, prefix {run.stdout[:24]!r}')
        if meter:
            match = re.fullmatch(rb'heap peak=(\d+) live=0\s*', run.stderr)
            self.assertIsNotNone(match, run.stderr)
            return int(match[1])
        self.assertEqual(run.stderr, b'')

    def exercise(self, cmd, wasm=False):
        for kind in KINDS:
            width = int(kind[1:]) // 8
            for suffix in ('le', 'be'):
                mode = kind + suffix
                extra = (2).to_bytes(width, 'little' if suffix == 'le' else 'big')
                for data in (b'', self.raw[:width], self.raw):
                    with self.subTest(mode=mode, size=len(data)):
                        self.invoke(cmd + [mode], b'!' + data + b'?', flip(data, width) + data + extra)
        for data in (b'', self.raw):
            self.invoke(cmd + ['stdin'], data, data)
            self.invoke(cmd + ['bytes'], data, data + b'o')
            self.invoke(cmd + ['prefix'], b'header\r\n' + data, flip(data, 2) + b'\xff\xff', file=True)
            path = '/data/in.dat' if wasm else 'in.dat'
            self.invoke(cmd + ['file', path], data, flip(data, 4) + b'\xfe\xff\xff\xff')
        for mode, data in [('i32be', b'!ab?'), ('stdin', b'1234567')]:
            run = subprocess.run(cmd + [mode], cwd=self.root, input=data, capture_output=True, timeout=20)
            self.assertNotEqual(run.returncode, 0)
            self.assertIn(b'incomplete binary record', run.stderr)
            self.assertEqual(run.stdout, b'')

    def test_unaligned_snapshots_endian_conversions_and_direct_reads(self):
        self.exercise(self.build('#define SK_BINARY_PORTABLE 1\n#define SK_GC_STRESS 1\n'))

    @unittest.skipUnless(ZIG and NODE, 'needs Zig and Node for WASI')
    def test_wasm_array_transfers(self):
        wasm = build_executable(self.app, self.root / 'binary.wasm', 'wasm32-wasi')
        self.exercise([NODE, '--no-warnings', ROOT / 'tests/wasi.cjs', wasm], wasm=True)

    def test_direct_little_endian_stream_uses_one_payload_and_releases_it(self):
        import sys
        if sys.byteorder != 'little':
            self.skipTest('little-endian memory bound')
        data = self.raw * 133
        exe = self.build('#define SK_GC_STRESS 1\n' + METER)
        peak = self.invoke(exe + ['stdin'], data, data, file=True, meter=True)
        self.assertLess(peak, len(data) + 4096)

    def test_stale_hints_preserve_whole_fields_growth_and_empty_input(self):
        exe = self.build('#define SK_GC_STRESS 1\n' + METER, change_hint=True)
        for hint in (0, 17, 2191, 8217, 67123, 5200000):
            with self.subTest(hint=hint):
                self.invoke(exe + ['stdin'], self.raw, self.raw, meter=True, hint=hint)
                self.invoke(exe + ['file', 'in.dat'], self.raw, flip(self.raw, 4) + b'\xfe\xff\xff\xff',
                            meter=True, hint=hint)
                self.invoke(exe + ['bytes'], b'', b'o', meter=True, hint=hint)
