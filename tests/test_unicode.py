from pathlib import Path
import random
import subprocess
import tempfile
import unittest

from sakust.compiler import build_executable, compile_source_file


class UnicodeTests(unittest.TestCase):
    def test_suffix_comparison_can_begin_inside_a_scalar(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / 'suffix.sak'
            source.write_text('''
                import std.utf8;
                func main() {
                    for text in ["", "x", "🐈xxx", "чай", "ещё чай", "чай.jsonl", "ЧАЙ"] {
                        for suffix in ["", "чай", "й", ".jsonl", "🐈xxx"] {
                            print(std.utf8.ends_with(text, suffix));
                        }
                    }
                }
            ''', encoding='utf-8')
            exe = build_executable(compile_source_file(source), root / 'suffix.exe')
            want = ''.join(str(text.endswith(s)).lower() + '\n'
                           for text in ['', 'x', '🐈xxx', 'чай', 'ещё чай', 'чай.jsonl', 'ЧАЙ']
                           for s in ['', 'чай', 'й', '.jsonl', '🐈xxx'])
            self.assertEqual(subprocess.check_output([exe], timeout=10), want.encode())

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
