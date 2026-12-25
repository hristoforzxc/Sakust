"""Both path grammars are independent of the operating system and filesystem."""

import json
import ntpath
import os
from pathlib import Path
import posixpath
import random
import shutil
import subprocess
import tempfile
import unittest

from sakust.compiler import build_executable, compile_source_file
from sakust.native import compile_c_file


ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / 'examples/report_path.sak'
READER = '''
import std.path;
import std.json;

func main() {
    for row in lines(read_stdin()) {
        let doc = std.json.parse(row);
        assert(doc.ok, doc.error);
        let fields = std.json.elements(doc.value);
        var style = std.path.Style::Posix;
        if std.json.text(fields[0]) == "windows" { style = ::Windows; }
        let path = std.json.text(fields[1]);
        let part = std.json.text(fields[2]);
        let name = std.path.basename(style, path);
        let stem = std.path.stem(style, path);
        let ext = std.path.extension(style, path);
        let norm = std.path.normalize(style, path);
        assert(stem + ext == name, "lost a piece of the filename");
        assert(std.path.normalize(style, norm) == norm, "normalization must be idempotent");
        let result = [std.json.quote(std.path.dirname(style, path)), std.json.quote(name),
                      std.json.quote(stem), std.json.quote(ext), std.json.quote(norm),
                      str(std.path.is_absolute(style, path)), std.json.quote(std.path.combine(style, path, part))];
        print("[" + join(result, ",") + "]");
    }
}
'''


def comparisons():
    """Use Python only on the shared, ordinary subset of each grammar."""
    rng = random.Random(4713)
    names = ['a', 'b', 'ж', '🫖', '資料', 'a.b.c', '.env', '...csv', '.x.y', 'é', 'e\u0301', 'x y']
    for style, api in [('posix', posixpath), ('windows', ntpath)]:
        if style == 'posix':
            roots, seps = ['', '/', '//', '///'], ['/', '//', '///']
            tails = ['', '.', '..', 'file', '茶/x', '/root', '//share', r'c:\x']
        else:
            roots, seps = ['', 'C:', 'c:/', 'Z:\\', '//server/share/'], ['/', '\\', '/\\', '//']
            tails = ['', '.', '..', 'file', '茶/x', '/root', 'C:book', 'c:book', 'D:new', 'D:/data', '//box/sh/x']
        for _ in range(320):
            path = rng.choice(roots) + rng.choice(names)
            for _ in range(rng.randrange(7)):
                path += rng.choice(seps) + rng.choice([*names, '.', '..'])
            if rng.randrange(4) == 0:
                path += rng.choice(seps)
            part = rng.choice(tails)
            head, base = api.split(path)
            stem, ext = api.splitext(base)
            yield (style, path, part), [head, base, stem, ext, api.normpath(path), api.isabs(path), api.join(path, part)]


# Each row specifies the grammar, the original path, the part to append, and
# the expected dirname, basename, stem, extension, normalized path, is_absolute and combined path.
FIXTURES = [
    (('posix', '', ''), ['', '', '', '', '.', False, '']),
    (('posix', '/', '..'), ['/', '', '', '', '/', True, '/..']),
    (('posix', '//', 'x'), ['//', '', '', '', '//', True, '//x']),
    (('posix', '///x', ''), ['///', 'x', 'x', '', '/x', True, '///x/']),
    (('posix', 'a//b///', '/c'), ['a//b', '', '', '', 'a/b', False, '/c']),
    (('posix', '../../a/..', 'b'), ['../../a', '..', '..', '', '../..', False, '../../a/../b']),
    (('posix', '//a/../../x', 'y'), ['//a/../..', 'x', 'x', '', '//x', True, '//a/../../x/y']),
    (('posix', '...file', 'x'), ['', '...file', '...file', '', '...file', False, '...file/x']),
    (('posix', 'file.', ''), ['', 'file.', 'file', '.', 'file.', False, 'file./']),
    (('posix', r'C:\dir\a.b', 'd'), ['', r'C:\dir\a.b', r'C:\dir\a', '.b', r'C:\dir\a.b', False, r'C:\dir\a.b/d']),
    (('windows', '', ''), ['', '', '', '', '.', False, '']),
    (('windows', 'C:', 'x'), ['C:', '', '', '', 'C:', False, 'C:x']),
    (('windows', 'C:.', ''), ['C:', '.', '.', '', 'C:', False, 'C:.\\']),
    (('windows', 'C:foo/..', 'x'), ['C:foo', '..', '..', '', 'C:', False, r'C:foo/..\x']),
    (('windows', 'C:/', '..'), ['C:/', '', '', '', 'C:\\', True, 'C:/..']),
    (('windows', 'C:////x', 'c:b'), ['C:/', 'x', 'x', '', r'C:\x', True, r'c:////x\b']),
    (('windows', 'C:/a', '/b'), ['C:/', 'a', 'a', '', r'C:\a', True, 'C:/b']),
    (('windows', 'C:/a', 'D:b'), ['C:/', 'a', 'a', '', r'C:\a', True, 'D:b']),
    (('windows', 'C:/a', 'c:/b'), ['C:/', 'a', 'a', '', r'C:\a', True, 'c:/b']),
    (('windows', 'C:/a', 'c:b'), ['C:/', 'a', 'a', '', r'C:\a', True, r'c:/a\b']),
    (('windows', r'\x', 'y'), ['\\', 'x', 'x', '', r'\x', False, r'\x\y']),
    (('windows', '/../../x', 'y'), ['/../..', 'x', 'x', '', r'\x', False, r'/../../x\y']),
    (('windows', '//host', 'x'), ['/', 'host', 'host', '', r'\host', False, r'//host\x']),
    (('windows', '//h/s', 'x'), ['//h/s', '', '', '', r'\\h\s', True, r'//h/s\x']),
    (('windows', '//h/s', ''), ['//h/s', '', '', '', r'\\h\s', True, '//h/s']),
    (('windows', '//h/s.a/', '/b'), ['//h/s.a/', '', '', '', '\\\\h\\s.a\\', True, '//h/s.a/b']),
    (('windows', '//h/s/x', '//h/s'), ['//h/s/', 'x', 'x', '', r'\\h\s\x', True, '//h/s']),
    (('windows', r'\\h\s\..\..\x', r'\y'), [r'\\h\s\..\..', 'x', 'x', '', r'\\h\s\x', True, r'\\h\s\y']),
    (('windows', '7:/x', 'y'), ['7:', 'x', 'x', '', r'7:\x', False, r'7:/x\y']),
    (('windows', '//店/🍵/a.表.csv', 'b'), ['//店/🍵/', 'a.表.csv', 'a.表', '.csv', r'\\店\🍵\a.表.csv', True,
                                            r'//店/🍵/a.表.csv\b']),
]


class PathTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        source = cls.root / 'reader.sak'
        source.write_text(READER, encoding='utf-8')
        cls.program = compile_source_file(source)
        cls.command = [build_executable(cls.program, cls.root / 'reader.exe')]

    def verify(self, command, cases):
        rows = list(cases)
        data = ''.join(json.dumps(row, ensure_ascii=False) + '\n' for row, _ in rows)
        r = subprocess.run(command, input=data.encode(), cwd=self.root, capture_output=True, timeout=30)
        self.assertEqual((r.returncode, r.stderr), (0, b''))
        output = r.stdout.splitlines()
        self.assertEqual(len(output), len(rows))
        for (row, expected), result in zip(rows, output, strict=True):
            self.assertEqual(json.loads(result), expected, row)

    def test_roots_drives_unc_and_extensions(self):
        self.verify(self.command, FIXTURES)

    def test_python_compatible_subset(self):
        self.verify(self.command, comparisons())

    def test_long_path_and_parent_stack(self):
        path = '茶/' * 12000 + '../' * 12001 + 'a.b'
        self.verify(self.command, [(('posix', path, 'z'), [path[:-4], 'a.b', 'a', '.b', '../a.b', False, path + '/z'])])

    def test_collection_while_combining_slices(self):
        c = self.root / 'stress.c'
        c.write_text('#define SK_GC_STRESS 1\n' + self.program.emit_c(), encoding='ascii')
        exe = self.root / 'stress.exe'
        compile_c_file(c, exe)
        self.verify([exe], FIXTURES)

    def report(self, command):
        for args, code, out, error in [
            (['posix', 'orders.csv'], 0, 'reports/orders.summary.json\n', ''),
            (['posix', '/a/../b/чай.12.csv'], 0, '/b/reports/чай.12.summary.json\n', ''),
            (['windows', 'C:отчёт.csv'], 0, 'C:reports\\отчёт.summary.json\n', ''),
            (['windows', '//shop/stock/📦.csv'], 0, '\\\\shop\\stock\\reports\\📦.summary.json\n', ''),
            (['windows', 'x.csv/'], 1, '', 'expected a .csv filename\n'),
            (['posix', '.csv'], 1, '', 'expected a .csv filename\n'),
            (['other', 'a.csv'], 2, '', 'usage: report_path posix|windows SOURCE.csv\n'),
            ([], 2, '', 'usage: report_path posix|windows SOURCE.csv\n'),
        ]:
            r = subprocess.run([*command, *args], input=b'', capture_output=True, timeout=10, cwd=self.root)
            self.assertEqual((r.returncode, r.stdout, r.stderr), (code, out.encode(), error.encode()), args)

    def test_report_path_cli(self):
        self.report([build_executable(compile_source_file(APP), self.root / 'report.exe')])

    @unittest.skipUnless(shutil.which(os.environ.get('SAKUST_ZIG', 'zig')) and shutil.which('node'),
                         'requires Zig and Node.js')
    def test_wasi_matches_both_grammars_and_cli(self):
        node = ['node', '--no-warnings', ROOT / 'tests/wasi.cjs']
        wasm = build_executable(self.program, self.root / 'reader.wasm', 'wasm32-wasi')
        self.verify([*node, wasm], [*FIXTURES, *comparisons()])
        report = build_executable(compile_source_file(APP), self.root / 'report.wasm', 'wasm32-wasi')
        self.report([*node, report])
