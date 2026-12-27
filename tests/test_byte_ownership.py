"""A last-use proof must exclude every observable alias of a byte payload."""

from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from sakust.compiler import compile_source_file


ROOT = Path(__file__).resolve().parents[1]
SOURCE = '''
import std.fs;
struct Box { payload: Bytes; }
enum Mode { Flip; Fold; }
func invert(data: Bytes) -> Bytes {
    return bytes_from(array_map(byte_array(data), x => 255 - to_int(x)));
}
func halve(data: Bytes) -> Bytes {
    return bytes_from(array_map(byte_array(data), x => to_int(x) / 2));
}
func chain(path: String, flag: Bool) {
    let read = try_read_bytes(path);
    assert(read.ok, read.error);
    let first = read.value;
    let second = first;
    let third = second;
    write_stdout_bytes(if flag { invert(third) } else { halve(third) });
}
func choice(path: String, mode: Mode) {
    let record = try_read_bytes(path);
    match mode {
        Flip { write_stdout_bytes(invert(record.value)); }
        Fold { write_stdout_bytes(halve(record.value)); }
    }
}
func shared(path: String, flag: Bool) {
    let raw = try_read_bytes(path);
    if flag { write_stdout_bytes(invert(raw.value)); }
    else { write_stdout_bytes(halve(raw.value)); }
    write_stdout_bytes(raw.value);
}
func aliases(path: String) {
    let file = std.fs.open(path).value;
    let chunk = std.fs.read(file, 65536);
    let saved = chunk;
    write_stdout_bytes(invert(chunk.value));
    assert(std.fs.close(file).ok, "close");
    write_stdout_bytes(saved.value);
    let a = read_bytes(path);
    let keep = slice(a, 1, 15);
    write_stdout_bytes(invert(a));
    write_stdout_bytes(keep);
    let b = read_bytes(path);
    let box = Box { payload: b };
    write_stdout_bytes(halve(b));
    write_stdout_bytes(box.payload);
    let c = read_bytes(path);
    let items = [c];
    write_stdout_bytes(invert(c));
    write_stdout_bytes(items[0]);
    let d = read_bytes(path);
    defer write_stdout_bytes(d);
    write_stdout_bytes(invert(d));
}
func keep_going(data: Bytes, index: Int) -> Bool {
    write_stdout_bytes(data);
    return index < 2;
}
func repeated(path: String) {
    let one = try_read_bytes(path);
    for i in 0..3 { write_stdout_bytes(invert(one.value)); }
    let two = try_read_bytes(path);
    let rows = array_map([0, 1, 2], x => invert(two.value));
    for row in rows { write_stdout_bytes(row); }
    var i = 0;
    let three = try_read_bytes(path);
    while keep_going(invert(three.value), i) { i = i + 1; }
}
func mixed(path: String) {
    let file = std.fs.open(path).value;
    let first = std.fs.line(file, 128);
    assert(first.ok, first.error);
    let chunk = std.fs.read(file, 129);
    assert(chunk.ok && !chunk.done, chunk.error);
    let out = invert(chunk.value);
    let second = std.fs.line(file, 128);
    assert(second.ok, second.error);
    let end = halve(std.fs.read(file, 65536).value);
    assert(std.fs.read(file, 1).done && std.fs.close(file).ok, "EOF and close");
    write_stdout_bytes(encode_utf8(first.value));
    write_stdout_bytes(out);
    write_stdout_bytes(encode_utf8(second.value));
    write_stdout_bytes(end);
}
func consume() {
    let first = try_read_chunk(65536);
    assert(first.ok, first.error);
    write_stdout_bytes(invert(first.value));
    let last = try_read_stdin_bytes();
    assert(last.ok, last.error);
    write_stdout_bytes(halve(last.value));
}
func main() {
    if arg_count() == 0 { consume(); return; }
    let path = arg_at(0);
    if arg_count() == 2 { mixed(path); return; }
    chain(path, true); chain(path, false);
    choice(path, ::Flip); choice(path, ::Fold);
    shared(path, true); shared(path, false);
    aliases(path); repeated(path);
}
'''


def build(program, dest, checked=False):
    if checked:
        with patch('sakust.codegen.BytePlans.transform', return_value=None), \
                patch('sakust.codegen.byte_map', return_value=None), \
                patch('sakust.codegen.join_bindings', side_effect=lambda f: f):
            code = program.emit_c()
    else:
        code = program.emit_c()
    unit = dest.with_suffix('.c')
    unit.write_text('#define SK_GC_STRESS 1\n' + code, 'ascii')
    program.link(unit, dest, 'native', ())
    return code


