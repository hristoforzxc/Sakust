import json
import os
from pathlib import Path
import random
import shutil
import subprocess
import tempfile
import unittest

from sakust.compiler import build_executable, compile_source_file
from sakust.native import compile_c_file


ROOT = Path(__file__).resolve().parents[1]
READER = '''
import std.json;
import std.json_field;
import std.result;

func read(v: std.json.Value, key: String, mode: String) -> std.result.Result<String, String> {
    if mode == "string" { return ::Ok(std.json.quote(std.json_field.string(v, key)?)); }
    if mode == "integer" { return ::Ok(str(std.json_field.integer(v, key)?)); }
    if mode == "decimal" { return ::Ok(float_text(std.json_field.decimal(v, key)?)); }
    if mode == "boolean" { return ::Ok(str(std.json_field.boolean(v, key)?)); }
    if mode == "number_text" { return std.json_field.number_text(v, key); }
    if mode == "array" { return ::Ok(str(len(std.json_field.array(v, key)?))); }
    if mode == "nested" {
        return ::Ok(str(std.json_field.integer(std.json_field.object(v, key)?, "count")?));
    }
    return ::Ok(std.json.stringify(std.json_field.value(v, key)?));
}

func main() {
    for line in lines(read_stdin()) {
        let doc = std.json.parse(line);
        match read(doc.value, arg_at(1), arg_at(0)) {
            Ok(value) { print("ok " + value); }
            Err(reason) { print("error " + reason); }
        }
    }
}
'''


class JsonFieldTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        source = cls.root / 'read.sak'
        source.write_text(READER, encoding='utf-8')
        cls.program = compile_source_file(source)
        cls.native = [build_executable(cls.program, cls.root / 'read.exe')]

    def check(self, command, mode, cases, key='k'):
        data = ''.join(doc + '\n' for doc, _ in cases).encode()
        expected = ''.join(row + '\n' for _, row in cases).encode()
        run = subprocess.run([*command, mode, key], input=data, capture_output=True, cwd=self.root, timeout=20)
        self.assertEqual((run.returncode, run.stderr), (0, b''), mode)
        self.assertEqual(run.stdout, expected, mode)

    def check_contract(self, command):
        self.check(command, 'value', [('{}', 'error field "k": missing'), ('{"k":null}', 'ok null'),
                                      ('{"k":[]}', 'ok []'), ('{"k":false}', 'ok false'),
                                      ('[]', 'error field "k": expected object as parent, got array'),
                                      ('{', 'error field "k": expected object as parent, got invalid')])
        self.check(command, 'string', [('{}', 'error field "k": missing'), ('{"k":""}', 'ok ""'),
                                       ('{"k":"null"}', 'ok "null"'), ('{"k":null}', 'error field "k": expected string, got null'),
                                       ('{"k":0}', 'error field "k": expected string, got number'),
                                       (r'{"k":"\uD83D\uDE3A\n"}', r'ok "😺\n"')])
        self.check(command, 'boolean', [('{"k":false}', 'ok false'), ('{"k":true}', 'ok true'),
                                        ('{"k":"true"}', 'error field "k": expected bool, got string'),
                                        ('{"k":1}', 'error field "k": expected bool, got number')])
        self.check(command, 'integer', [('{"k":-0}', 'ok 0'), ('{"k":9223372036854775807}', 'ok 9223372036854775807'),
                                        ('{"k":-9223372036854775808}', 'ok -9223372036854775808'),
                                        ('{"k":9223372036854775808}', 'error field "k": Int parsing overflow'),
                                        ('{"k":-9223372036854775809}', 'error field "k": Int parsing overflow'),
                                        ('{"k":1e0}', 'error field "k": invalid decimal Int'),
                                        ('{"k":1.0}', 'error field "k": invalid decimal Int'),
                                        ('{"k":"12"}', 'error field "k": expected number, got string')])
        self.check(command, 'decimal', [('{"k":2.5e2}', 'ok 250'), ('{"k":-0.25}', 'ok -0.25'),
                                        ('{"k":1e400}', 'error field "k": Float parsing overflow'),
                                        ('{"k":1e-500}', 'error field "k": Float parsing underflow'),
                                        ('{"k":"1"}', 'error field "k": expected number, got string')])
        self.check(command, 'number_text', [('{"k":-0.0300E+42}', 'ok -0.0300E+42'), ('{"k":1e400}', 'ok 1e400'),
                                            ('{"k":false}', 'error field "k": expected number, got bool')])
        self.check(command, 'array', [('{"k":[]}', 'ok 0'), ('{"k":[1,[2],null]}', 'ok 3'),
                                      ('{"k":{}}', 'error field "k": expected array, got object')])
        self.check(command, 'nested', [('{"k":{"count":42}}', 'ok 42'), ('{}', 'error field "k": missing'),
                                       ('{"k":[]}', 'error field "k": expected object, got array'),
                                       ('{"k":{}}', 'error field "count": missing'),
                                       ('{"k":{"count":null}}', 'error field "count": expected number, got null')])
        key = 'a/"\n~🐈'
        self.check(command, 'string', [(json.dumps({key: 'ok'}), 'ok "ok"'),
                                       ('{}', 'error field ' + json.dumps(key, ensure_ascii=False) + ': missing')], key)
        self.check(command, 'integer', [('{"":0}', 'ok 0'), ('{}', 'error field "": missing')], '')

    def test_native_fields(self):
        self.check_contract(self.native)

    @unittest.skipUnless(shutil.which(os.environ.get('SAKUST_ZIG', 'zig')) and shutil.which('node'),
                         'requires Zig and Node.js')
    def test_wasi_fields(self):
        wasm = build_executable(self.program, self.root / 'read.wasm', 'wasm32-wasi')
        self.check_contract(['node', '--no-warnings', ROOT / 'tests/wasi.cjs', wasm])

    def test_escaped_and_borrowed_strings_survive_collection(self):
        c = self.root / 'stress.c'
        c.write_text('#define SK_GC_STRESS 1\n' + self.program.emit_c(), encoding='ascii')
        exe = self.root / 'stress.exe'
        compile_c_file(c, exe)
        rng = random.Random(308)
        cases = []
        for i in range(150):
            value = ''.join(rng.choices('Aё🐈🧋中/"\\\t\n', k=rng.randrange(40)))
            obj = {'before': [{'k': None}], 'k': value, 'after': 12}
            cases.append((json.dumps(obj, ensure_ascii=i % 2 == 0), 'ok ' + json.dumps(value, ensure_ascii=False)))
        self.check([exe], 'string', cases)
