"""Run the bundled WebAssembly commands through the lab host and Node's WASI."""

import base64
from hashlib import sha256
from html import unescape
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

from sakust.compiler import compile_source_file
from sakust.formatter import format_source
from sakust.source import SourceFile


ROOT = Path(__file__).resolve().parents[1]
LAB = ROOT / 'site/lab'
ZIG = shutil.which(os.environ.get('SAKUST_ZIG', 'zig'))
NODE = shutil.which('node')
CASES = {
    'cart': [('7 120', '720\n'), ('8 120', '720\n'), ('0 350', '0\n'),
             ('1000000 1000000', '750000000000\n'), ('-1 3', None), ('1', None),
             ('  8\t 12\r\n', '72\n'), ('1\u00a02', None)],
    'words': [('липа дуб липа', '2\nлипа 2\nдуб 1\n'),
              ('Дом дом\nдом! Дом', '3\nДом 2\nдом 1\nдом! 1\n'), ('', '0\n'),
              ('\tа\u00a0б\nа\u00a0б   в  ', '2\nа\u00a0б 2\nв 1\n'), ('\r\n\t  ', '0\n'),
              ('🐈\t' * 500, '1\n🐈 500\n'), ('я' * 4096, '1\n' + 'я' * 4096 + ' 1\n')],
    'records': [('1,Солярис\n2,Дюна', '["Солярис","Дюна"]\n'),
                ('1,"Земля, море"\n2,"Порт ""Мир"""', '["Земля, море","Порт \\"Мир\\""]\n'),
                ('1,Солярис\n2,Дюна,1965', None), ('1,"слово', None),
                ('1,"книга,\nсерия ""А"""\r\n2,\r\n3," часть 2 "',
                 '["книга,\\nсерия \\"А\\"",""," часть 2 "]\n'),
                ('01,"one\ntwo"\r\n02,', '["one\\ntwo",""]\n'), ('', '[]\n')],
    'threshold': [('200 40 300 200 220 40', '[300,220]\ntrue\nfalse\n'),
                  ('50 51 51 60', '[51,51,60]\ntrue\ntrue\n'), ('100', '[]\nfalse\ntrue\n'),
                  ('  4\t3\n4\r\n5  ', '[5]\ntrue\nfalse\n'),
                  ('4 3 4 4', '[]\nfalse\nfalse\n'), ('0 1 x', None), ('', None)],
    'release': [('007,2,007,2\n7,3,7,3\n010,1,010,1', '{"rows":3,"units":6}\n'),
                ('007,2,007,2\n7,3,7,3\n010,1,10,1', None),
                ('A,9223372036854775807,A,9223372036854775807\nB,1,B,1', None),
                ('A,9223372036854775807,A,9223372036854775807', '{"rows":1,"units":9223372036854775807}\n'),
                ('a,2,a,02', None), ('a,0,a,0', None), (',1,,1', None), ('', None),
                ('"A,\nB",3,"A,\nB",3\r\nx,2,x,2', '{"rows":2,"units":5}\n'),
                ('a,3,a', None), ('1,"abc', None), ('"A,B",02,"A,B",02', '{"rows":1,"units":2}\n')],
}

# Supply only the browser worker message port. All guest I/O goes through worker.js.
RUN_WORKER = '''
const fs = require('node:fs');
const {name, binary, input} = JSON.parse(fs.readFileSync(0, 'utf8'));
const {explain, mismatch} = require(process.argv[2]);
global.self = {postMessage: msg => {
    if (!msg.error) {
        msg.reason = explain(name, input, msg.stdout, msg.stderr);
        msg.lines = [mismatch(msg.stdout, msg.stdout), mismatch(msg.stdout, msg.stdout + 'extra')];
    }
    process.stdout.write(JSON.stringify(msg));
}};
require(process.argv[1]);
self.onmessage({data:{binary, input:new TextEncoder().encode(input), maxOutput:32768}});
'''


class LabSources(unittest.TestCase):
    def test_every_visible_sample_has_a_source_file_and_reference_case(self):
        fragment = (LAB / 'fragment.html').read_text('utf-8')
        sections = re.findall(r'<section id="(\w+)"[^>]*>(.*?)</section>', fragment, re.S)
        self.assertEqual([name for name, _ in sections], list(CASES))
        for name, html in sections:
            source = LAB / f'{name}.sak'
            self.assertIn(f'href="lab/{source.name}" download', html)
            self.assertIn(f'data-lab-source="{source.name}"', html)
            samples = [unescape(s) for s in re.findall(r'data-stdin="([^"]*)"', html)]
            self.assertEqual(samples, [s for s, _ in CASES[name][:3]])
            text = source.read_text('utf-8')
            self.assertEqual(format_source(SourceFile(str(source), text)), text)
            compile_source_file(source)


