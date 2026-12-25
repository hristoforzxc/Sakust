import os
from pathlib import Path
import random
import shutil
import subprocess
import tempfile
import unittest

from sakust.compiler import build_executable, compile_source_file


class UnicodeTests(unittest.TestCase):
    def check_affixes(self, target):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / 'affixes.sak'
            source.write_text(r'''
                import std.utf8;
                func main() {
                    let cases = split(read_stdin(), "\n");
                    for text in cases {
                        for part in cases {
                            print(std.utf8.starts_with(text, part));
                            print(std.utf8.ends_with(text, part));
                        }
                    }
                }
            ''', encoding='utf-8')
            if target == 'wasm32-wasi':
                wasm = build_executable(compile_source_file(source), root / 'affixes.wasm', target)
                command = ['node', '--no-warnings', Path(__file__).with_name('wasi.cjs'), wasm]
            else:
                command = [build_executable(compile_source_file(source), root / 'affixes.exe')]
            cases = ['', '0', '0x', 'a', 'A', '🐈', '🐈xxx', 'xxx🐈', 'чай', 'чайник', 'Чай',
                     'é', 'e', 'e\u0301', 'file:', 'file:x', 'file🐈', 'склад.db', '中文',
                     'x', 'ещё чай', 'чай.jsonl', 'ЧАЙ', 'й', '.jsonl']
            want = ''.join(str(match).lower() + '\n' for text in cases for part in cases
                           for match in (text.startswith(part), text.endswith(part)))
            got = subprocess.check_output(command, cwd=root, input='\n'.join(cases).encode(), timeout=10)
            self.assertEqual(got, want.encode())
            invalid = subprocess.run(command, cwd=root, input=b'file:\0data', capture_output=True, timeout=10)
            self.assertEqual((invalid.returncode, invalid.stdout), (70, b''))
            self.assertIn(b'NUL', invalid.stderr)

    def test_prefix_and_suffix_match_exact_bytes_across_scalar_boundaries(self):
        self.check_affixes('native')

    @unittest.skipUnless(shutil.which(os.environ.get('SAKUST_ZIG', 'zig')) and shutil.which('node'),
                         'requires Zig and Node.js')
    def test_wasi_prefix_and_suffix(self):
        self.check_affixes('wasm32-wasi')

    def test_scalar_offsets_and_substrings_preserve_utf8(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / 'unicode.sak'
            source.write_text('''
                import std.utf8;
                func main() {
                    let s = read_stdin();
                    if arg_count() > 0 {
                        let n = parse_int(arg_at(0));
                        if arg_count() == 1 { print(std.utf8.code_at(s, n)); }
                        else { print(std.utf8.substring(s, n, parse_int(arg_at(1)))); }
                        return;
                    }
                    let size = std.utf8.count(s);
                    print(size);
                    var i = 0;
                    while i < len(s) {
                        print(str(i) + ":" + str(std.utf8.code_at(s, i)));
                        i = std.utf8.next_offset(s, i);
                    }
                    write_stdout(std.utf8.substring(s, size / 3, 2 * size / 3));
                }
            ''', encoding='utf-8')
            exe = build_executable(compile_source_file(source), root / 'unicode.exe')
            rng = random.Random(772)
            data = ''.join(chr(cp) for cp in [1, 127, 128, 2047, 2048, 55295, 57344, 65535, 65536, 1114111,
                                              *(rng.randint(1, 1114111) for _ in range(3000))]
                           if not 0xd800 <= cp <= 0xdfff)
            for text in ['', 'е\u0308ж', 'a🐈ё中👩\u200d💻z', data]:
                rows = [str(len(text))]
                offset = 0
                for c in text:
                    rows.append(f'{offset}:{ord(c)}')
                    offset += len(c.encode())
                want = '\n'.join(rows) + '\n' + text[len(text)//3:2*len(text)//3]
                self.assertEqual(subprocess.check_output([exe], input=text.encode(), timeout=10), want.encode())
            for args in [('-1',), ('1',), ('4',), ('0', '2'), ('-1', '0'), ('1', '0')]:
                run = subprocess.run([exe, *args], input='🐈'.encode(), capture_output=True, timeout=10)
                self.assertEqual((run.returncode, run.stdout), (70, b''), args)
                self.assertIn(b'UTF-8', run.stderr)