FLIP = bytes(reversed(range(256)))
HALF = bytes(x // 2 for x in range(256))


class ByteOwnershipTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory(prefix='sakust ownership ')
        cls.addClassCleanup(temp.cleanup)
        cls.root = Path(temp.name)
        path = cls.root / 'main.sak'
        path.write_text(SOURCE, 'ascii')
        program = compile_source_file(path)
        cls.fast = cls.root / 'fast.exe'
        cls.eager = cls.root / 'eager.exe'
        cls.code = build(program, cls.fast)
        build(program, cls.eager, checked=True)
        cls.path = cls.root / 'input A.bin'

    def check_output(self, expected, *args, stdin=b''):
        for exe in (self.fast, self.eager):
            p = subprocess.run([exe, *args], input=stdin, capture_output=True, timeout=30)
            self.assertEqual((p.returncode, p.stderr), (0, b''))
            self.assertTrue(p.stdout == expected, (exe.name, len(p.stdout), len(expected)))

    def test_only_proven_last_uses_can_reuse_a_read(self):
        for name, count in [('chain', 2), ('choice', 2), ('shared', 0), ('aliases', 0),
                            ('repeated', 0), ('mixed', 2), ('consume', 2)]:
            body = self.code.split(f'sk_fn_{len(name)}_{name}(')[2].split('\n}')[0]
            self.assertEqual(body.count('sk_private_read('), count, name)
            if count == 0:
                self.assertIn('sk_fn_6_invert(', body, name)

    def test_whole_records_slices_arrays_structs_defer_and_multiple_iterations(self):
        raw = bytes(range(256)) * 256
        inv, half = raw.translate(FLIP), raw.translate(HALF)
        self.path.write_bytes(raw)
        expected = ((inv + half) * 2 + inv + raw + half + raw + inv + raw + inv + raw[1:15]
                    + half + raw + (inv + raw) * 2 + inv * 9)
        self.check_output(expected, self.path)
        self.assertTrue(self.path.read_bytes() == raw)

    def test_line_windows_keep_escaped_text_and_unread_tail(self):
        first, second = 'запись'.encode(), 'écran'.encode()
        middle = bytes(range(129))
        for tail in (b'', b'ABC', bytes(range(256)) * 255):
            raw = first + b'\r\n' + middle + second + b'\n' + tail
            self.path.write_bytes(raw)
            self.check_output(first + middle.translate(FLIP) + second + tail.translate(HALF), self.path, 'line')
            self.assertTrue(self.path.read_bytes() == raw)

    def test_chunk_and_remaining_stdin(self):
        for n in (0, 1, 31, 65535, 65536, 65537, 139059):
            raw = (bytes(range(256)) * (n // 256 + 1))[:n]
            self.check_output(raw[:65536].translate(FLIP) + raw[65536:].translate(HALF), stdin=raw)


class ByteTransformExampleTests(unittest.TestCase):
    def test_stream_boundaries_arguments_and_open_error(self):
        with tempfile.TemporaryDirectory(prefix='sakust stream ') as tmp:
            exe = Path(tmp) / 'convert.exe'
            code = build(compile_source_file(ROOT / 'examples/byte_transform.sak'), exe)
            body = code.split('sk_fn_7_convert(')[2].split('\n}')[0]
            self.assertEqual(body.count('sk_private_read('), 4)
            self.assertNotIn('sk_packed_map(', body)
            self.assertNotIn('sk_byte_array(', body)
            path = Path(tmp) / 'stream.bin'
            for args, status in [((), 2), ((path,), 2), ((path, 'invalid'), 2), ((path, 'invert', 'x'), 2),
                                 ((path, 'lower'), 1)]:
                p = subprocess.run([exe, *args], capture_output=True, timeout=15)
                self.assertEqual((p.returncode, p.stdout), (status, b''))
                self.assertTrue(p.stderr)
            square = bytes(x * x // 255 for x in range(256))
            for n in (0, 1, 31, 32, 33, 65535, 65536, 65537, 3 * 65536 + 29):
                raw = (bytes(range(256)) * (n // 256 + 1))[:n]
                path.write_bytes(raw)
                for mode, table in [('lower', bytes(range(256)).lower()), ('invert', FLIP),
                                    ('square', square), ('negative', square.translate(FLIP))]:
                    p = subprocess.run([exe, path, mode], capture_output=True, timeout=20)
                    self.assertEqual((p.returncode, p.stderr), (0, b''))
                    self.assertTrue(p.stdout == raw.translate(table), (mode, n))
                    self.assertTrue(path.read_bytes() == raw)
