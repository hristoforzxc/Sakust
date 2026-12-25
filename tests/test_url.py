"""The portable component codec and URL parser must also work without an HTTP runtime."""

import os
from pathlib import Path
import random
import shutil
import subprocess
import tempfile
import unittest
from urllib.parse import quote

from sakust.compiler import build_executable, compile_source_file


PROGRAM = '''
import std.url;

func main() {
    while true {
        let line = try_read_line();
        assert(line.ok, line.error);
        if line.done { break; }
        if arg_count() == 0 {
            print(std.url.encode_component(line.value));
        } else if arg_at(0) == "decode" {
            let decoded = std.url.decode_component(line.value);
            if decoded.ok { print(decoded.value); }
            else { assert(decoded.value == "" && len(decoded.error) > 0, "failed decode"); print("error"); }
        } else {
            let url = std.url.parse_http(line.value);
            if url.ok { print(url.scheme + ":" + url.host + ":" + str(url.port) + ":" + url.target); }
            else { assert(len(url.error) > 0, "no reason"); print("error"); }
        }
    }
}
'''


class UrlTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.src = self.root / 'url.sak'
        self.src.write_text(PROGRAM, encoding='utf-8')

    def check_codec(self, command):
        rng = random.Random(218)
        alphabet = ''.join(chr(n) for n in range(32, 127)) + 'éё北京🍵\t'
        values = ['', alphabet, 'a+b c%2F', 'ч' * 1024, 'Z_~-.', '🌲', 'é', 'é']
        values += [''.join(rng.choices(alphabet, k=rng.randrange(75))) for _ in range(250)]
        raw = ''.join(v + '\n' for v in values).encode()
        expected = ''.join(quote(v, safe='') + '\n' for v in values).encode()
        self.assertEqual(subprocess.check_output(command, input=raw, cwd=self.root, timeout=20), expected)
        decoded = subprocess.check_output([*command, 'decode'], input=expected, cwd=self.root, timeout=20)
        self.assertEqual(decoded, raw)
        invalid = b'abc%\n%2\n%zx\n%00\n%80\n%ed%a0%80\n%c0%af\n%F0%9F\n'
        cases = invalid + 'a+b%2bc%20/%25\n%252F\nчай%21\n'.encode()
        self.assertEqual(subprocess.check_output([*command, 'decode'], input=cases, cwd=self.root, timeout=20),
                         b'error\n' * 8 + 'a+b+c /%\n%2F\nчай!\n'.encode())

    def test_encode_and_decode_utf8_without_form_semantics(self):
        self.check_codec([build_executable(compile_source_file(self.src), self.root / 'url.exe')])

    @unittest.skipUnless(shutil.which(os.environ.get('SAKUST_ZIG', 'zig')) and shutil.which('node'),
                         'requires Zig and Node.js')
    def test_wasi_needs_no_system_network_library(self):
        wasm = build_executable(compile_source_file(self.src), self.root / 'url.wasm', 'wasm32-wasi')
        command = ['node', '--no-warnings', Path(__file__).with_name('wasi.cjs'), wasm]
        self.check_codec(command)
        self.check_http(command)

    def test_authority_and_origin_form_are_unambiguous(self):
        self.check_http([build_executable(compile_source_file(self.src), self.root / 'url.exe')])

    def check_http(self, command):
        inputs = ['http://localhost', 'https://www.example.org?x=1', 'http://127.0.0.1:65535/a%20b?x=1&x=2',
                  'https://a-b.test:0443//v1', 'https://xn--e1afmkfd.xn--p1ai/']
        expected = ['http:localhost:80:/', 'https:www.example.org:443:/?x=1',
                    'http:127.0.0.1:65535:/a%20b?x=1&x=2', 'https:a-b.test:443://v1',
                    'https:xn--e1afmkfd.xn--p1ai:443:/']
        invalid = ['https://a..b', 'https://-start', 'http://end-', 'http://.test', 'http://a:999999999999999999999',
                   'http://a:1:2', 'http://a/?x=%%', 'http://a/\t', 'https://a' + 'b' * 63, 'http://a/' + 'x' * 8192,
                   'http://ч.рф/', 'я', 'ab🙂cd', 'http://host/%e', '', 'http:/', 'https:/',
                   'HTTP://host', 'xhttp://host']
        data = '\n'.join(inputs + invalid).encode()
        got = subprocess.check_output([*command, 'parse'], input=data, cwd=self.root, timeout=15)
        self.assertEqual(got.decode().splitlines(), expected + ['error'] * len(invalid))
