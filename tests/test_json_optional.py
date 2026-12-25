"""Exercise the same optional fields on native and WASI, with and without GC stress."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from sakust.compiler import build_executable, compile_source_file
from sakust.native import compile_c_file


ROOT = Path(__file__).resolve().parents[1]
WASI = shutil.which(os.environ.get('SAKUST_ZIG', 'zig')) and shutil.which('node')
# Explicit payload types also check the public signatures across modules.
GETTERS = {
    'value': ('std.json.Value', 'std.json.stringify(x)'),
    'object': ('std.json.Value', 'std.json.stringify(x)'),
    'array': ('Array<std.json.Value>', '"[" + join(array_map(x, std.json.stringify), ",") + "]"'),
    'string': ('String', 'std.json.quote(x)'),
    'boolean': ('Bool', 'str(x)'),
    'number_text': ('String', 'x'),
    'integer': ('Int', 'str(x)'),
    'decimal': ('Float', 'float_text(x)'),
}


def reader():
    source = '''
import std.json;
import std.json_field;
import std.result;

func churn() {
    for i in 0..6 { copy_text("temporary" + str(i)); }
}

func nested(doc: std.json.Value, key: String) -> std.result.Result<String, String> {
    match std.json_field.optional_object(doc, key)? {
        Missing { return ::Ok("missing object"); }
        Null { return ::Ok("null object"); }
        Present(obj) {
            match std.json_field.optional_integer(obj, "count")? {
                Missing { return ::Ok("missing count"); }
                Null { return ::Ok("null count"); }
                Present(n) { return ::Ok("present " + str(n)); }
            }
        }
    }
}

func read(line: String, mode: String, key: String) -> std.result.Result<String, String> {
    if mode == "nested" { return nested(std.json.parse(line).value, key); }
'''
    for mode, (payload, render) in GETTERS.items():
        source += f'''
    if mode == "{mode}" {{
        // Only the result retains the new document or its borrowed text.
        let r: std.result.Result<std.json_field.Field<{payload}>, String> =
            std.json_field.optional_{mode}(std.json.parse(copy_text(line)).value, key);
        churn();
        let field = r?;
        churn();
        match field {{
            Missing {{ return ::Ok("missing"); }}
            Null {{ return ::Ok("null"); }}
            Present(x) {{ return ::Ok("present " + {render}); }}
        }}
    }}
'''
    return source + '''
    return ::Err("unknown reader");
}

func main() {
    for line in lines(read_stdin()) {
        match read(line, arg_at(0), arg_at(1)) {
            Ok(text) { print(text); }
            Err(reason) { print("error " + reason); }
        }
    }
}
'''


class OptionalJsonTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        src = cls.root / 'reader.sak'
        src.write_text(reader(), encoding='utf-8')
        cls.program = compile_source_file(src)
        cls.example = compile_source_file(ROOT / 'examples/profile_patch.sak')

    def command(self, program, name, target, stress=False):
        output = self.root / (name + ('.exe' if target == 'native' else '.wasm'))
        if stress:
            c = output.with_suffix('.c')
            c.write_text('#define SK_GC_STRESS 1\n' + program.emit_c(), encoding='ascii')
            compile_c_file(c, output, target)
        else:
            build_executable(program, output, target)
        return [output] if target == 'native' else ['node', '--no-warnings', ROOT / 'tests/wasi.cjs', output]

    def rows(self, cmd, mode, cases, key='k'):
        data = ''.join(doc + '\n' for doc, _ in cases).encode()
        want = ''.join(text + '\n' for _, text in cases).encode()
        p = subprocess.run([*cmd, mode, key], input=data, capture_output=True, cwd=self.root, timeout=20)
        self.assertEqual((p.returncode, p.stderr), (0, b''), (mode, key))
        self.assertEqual(p.stdout, want, (mode, key))

    def contract(self, cmd):
        common = [
            ('{}', 'missing'), ('{"else":[{"k":1}]}', 'missing'), ('{"k":null}', 'null'),
            ('{', 'error field "k": expected object as parent, got invalid'),
            ('null', 'error field "k": expected object as parent, got null'),
            ('[]', 'error field "k": expected object as parent, got array'),
            ('false', 'error field "k": expected object as parent, got bool'),
            ('0', 'error field "k": expected object as parent, got number'),
            ('"k"', 'error field "k": expected object as parent, got string'),
        ]
        samples = {'object': '{"x":[1,null]}', 'array': '[1,{"n":true},null]', 'bool': 'false',
                   'string': '"null"', 'number': '0'}
        kinds = {'boolean': 'bool', 'number_text': 'number', 'integer': 'number', 'decimal': 'number'}
        extra = {
            'object': [('{}', 'present {}')],
            'array': [('[]', 'present []'), ('[[],{}]', 'present [[],{}]')],
            'boolean': [('true', 'present true')],
            'string': [('""', 'present ""'), (r'"\uD83D\uDE3A\n"', r'present "😺\n"')],
            'number_text': [('-0.0300E+42', 'present -0.0300E+42'), ('1e400', 'present 1e400')],
            'integer': [('-0', 'present 0'), ('9223372036854775807', 'present 9223372036854775807'),
                        ('-9223372036854775808', 'present -9223372036854775808'),
                        ('9223372036854775808', 'error field "k": Int parsing overflow'),
                        ('-9223372036854775809', 'error field "k": Int parsing overflow'),
                        ('1.0', 'error field "k": invalid decimal Int'),
                        ('1e0', 'error field "k": invalid decimal Int')],
            'decimal': [('2.5e2', 'present 250'), ('-0.25', 'present -0.25'),
                        ('1e400', 'error field "k": Float parsing overflow'),
                        ('1e-500', 'error field "k": Float parsing underflow')],
        }
        for mode in GETTERS:
            expected = kinds.get(mode, mode)
            cases = common.copy()
            for actual, value in samples.items():
                result = ('present ' + value if mode == 'value' or actual == expected else
                          f'error field "k": expected {expected}, got {actual}')
                cases.append(('{"k":' + value + '}', result))
            cases.extend(('{"k":' + value + '}', result) for value, result in extra.get(mode, []))
            with self.subTest(mode=mode):
                self.rows(cmd, mode, cases)
        self.rows(cmd, 'nested', [
            ('{}', 'missing object'), ('{"k":null}', 'null object'), ('{"k":{}}', 'missing count'),
            ('{"k":{"count":null}}', 'null count'), ('{"k":{"count":0}}', 'present 0'),
            ('{"k":{"deep":{"count":7}},"count":9}', 'missing count'),
            ('{"k":[]}', 'error field "k": expected object, got array'),
            ('{"k":{"count":"1"}}', 'error field "count": expected number, got string'),
            ('{"k":{"count":1.1}}', 'error field "count": invalid decimal Int'),
        ])
        key = 'a/"\n~🐈'
        quoted = json.dumps(key, ensure_ascii=False)
        self.rows(cmd, 'integer', [(json.dumps({key: 42}), 'present 42'),
                                   (json.dumps({key: '1'}), f'error field {quoted}: expected number, got string'),
                                   (json.dumps({key: 2**63}), f'error field {quoted}: Int parsing overflow')], key)
        self.rows(cmd, 'string', [('{"":""}', 'present ""'), ('{}', 'missing'), ('{"":null}', 'null')], '')
        for mode in ['string', 'array', 'object', 'value']:
            rows = []
            for i in range(24):
                s = 'чай🐈' + str(i) + ('\t\n"' if i % 3 == 0 else '')
                item = s if mode == 'string' else [{'s': s}, [i, None]] if mode == 'array' else {'s': s}
                doc = {'skip': [{'k': None}], 'k': item, 'tail': 37}
                rows.append((json.dumps(doc, ensure_ascii=i % 2 == 0),
                             'present ' + json.dumps(item, ensure_ascii=False, separators=(',', ':'))))
            self.rows(cmd, mode, rows)

    def check_example(self, cmd):
        for doc, action in [({}, {'action': 'keep'}), ({'profile': None}, {'action': 'clear_profile'}),
                            ({'profile': {}}, {'action': 'keep'}),
                            ({'profile': {'nickname': None}}, {'action': 'clear_nickname'}),
                            *[({'profile': {'nickname': s}}, {'action': 'set_nickname', 'value': s})
                              for s in ['', 'null', 'кот🐈"\n']]]:
            p = subprocess.run(cmd, input=json.dumps(doc).encode(), capture_output=True, cwd=self.root, timeout=10)
            want = json.dumps(action, ensure_ascii=False, separators=(',', ':')) + '\n'
            self.assertEqual((p.returncode, p.stdout, p.stderr), (0, want.encode(), b''), doc)
        for raw, code, error in [(b'{', 1, 'JSON byte 1:'), (b'\xff', 1, 'UTF-8'),
                                 (b'[]', 1, 'field "profile": expected object as parent, got array'),
                                 (b'{"profile":true}', 1, 'field "profile": expected object, got bool'),
                                 (b'{"profile":{"nickname":1}}', 1, 'field "nickname": expected string, got number'),
                                 (b'{}', 2, 'usage:')]:
            args = ['extra'] if code == 2 else []
            p = subprocess.run([*cmd, *args], input=raw, capture_output=True, cwd=self.root, timeout=10)
            self.assertEqual((p.returncode, p.stdout, p.stderr.count(b'\n')), (code, b'', 1), raw)
            self.assertIn(error.encode(), p.stderr)

    def test_native(self):
        self.contract(self.command(self.program, 'reader', 'native'))

    def test_native_gc_stress(self):
        self.contract(self.command(self.program, 'stress', 'native', stress=True))

    def test_native_profile_patch(self):
        self.check_example(self.command(self.example, 'profile', 'native'))

    @unittest.skipUnless(WASI, 'requires Zig and Node.js')
    def test_wasi(self):
        self.contract(self.command(self.program, 'reader', 'wasm32-wasi'))

    @unittest.skipUnless(WASI, 'requires Zig and Node.js')
    def test_wasi_gc_stress(self):
        self.contract(self.command(self.program, 'stress', 'wasm32-wasi', stress=True))

    @unittest.skipUnless(WASI, 'requires Zig and Node.js')
    def test_wasi_profile_patch(self):
        self.check_example(self.command(self.example, 'profile', 'wasm32-wasi'))