@unittest.skipUnless(ZIG and NODE, 'requires Zig 0.14.1 and Node.js WASI')
class LabRuntime(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory(prefix='sakust lab ')
        cls.addClassCleanup(temp.cleanup)
        cls.root = Path(temp.name)
        subprocess.run([sys.executable, LAB / 'build.py', cls.root], cwd=ROOT, check=True, timeout=180)
        output = cls.root / 'lab'
        subprocess.run([NODE, '--check', output / 'lab.js'], check=True, timeout=15)
        bundle = (output / 'lab.js').read_text('utf-8')
        cls.binaries = json.loads(re.search(r'^const programs = (.+);$', bundle, re.M)[1])
        cls.worker = json.loads(re.search(r'^const workerSource = (.+);$', bundle, re.M)[1])
        (cls.root / 'worker.cjs').write_text(cls.worker, encoding='utf-8')

    def worker_run(self, name, text):
        data = json.dumps({'name': name, 'binary': self.binaries[name], 'input': text}).encode()
        result = subprocess.run([NODE, '-e', RUN_WORKER, self.root / 'worker.cjs', LAB / 'feedback.js'],
                                input=data, capture_output=True, timeout=10)
        self.assertEqual((result.returncode, result.stderr), (0, b''))
        return json.loads(result.stdout)

    def test_downloads_and_wasi_match_on_samples_and_edge_cases(self):
        self.assertEqual(set(self.binaries), set(CASES))
        self.assertEqual(self.worker, (LAB / 'worker.js').read_text('utf-8'))
        for name, cases in CASES.items():
            source = LAB / f'{name}.sak'
            self.assertEqual((self.root / 'lab' / source.name).read_bytes(), source.read_bytes())
            wasm = self.root / f'{name}.wasm'
            wasm.write_bytes(base64.b64decode(self.binaries[name], validate=True))
            for text, expected in cases:
                with self.subTest(name=name, text=text[:30]):
                    node = subprocess.run([NODE, '--no-warnings', ROOT / 'tests/wasi.cjs', wasm],
                                          input=text.encode(), capture_output=True, cwd=self.root, timeout=10)
                    actual = self.worker_run(name, text)
                    reason = actual.pop('reason')
                    self.assertTrue(reason)
                    self.assertNotRegex(reason, 'NaN|undefined')
                    self.assertEqual(actual.pop('lines'), [0, len(node.stdout.splitlines()) + 1])
                    if name == 'release' and expected:
                        self.assertIn(str(json.loads(expected)['units']), reason)
                    self.assertEqual(actual, {'code': node.returncode, 'stdout': node.stdout.decode(),
                                              'stderr': node.stderr.decode()})
                    if expected is None:
                        self.assertEqual((actual['code'], actual['stdout']), (1, ''))
                        self.assertTrue(actual['stderr'])
                    else:
                        self.assertEqual(actual, {'code': 0, 'stdout': expected, 'stderr': ''})

    def test_build_is_reproducible_from_another_working_directory(self):
        subprocess.run([sys.executable, LAB / 'build.py', 'repeat'], cwd=self.root, check=True, timeout=180)
        first = self.root / 'lab/lab.js'
        second = self.root / 'repeat/lab/lab.js'
        self.assertEqual(sha256(first.read_bytes()).digest(), sha256(second.read_bytes()).digest())

    def test_prediction_line_and_optional_newline(self):
        script = r'''
            const {mismatch} = require(process.argv[1]);
            const expected = '[]\nfalse\ntrue\n';
            for (const [guess, line] of [[expected, 0], [expected.trimEnd(), 0],
                    [expected + '\n', 4], ['[]\nfalse', 3], ['[]\nFalse\ntrue', 2],
                    [' []\nfalse\ntrue', 1]]) {
                if (mismatch(expected, guess) !== line) throw Error(guess);
            }
        '''
        subprocess.run([NODE, '-e', script, LAB / 'feedback.js'], check=True, timeout=10)

    def test_release_stops_at_the_first_changed_field_and_preserves_large_counts(self):
        for text, message, hint in [
            (CASES['release'][1][0], 'Запись 3. Номер заказа пуст или изменён.', '010'),
            (CASES['release'][2][0], 'Запись 2. Сумма не помещается в Int.', 'до сложения'),
            ('a,1,a,01\nb,2,c,2', 'Запись 1. Запись количества изменилась.', '01'),
        ]:
            with self.subTest(message=message):
                actual = self.worker_run('release', text)
                self.assertEqual(actual['stderr'].strip(), message)
                self.assertIn(hint, actual['reason'])

    def test_output_limit_discards_partial_data(self):
        # JSON quotes each control character with a six-byte escape sequence.
        limit = '1,' + '\x01' * 5460 + 'abc'
        actual = self.worker_run('records', limit)
        self.assertEqual(len(actual['stdout'].encode()), 32768)
        self.assertEqual(json.loads(actual['stdout']), [limit[2:]])
        self.assertEqual(self.worker_run('records', limit + 'd'), {'error': 'output'})
        self.assertEqual(self.worker_run('records', '1,' + '\x01' * 8190), {'error': 'output'})
