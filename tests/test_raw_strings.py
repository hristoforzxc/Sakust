"""Raw source text must survive formatting, editor requests and both code generators."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from sakust.compiler import build_executable, compile_source_file
from sakust.editor import code_tokens
from sakust.formatter import format_source
from sakust.lexer import Lexer
from sakust.source import CompileError, SourceFile

ROOT = Path(__file__).resolve().parents[1]
ZIG = shutil.which(os.environ.get('SAKUST_ZIG', 'zig'))
NODE = shutil.which('node')
HTML = r'''
  <article lang="ru" data-path="C:\articles\new">
    <p>Привет 🫖 &amp; 你好</p>
    <script>const badge = {unread: 2}; // no escape: \t\q</script>

  </article>
'''


class RawStringTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix='sakust raw ')
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / 'main.sak'

    def compile(self, text):
        self.path.write_bytes(text.encode())
        return compile_source_file(self.path)

    def test_literal_spans_comments_completions_and_roundtrip(self):
        code = 'func main(){let html="""' + HTML + '"""; /* outside */print(html);}'
        src = SourceFile(str(self.path), code)
        comments = []
        tokens = Lexer(src, comments=comments).tokenize()
        self.assertEqual([c.text for c in comments], ['/* outside */'])
        raw, = [t for t in tokens if t.kind == 'STRING']
        self.assertEqual(raw.literal, HTML)
        self.assertEqual(code[raw.span.start:raw.span.end], '"""' + HTML + '"""')
        for at in [code.index('article'), code.index('unread'), raw.span.end - 1]:
            self.assertIsNone(code_tokens(src, at))
        self.assertEqual(code_tokens(src, raw.span.end)[-1], raw)
        pretty = format_source(src)
        self.assertIn('    let html = """' + HTML + '""";', pretty)
        self.assertEqual(format_source(SourceFile(str(self.path), pretty)), pretty)
        app = self.compile('\ufeff' + pretty.replace('\n', '\r\n'))
        exe = build_executable(app, self.path.with_suffix('.exe'))
        self.assertEqual(subprocess.check_output([exe], timeout=15), HTML.encode() + b'\n')

    def test_empty_quotes_multiline_cr_and_interpolation(self):
        code = r'''func main() {
            print("""""");
            print("""a"b""c{d}""");
            print(f"{len("""\n""")}");
            print("""A
B
C""" + "\nD");
        }'''
        app = self.compile(code.replace('A\nB\nC', 'A\rB\r\nC'))
        exe = build_executable(app, self.path.with_suffix('.exe'))
        self.assertEqual(subprocess.check_output([exe], timeout=15), b'\na"b""c{d}\n2\nA\nB\nC\nD\n')

    def test_unclosed_raw_nul_and_errors_after_multiline_literal(self):
        for expr, expected, where in [
            ('"""a\nb', 'unterminated raw string', (2, 7)),
            ('"""a\n\0b"""', 'NUL', (2, 7)),
            ('"a\nb"', 'unescaped newline', (2, 9)),
            ('f"""abc"""', 'cannot use the f prefix', (2, 7)),
            ('f"{"""x\ny"""}"', 'interpolation cannot contain a newline', (2, 14)),
            ('"""a\nb\nc""");\nprint(missing', 'missing', (5, 7)),
        ]:
            with self.subTest(expr=expr):
                with self.assertRaisesRegex(CompileError, expected) as error:
                    self.compile('func main() {\nprint(' + expr + ');\n}')
                self.assertEqual(error.exception.diagnostic()['start'], where)

    def test_large_payload_is_static_deduplicated_and_zero_terminated(self):
        body = HTML * 640
        data = body.encode()
        self.assertGreater(len(data), 65536)
        code = ('func page() -> String {return """' + body + '""";}\n'
                'func main(){let x = page();assert(x == """' + body + '""", "value");'
                'print(f"{len(x)}"); print(x);}')
        program = self.compile(code)
        c = program.emit_c()
        self.assertEqual(c.count('static const unsigned char sk_literal_bytes_'), 1)
        self.assertTrue(c.isascii())
        self.assertEqual(c, program.emit_c())
        exe = build_executable(program, self.path.with_suffix('.exe'))
        self.assertEqual(subprocess.check_output([exe], timeout=15), str(len(data)).encode() + b'\n' + data + b'\n')

    @unittest.skipUnless(NODE and ZIG, 'requires Node and Zig')
    def test_wasi_uses_the_same_raw_bytes(self):
        body = HTML * 30
        app = self.compile('func main(){print("""' + body + '""");}')
        exe = build_executable(app, self.path.with_suffix('.wasm'), 'wasm32-wasi')
        result = subprocess.check_output([NODE, '--no-warnings', ROOT / 'tests/wasi.cjs', exe], timeout=15)
        self.assertEqual(result, body.encode() + b'\n')

    @unittest.skipUnless(NODE, 'requires Node')
    def test_book_highlighting_and_vscode_precedence(self):
        rules = json.loads((ROOT / 'editors/vscode/sakust.tmLanguage.json').read_bytes())['patterns']
        starts = [r.get('begin') for r in rules]
        self.assertLess(starts.index('"""'), starts.index('"'))
        script = '''import {highlight} from './tools/book/highlight.mjs';
const text = process.argv[1];
process.stdout.write(highlight(text, x => x));'''
        raw = '"""' + HTML + '"""'
        result = subprocess.check_output([NODE, '--input-type=module', '-e', script, raw + ' true'], cwd=ROOT)
        self.assertEqual(result.decode(), f'<span class="string">{raw}</span> <span class="keyword">true</span>')
