"""Drive the public stdio protocol, including edits which never reach disk."""

from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from sakust.project import Project, init_package


def message(method, ident=None, **params):
    packet = {'jsonrpc': '2.0', 'method': method, 'params': params}
    if ident is not None:
        packet['id'] = ident
    data = json.dumps(packet, ensure_ascii=False).encode()
    return f'Content-Length: {len(data)}\r\n\r\n'.encode() + data


START = message('initialize', 0, capabilities={'textDocument': {
    'documentSymbol': {'hierarchicalDocumentSymbolSupport': True}}}) + message('initialized')
STOP = message('shutdown', 'end') + message('exit')


def opened(path, text):
    return message('textDocument/didOpen', textDocument={
        'uri': path.as_uri(), 'languageId': 'sakust', 'version': 1, 'text': text})


def changed(path, text, version=2):
    return message('textDocument/didChange', textDocument={'uri': path.as_uri(), 'version': version},
                   contentChanges=[{'text': text}])


def closed(path):
    return message('textDocument/didClose', textDocument={'uri': path.as_uri()})


def position(line, character):
    return {'line': line, 'character': character}


def region(line, start, end):
    return {'start': position(line, start), 'end': position(line, end)}


def query(method, ident, path, line, column, **options):
    return message('textDocument/' + method, ident, textDocument={'uri': path.as_uri()},
                   position=position(line, column), **options)


class LanguageServerTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix='sakust #ёж ')
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.path = self.root / 'main.sak'

    def exchange(self, data, expected=0):
        proc = subprocess.run([sys.executable, '-m', 'sakust', 'lsp'], input=data,
                              capture_output=True, timeout=15, cwd=Path(__file__).resolve().parents[1])
        self.assertEqual((proc.returncode, proc.stderr), (expected, b''))
        stream = BytesIO(proc.stdout)
        replies, reports = {}, []
        while header := stream.readline():
            self.assertRegex(header, rb'^Content-Length: [0-9]+\r\n$')
            self.assertEqual(stream.readline(), b'\r\n')
            packet = json.loads(stream.read(int(header.split(b':')[1])))
            self.assertEqual(packet['jsonrpc'], '2.0')
            if 'id' in packet:
                self.assertNotIn(packet['id'], replies)
                replies[packet['id']] = packet
            else:
                self.assertEqual(packet['method'], 'textDocument/publishDiagnostics')
                reports.append(packet['params'])
        return replies, reports

    def test_interpolation_navigation_rename_and_utf16_diagnostics(self):
        p = self.path
        line = '    print(f"🐘 {{amount}} {amount} {f"x{amount + 1}"}");'
        text = 'func main() {\r\n    let amount = 5;\r\n' + line + '\r\n}'
        # One extra UTF-16 unit for the elephant, including the nested field.
        first, last = line.index('{amount} {') + 2, line.rindex('amount') + 1
        broken = text.replace('amount +', 'absent +')
        replies, reports = self.exchange(START + opened(p, text) +
            query('hover', 1, p, 2, last) + query('definition', 2, p, 2, last) +
            query('rename', 3, p, 2, first, newName='total') +
            query('completion', 4, p, 2, line.index('{{') + 2) +
            query('completion', 5, p, 2, line.index('{{') + 4) +
            query('completion', 6, p, 2, first) +
            changed(p, broken) + changed(p, text, 3) + STOP)
        self.assertIn('amount: Int', replies[1]['result']['contents']['value'])
        self.assertEqual(replies[2]['result'], {'uri': p.as_uri(), 'range': region(1, 8, 14)})
        edits = replies[3]['result']['changes'][p.as_uri()]
        self.assertEqual(edits, [{'range': region(row, at, at + 6), 'newText': 'total'}
                                 for row, at in [(1, 8), (2, first), (2, last)]])
        self.assertEqual(replies[4]['result'], [])
        self.assertEqual(replies[5]['result'], [])
        self.assertIn('amount', {item['label'] for item in replies[6]['result']})
        self.assertEqual([len(r['diagnostics']) for r in reports], [0, 1, 0])
        self.assertEqual(reports[1]['diagnostics'][0]['range'], region(2, last, last + 6))

    def test_unfinished_map_keys_in_nested_interpolations_and_statement_blocks(self):
        p = self.path
        base = ('struct Point { name: String; price: Int; } func pick<T, U>(v: T, skip: U) -> T { return v; }\n'
                'func main() { let p = Point { name: "ёж", price: 5 };\n')
        lines = ['print(f"🐘 { {p.', 'print(f"{ {p.name: 1, p.na', 'print(f"{ {f"k{p.',
                 'print(f"{f"🐘 { {p.pr', 'let data = {p.', 'let data = {"a": {p.',
                 'let data = {"a": p.', 'if true { { print(f"{p.', 'let z = Point { name: p.',
                 'let data = {f"{ {p.', 'let data = {"z": 1, f"{p.',
                 'print(f"{ {"a": pick<Int, Map<String, Int>>(1, {p.',
                 'let data = {"a": pick<Int, Map<String, Int>>(1, {f"{p.',
                 'let data = {"a": pick(1, {p.', 'let data = {"a": 1 < 2, p.',
                 'let data: Map<String, Int>={p.']
        packet = START
        for i, line in enumerate(lines, 1):
            packet += opened(p, base + line) if i == 1 else changed(p, base + line, i)
            packet += query('completion', i, p, 2, len(line.encode('utf-16-le')) // 2)
        replies, _ = self.exchange(packet + STOP)
        for i, line in enumerate(lines, 1):
            with self.subTest(line=line):
                self.assertEqual({c['label']: c['detail'] for c in replies[i]['result']},
                                 {'name': 'String', 'price': 'Int'})

    def test_struct_literal_completion_skips_supplied_fields_and_keeps_generic_types(self):
        p = self.path
        base = 'struct Pair<T> { tag: String; data: T; } func main() { '
        a = base + 'let item = Pair<Int> { '
        b = base + 'print(f"{Pair<Array<Int>> { tag: "k", d'
        c = b + 'ata: [1] }.tag}"); }'
        replies, reports = self.exchange(START + opened(p, a) + query('completion', 1, p, 0, len(a)) +
            changed(p, b) + query('completion', 2, p, 0, len(b)) +
            changed(p, c, 3) + query('completion', 3, p, 0, len(b)) + STOP)
        self.assertEqual(reports[-1]['diagnostics'], [])
        self.assertEqual({v['label']: v['detail'] for v in replies[1]['result']}, {'tag': 'String', 'data': 'Int'})
        for i in (2, 3):
            self.assertEqual(replies[i]['result'], [{'label': 'data', 'detail': 'Array<Int>', 'kind': 5}])

    def test_partial_struct_field_keeps_later_siblings_and_incomplete_loop_headers(self):
        p = self.path
        base = 'struct Point { name: String; price: Int; } func main() { let p = Point { name: "x", price: 9 }; '
        lines = ['let a = Point { n@, price: 9 }; }', 'let a = Point { price: 9, n@: }; }',
                 'if f"{Point { n@ /*field*/, price: 9 }.name}" == "x" {} }',
                 'if f"{p.@', 'while f"{p.@', 'for s in [f"{p.@', 'if f"{ {p.@']
        packet = START
        for i, line in enumerate(lines, 1):
            text = base + line.replace('@', '')
            packet += opened(p, text) if i == 1 else changed(p, text, i)
            packet += query('completion', i, p, 0, len(base) + line.index('@'))
        replies, _ = self.exchange(packet + STOP)
        for i, line in enumerate(lines, 1):
            with self.subTest(line=line):
                self.assertEqual({c['label'] for c in replies[i]['result']},
                                 {'name'} if i <= 3 else {'name', 'price'})

    def test_terminal_loop_diagnostics_follow_an_unsaved_break(self):
        src = 'func main() -> Int { while true { if arg_count() == 0 { continue; } return 4; } }'
        unsafe = src.replace('continue;', 'break;')
        _, reports = self.exchange(START + opened(self.path, src) + changed(self.path, unsafe) +
                                   changed(self.path, src, 3) + STOP)
        self.assertEqual([len(r['diagnostics']) for r in reports], [0, 1, 0])
        self.assertIn('may finish without returning Int', reports[1]['diagnostics'][0]['message'])

    def signature_cases(self, cases, extra=b''):
        data = START + extra
        for i, (source, *_) in enumerate(cases, 1):
            left, right = source.split('§')
            line = left.count('\n')
            column = len(left.split('\n')[-1].encode('utf-16-le')) // 2
            data += opened(self.path, left + right) if i == 1 else changed(self.path, left + right, i)
            data += query('signatureHelp', i, self.path, line, column)
        replies, _ = self.exchange(data + STOP)
        self.assertEqual(replies[0]['result']['capabilities']['signatureHelpProvider'],
                         {'triggerCharacters': ['(', ','], 'retriggerCharacters': [')']})
        for i, (source, label, active) in enumerate(cases, 1):
            with self.subTest(source=source):
                result = replies[i]['result']
                if label is None:
                    self.assertIsNone(result)
                    continue
                self.assertIsNotNone(result)
                sig = result['signatures'][result['activeSignature']]
                self.assertEqual(sig['label'], label)
                self.assertEqual(result.get('activeParameter'), active)
                if active is not None:
                    self.assertIn(sig['parameters'][active]['label'], label)

    def test_fixed_width_signatures_members_and_diagnostics(self):
        self.signature_cases([
            ('func main(){let a: Array<I16> = array_filled(3, §', 'array_filled(length: Int, value: T) -> Array<T>', 1),
            ('func main(){try_to_u8(§', 'try_to_u8(value: Int) -> U8Result', 0),
            ('func main(){to_i32(§', 'to_i32(value: Int) -> I32', 0),
            ('func main(){try_read_chunk(§', 'try_read_chunk(size: Int) -> BytesResult', 0),
            ('func main(){var a = [1]; append_from(a, a, 0, §',
             'append_from(dest: Array<T>, source: Array<T>, start: Int, count: Int) -> Unit', 3),
            ('func main(){var a: Array<U8> = [0]; let b = encode_utf8("x"); append_from(a, b, §0, 1);}',
             'append_from(dest: Array<U8>, source: Bytes, start: Int, count: Int) -> Unit', 2),
            ('func main(){var a = [1]; copy_into(a, 0, a, 0, §',
             'copy_into(dest: Array<T>, at: Int, source: Array<T>, start: Int, count: Int) -> Unit', 4),
            ('func main(){var a: Array<U8> = [0]; let b = encode_utf8("x"); copy_into(a, 0, b, §0, 1);}',
             'copy_into(dest: Array<U8>, at: Int, source: Bytes, start: Int, count: Int) -> Unit', 3),
            ('func main(){var a: Array<U8> = [0]; let b = encode_utf8("x"); copy_into(a, 0, b, 0, §',
             'copy_into(dest: Array<U8>, at: Int, source: Bytes, start: Int, count: Int) -> Unit', 4),
            ('func main(){take_bytes(§', 'take_bytes(items: Array<U8>) -> Bytes', 0),
            ('func main(){byte_array(§', 'byte_array(value: Bytes) -> Array<U8>', 0),
            ('func main(){bytes_from(§', 'bytes_from(value: Array<Int> | Array<U8>) -> Bytes', 0),
        ])
        p = self.path
        line = '    let digits: Array<U8> = array_filled(7, 255);'
        src = 'func main() {\n' + line + '\n    let r = try_to_i16(1);\n    print(r.value);\n}'
        before = src.split('r.value')[0] + 'r.'
        bad = src.replace('255', '256')
        replies, reports = self.exchange(START + opened(p, src) + query('hover', 1, p, 1, line.index('digits')) +
            query('completion', 2, p, 1, 4) + changed(p, before) + query('completion', 3, p, 3, 12) +
            changed(p, bad, 3) + changed(p, src, 4) + STOP)
        self.assertIn('digits: Array<U8>', replies[1]['result']['contents']['value'])
        labels = [v['label'] for v in replies[2]['result']]
        for label in ('I32', 'U8', 'I16Result', 'array_filled', 'try_to_u32', 'byte_array', 'take_bytes', 'copy_into', 'append_from', 'try_read_chunk'):
            self.assertEqual(labels.count(label), 1, label)
        self.assertEqual({v['label']: v['detail'] for v in replies[3]['result']},
                         {'ok': 'Bool', 'value': 'I16', 'error': 'String'})
        issue, = reports[-2]['diagnostics']
        self.assertEqual(issue['range'], region(1, line.index('255'), line.index('255') + 3))
        self.assertIn('outside the U8 range (0..255)', issue['message'])
        self.assertEqual(reports[-1]['diagnostics'], [])

    def test_signature_nested_calls_generics_and_interpolation(self):
        replace = 'replace(text: String, old: String, new: String) -> String'
        pair = 'pair<T, U>(x: T, y: U) -> T'
        definition = 'func pair<T,U>(x:T,y:U)->T{return x;} '
        self.signature_cases([
            ('func main(){replace(§', replace, 0),
            ('func main(){replace("x", /* , */ §"y", "z");}', replace, 1),
            ('func main(){replace(join(["x,", "y"], §","), "a", "b");}',
             'join(items: Array<String>, separator: String) -> String', 1),
            ('func main(){replace(join(["x,", "y"], ",")§, "a", "b");}', replace, 0),
            ('func main(){replace(f"{{a,}} {max(1, 2)}", "a", §', replace, 2),
            ('func main(){\r\n print(f"ёж😀 {f"{max(1, §', 'max(a: Int, b: Int) -> Int', 1),
            ('func main(){array_fold([1,2], 0, (n, §x) => n+x);}',
             'array_fold(items: Array<T>, initial: U, step: (U, T) => U) -> U', 2),
            (definition + 'func main(){pair({"x":1,"y":2}, §', pair, 1),
            (definition + 'func main(){pair(1<2, §3>(2));}', 'pair<Bool, Bool>(x: Bool, y: Bool) -> Bool', 1),
            ('func main(){pair(1, §2);} ' + definition, 'pair<Int, Int>(x: Int, y: Int) -> Int', 1),
            ('func main(){pair<Int,Map<String, Int>>(1, §} ' + definition,
             'pair<Int, Map<String, Int>>(x: Int, y: Map<String, Int>) -> Int', 1),
            (definition + 'func main(){replace(pair<String, §Int>("x", 2), "x", "y");}', replace, 0),
            (definition + 'func main(){pair(pair<Array<Int>,Map<String,Int>>([1], {"x":1}), §', pair, 1),
            ('func main(){slice(bytes_from([1,2]), §0, 1);}', 'slice(value: Bytes, start: Int, end: Int) -> Bytes', 1),
            ('func main(){slice(encode_utf8("ab"), §', 'slice(value: Bytes, start: Int, end: Int) -> Bytes', 1),
            ('func main(){byte_at(slice(bytes_from([1,2]), 0, 1), §', 'byte_at(value: Bytes, index: Int) -> Int', 1),
            ('func main(){byte_at(decode_utf8(bytes_from([1])), §', 'byte_at(value: String, index: Int) -> Int', 1),
            ('func main(){arg_count(§);}', 'arg_count() -> Int', None),
        ])

    def test_map_and_array_mutation_signatures_follow_the_first_argument(self):
        self.signature_cases([
            ('func main(){var m:Map<Int, String> = {}; reserve(m, §',
             'reserve(map: Map<K, V>, capacity: Int) -> Unit', 1),
            ('func f(m:Map<Int, Array<Bool>>){clear(§m);}', 'clear(map: Map<K, V>) -> Unit', 0),
            ('func main(){var m={1:2}; map_remove(m, §', 'map_remove(map: Map<K, V>, key: K) -> Bool', 1),
            ('func main(){var xs=[1]; reserve(xs, §', 'reserve(items: Array<T>, capacity: Int) -> Unit', 1),
            ('func f(xs:Array<String>){clear(§xs);}', 'clear(items: Array<T>) -> Unit', 0),
        ])

    def test_signature_incomplete_overloads_use_the_type_in_scope(self):
        binary = 'slice(value: Bytes, start: Int, end: Int) -> Bytes'
        string = 'slice(value: String, start: Int, end: Int) -> String'
        byte = 'byte_at(value: Bytes, index: Int) -> Int'
        self.signature_cases([
            ('func main(){let data=encode_utf8("🐘"); slice(data, §', binary, 1),
            ('func take(data:Bytes){byte_at(data, §', byte, 1),
            ('func take(data:Bytes){if true { let data="x"; slice(data, 0, §', string, 2),
            ('func take(data:Bytes){{ let data="x"; } slice(data, §', binary, 1),
            ('struct Blob { raw: Bytes; } func get(b:Blob){byte_at(b.raw, §', byte, 1),
            ('func main(){let xs=[encode_utf8("hi")]; array_map(xs, x => byte_at(x, §', byte, 1),
            ('import blob; func main(){byte_at(blob.read(), §', byte, 1),
            ('func main(){slice(missing, §', 'slice(value: String | Bytes, start: Int, end: Int) -> String | Bytes', 1),
            ('func main(){byte_at(§', 'byte_at(value: String | Bytes, index: Int) -> Int', 0),
        ], opened(self.root / 'blob.sak', 'pub func read()->Bytes { return encode_utf8("hi"); }'))

    def test_signature_without_an_index_can_read_a_complete_first_argument(self):
        from sakust.signature_help import signature_help
        from sakust.source import SourceFile

        text = 'func main(){let data=encode_utf8("🐘"); slice(data, 0, 1);}'
        source = SourceFile(str(self.path), text)
        for cursor in (text.index('slice(') + 6, text.index(', 0') + 1):
            result = signature_help(self.path, source, cursor, {self.path: text.encode()}, None)
            self.assertEqual(result['signatures'][result['activeSignature']]['label'],
                             'slice(value: Bytes, start: Int, end: Int) -> Bytes')

    def test_signature_during_unfinished_type_and_lambda_lists(self):
        replace = 'replace(text: String, old: String, new: String) -> String'
        pair = 'func pair<T,U>(x:T,y:U)->T{return x;} '
        fold = 'array_fold(items: Array<T>, initial: U, step: (U, T) => U) -> U'
        self.signature_cases([
            (pair + 'func main(){replace(pair<Int, §', replace, 0),
            (pair + 'func main(){replace(pair<T, §', replace, 0),
            (pair + 'func main(){replace(pair<Map<String, §>);}', replace, 0),
            ('func main(){replace("a", pair<String, §);} ' + pair, replace, 1),
            ('func main(){array_fold([1], 0, (sum, item§', fold, 2),
            ('func main(){array_fold([1], 0, (sum, item)§', fold, 2),
            ('func main(){array_fold([1], 0, (sum, item) => max(item, §', 'max(a: Int, b: Int) -> Int', 1),
            # A valid comparison followed by an argument separator must keep its meaning.
            ('func main(){let x=1; let y=2; assert(x<y, §"oops");}',
             'assert(condition: Bool, message: String) -> Unit', 1),
            (pair + 'func main(){let pair=1; let t=2; assert(pair<t, §"oops");',
             'assert(condition: Bool, message: String) -> Unit', 1),
            (pair + 'func main(){let pair=1; let t=2; let msg="oops"; assert(pair<t, §msg);',
             'assert(condition: Bool, message: String) -> Unit', 1),
        ])

    def test_signature_ignores_unrelated_bodies_and_recovers_declarations(self):
        label = 'use(x: Int) -> Unit'
        self.signature_cases([
            ('func broken(){let bad = ;} func main(){use(§);} func use(x:Int){}', label, 0),
            ('func main(){use(§);} func use(x:Int){let bad = ;}', label, 0),
            ('func main(){use(§\nextern func use(x:Int);', label, 0),
            ('func main(){use(§\nenum State { Empty; } func use(x:State){}', 'use(x: State) -> Unit', 0),
            ('func use(x:Int){} func main(){let enum=1; let extern=2; use(§', label, 0),
        ])

    def test_signature_help_uses_unsaved_public_imports_and_real_declared_types(self):
        module = self.root / 'ops.sak'
        module.write_text('pub func len(stale: Bool) {}', encoding='utf-8')
        lib = ('struct Secret { key: Int; } pub struct Box<T> { value: T; } '
               'pub func len<T:Number>(n:T, factor:T)->T{return n*factor;} '
               'pub func read(b: Box<Int>)->Int{return b.value;} '
               'func hidden() {} pub func blocked(xs: Array<Secret>) {}')
        prefix = 'import ops; func main(){'
        self.signature_cases([
            (prefix + 'ops.len(1, §', 'ops.len<T: Number>(n: T, factor: T) -> T', 1),
            (prefix + 'ops.len<Float>(1.0, §', 'ops.len<Float>(n: Float, factor: Float) -> Float', 1),
            (prefix + 'ops.read(§', 'ops.read(b: ops.Box<Int>) -> Int', 0),
            (prefix + 'len(§', 'len(value: String | Bytes | Array<T> | Map<K, V>) -> Int', 0),
            (prefix + 'ops.hidden(§', None, None), (prefix + 'ops.blocked(§', None, None),
            (prefix + 'ops.abs(§', None, None), ('func main(){ops.len(§', None, None),
            ('import std.result; import std.task; func main(){std.task.join(§',
             'std.task.join<T>(job: std.task.Task<T>) -> std.result.Result<T, String>', 0),
        ], opened(module, lib))

    def test_signature_no_call_in_literals_comments_declarations_or_after_close(self):
        self.signature_cases([(source, None, None) for source in [
            'func main(§', 'func max<T>(x: T, §', 'func main(){max(1,2)§;}', 'func main(){(§',
            'func main(){max(1, /* max(§ */ 2);}', 'func main(){print("max(§");}',
            'func main(){max(1, // foo(§', 'func main(){print(f"{{max(§}}");}',
            'func main(){print(f"{§{x}}");}', 'func main(){unknown(§', 'func main(){print(unknown(§',
        ]])

    def test_signature_help_covers_every_builtin_and_the_two_server_arities(self):
        from sakust.checker import BUILTIN_NAMES
        data = START + opened(self.path, '')
        for i, name in enumerate(sorted(BUILTIN_NAMES), 2):
            text = 'func main(){' + name + '('
            data += changed(self.path, text, i) + query('signatureHelp', name, self.path, 0, len(text))
        text = 'func main(){parallel_serve(server, 2, 1024, 100, 3, ctx, '
        replies, _ = self.exchange(data + changed(self.path, text, 500) +
                                   query('signatureHelp', 1, self.path, 0, len(text)) + STOP)
        for name in BUILTIN_NAMES:
            with self.subTest(name=name):
                result = replies[name]['result']
                for sig in result['signatures']:
                    self.assertTrue(sig['label'].startswith(name + '('))
                    for param in sig['parameters']:
                        self.assertIn(param['label'], sig['label'])
        self.assertEqual((replies[1]['result']['activeSignature'], replies[1]['result']['activeParameter']), (1, 6))

    def test_format_unsaved_text_with_type_errors_and_skip_broken_syntax(self):
        self.path.write_bytes(b'func main() {}\n')
        source = 'func main(){missing("😀");}'
        want = 'func main() {\n    missing("😀");\n}\n'
        def request(ident):
            return message('textDocument/formatting', ident, textDocument={'uri': self.path.as_uri()},
                           options={'tabSize': 4, 'insertSpaces': True})
        replies, reports = self.exchange(START + opened(self.path, source) + request(1) +
            changed(self.path, want) + request(2) + changed(self.path, 'func main(', 3) + request(3) + STOP)
        self.assertTrue(replies[0]['result']['capabilities'].get('documentFormattingProvider'))
        self.assertEqual(replies[1]['result'], [{'range': region(0, 0, len(source) + 1), 'newText': want}])
        self.assertEqual(replies[2]['result'], [])
        self.assertEqual(replies[3]['result'], [])
        self.assertIn('missing', reports[0]['diagnostics'][0]['message'])
        self.assertEqual(self.path.read_bytes(), b'func main() {}\n')

    def test_bom_counts_once_in_first_line_navigation_rename_and_call_positions(self):
        p = self.path
        first = '\ufefffunc main() { print("🐘"); let count = 1; max(count, 2);'
        second = '    print(count); }'
        # Each index already includes the BOM. The emoji needs one extra UTF-16 unit.
        decl, use, comma = first.index('count') + 1, first.rindex('count') + 1, first.index(',') + 1
        replies, reports = self.exchange(START + opened(p, first + '\r\n' + second) +
            query('prepareRename', 1, p, 0, use) + query('rename', 2, p, 0, use, newName='amount') +
            query('signatureHelp', 3, p, 0, comma) + query('signatureHelp', 4, p, 0, comma + 1) +
            message('textDocument/documentSymbol', 5, textDocument={'uri': p.as_uri()}) + STOP)
        self.assertFalse(any(r['diagnostics'] for r in reports), reports)
        self.assertEqual(replies[1]['result'], region(0, use, use + 5))
        self.assertEqual(replies[2]['result']['changes'][p.as_uri()], [
            {'range': region(line, start, start + 5), 'newText': 'amount'}
            for line, start in [(0, decl), (0, use), (1, second.index('count'))]])
        self.assertEqual([replies[i]['result']['activeParameter'] for i in (3, 4)], [0, 1])
        self.assertEqual(replies[5]['result'][0]['selectionRange'], region(0, 6, 10))

    def test_bom_in_open_import_survives_rechecks_and_quick_fixes(self):
        main, lib = self.path, self.root / 'lib.sak'
        body = '\ufeff/*🐘*/ pub func show() { print(1); }'
        caller = '\ufeffimport lib; func main() { lib.show(); }'
        pos, target, typo = caller.index('show'), body.index('show') + 1, body.index('print') + 1
        request = message('textDocument/codeAction', 3, textDocument={'uri': lib.as_uri()},
                          range=region(0, typo, typo), context={'diagnostics': []})
        replies, reports = self.exchange(START + opened(lib, body) + opened(main, caller) +
            query('definition', 1, main, 0, pos) +
            query('references', 2, main, 0, pos, context={'includeDeclaration': True}) +
            changed(lib, body.replace('print', 'prnit')) + request + changed(lib, body, 3) + STOP)
        declaration = {'uri': lib.as_uri(), 'range': region(0, target, target + 4)}
        self.assertEqual(replies[1]['result'], declaration)
        reference = {'uri': main.as_uri(), 'range': region(0, pos, pos + 4)}
        self.assertCountEqual(replies[2]['result'], [declaration, reference])
        diagnostics = [d for r in reports for d in r['diagnostics']]
        self.assertTrue(diagnostics)
        expected = region(0, typo, typo + 5)
        self.assertTrue(all(d['range'] == expected for d in diagnostics))
        action, = replies[3]['result']
        self.assertEqual(action['diagnostics'], diagnostics)
        self.assertEqual(action['edit']['changes'][lib.as_uri()], [{'range': expected, 'newText': 'print'}])
        self.assertEqual(reports[-1]['diagnostics'], [])

    def test_formatting_keeps_document_bom_crlf_and_utf16_end(self):
        source = '\ufefffunc main(){\r\nprint("😀");}'
        request = message('textDocument/formatting', 1, textDocument={'uri': self.path.as_uri()},
                          options={'tabSize': 2, 'insertSpaces': False})
        replies, _ = self.exchange(START + opened(self.path, source) + request + STOP)
        self.assertEqual(replies[1]['result'], [{'range': {'start': position(0, 1), 'end': position(1, 13)},
            'newText': 'func main() {\r\n    print("😀");\r\n}\r\n'}])

    def test_lifecycle_and_unknown_requests(self):
        replies, reports = self.exchange(message('unknown', 1) + START + message('unknown', 2) +
            message('$/cancelRequest', id=2) + message('shutdown', 3) + message('unknown', 4) + message('exit'))
        self.assertEqual(reports, [])
        self.assertEqual(replies[1]['error']['code'], -32002)
        caps = replies[0]['result']['capabilities']
        self.assertEqual(caps['positionEncoding'], 'utf-16')
        self.assertEqual(caps['textDocumentSync']['change'], 1)
        self.assertEqual(replies[2]['error']['code'], -32601)
        self.assertIsNone(replies[3]['result'])
        self.assertEqual(replies[4]['error']['code'], -32600)
        self.exchange(START + message('exit'), 1)

    def test_protocol_recovers_at_the_next_frame_after_invalid_json(self):
        replies, _ = self.exchange(b'Content-Length: 1\r\n\r\n{' + START + STOP)
        self.assertEqual(replies[None]['error']['code'], -32700)
        self.assertIsNone(replies['end']['result'])
        self.exchange(b'Content-Length: 999\r\n\r\n{}', 1)

    @unittest.skipUnless(os.name == 'nt', 'Windows drive letter in file URI')
    def test_vscode_percent_encoded_drive_is_decoded_once_and_original_uri_is_preserved(self):
        path = self.root / 'literal%20space.sak'
        uri = path.as_uri().replace(path.drive, path.drive[0].lower() + '%3A')
        text = 'func main() { let x = 2; print(x); }'
        replies, reports = self.exchange(START + message('textDocument/didOpen', textDocument={
            'uri': uri, 'languageId': 'sakust', 'version': 1, 'text': text}) +
            query('definition', 1, path, 0, text.rindex('x')) + STOP)
        self.assertEqual(replies[1]['result'], {'uri': uri, 'range': region(0, 18, 19)})
        self.assertEqual(reports[0]['uri'], uri)

    def test_parenthesized_array_mutation_is_a_single_reference(self):
        source = 'func main() { var xs = [1]; push((xs), 2); }'
        replies, _ = self.exchange(START + opened(self.path, source) +
            query('references', 1, self.path, 0, source.index('xs'), context={'includeDeclaration': False}) + STOP)
        self.assertEqual([loc['range'] for loc in replies[1]['result']], [region(0, 34, 36)])

    def test_imported_parallel_server_handler_has_a_definition_and_concrete_context_type(self):
        module = self.root / 'routes.sak'
        module.write_text('import std.server;\npub func serve<T>(r: Request, state: T) -> Reply {'
                          'return std.server.reply_text(200, r.method);}', encoding='utf-8')
        source = ('import std.server; import routes; func main() {'
                  'parallel_serve(std.server.listen(0), 2, 0, 500, 2, "tea", routes.serve);}')
        column = source.rindex('serve')
        replies, reports = self.exchange(START + opened(self.path, source) +
            query('definition', 1, self.path, 0, column) + query('hover', 2, self.path, 0, column) + STOP)
        self.assertFalse(any(r['diagnostics'] for r in reports), reports)
        self.assertEqual(replies[1]['result'], {'uri': module.as_uri(), 'range': region(1, 9, 14)})
        self.assertIn('state: String', replies[2]['result']['contents']['value'])

    def test_utf16_diagnostic_versions_ignore_stale_edit_and_clear_on_close(self):
        p = self.path
        bad = 'func main() {\r\n\tprint("ёж😀"); print(gone);\r\n}'
        good = bad.replace('gone', '1')
        replies, reports = self.exchange(START + opened(p, bad) + changed(p, good, 4) +
            changed(p, bad, 3) + changed(p, bad, 5) + closed(p) + STOP)
        self.assertEqual([len(r['diagnostics']) for r in reports], [1, 0, 1, 0])
        self.assertEqual([r['version'] for r in reports[:3]], [1, 4, 5])
        diag = reports[0]['diagnostics'][0]
        self.assertEqual(diag['range'], region(1, 22, 26))
        self.assertIn('gone', diag['message'])
        self.assertTrue(all(r['uri'] == p.as_uri() for r in reports))
        self.assertFalse(p.exists())

    def test_missing_import_can_be_opened_in_memory_and_closed(self):
        p, q = self.path, self.root / 'maths.sak'
        main = 'import maths; func main() { print(maths.inc(4)); }'
        lib = 'pub func inc(x: Int) -> Int { return x + 1; }'
        replies, reports = self.exchange(START + opened(p, main) + opened(q, lib) +
            query('definition', 1, p, 0, main.index('inc')) + closed(q) + STOP)
        self.assertEqual(replies[1]['result'], {'uri': q.as_uri(), 'range': region(0, 9, 12)})
        self.assertEqual([len(r['diagnostics']) for r in reports if r['uri'] == p.as_uri()], [1, 0, 1])
        self.assertEqual(list(self.root.iterdir()), [])

    def test_error_in_unopened_file_is_published_at_its_source_then_retracted(self):
        p, q = self.path, self.root / 'helper.sak'
        q.write_text('func f() { print(nope); }', encoding='utf-8')
        _, reports = self.exchange(START + opened(p, 'import helper; func main() {}') +
                                   changed(p, 'func main() {}') + STOP)
        related = [r for r in reports if r['uri'] == q.as_uri()]
        self.assertEqual(related[0]['diagnostics'][0]['range'], region(0, 17, 21))
        self.assertEqual(related[-1]['diagnostics'], [])

    def test_unsaved_dependency_rechecks_caller_but_never_rewrites_the_lock(self):
        lib, app = self.root / 'maths', self.root / 'app'
        init_package(lib, True)
        init_package(app, False)
        with (app / 'sakust.toml').open('a', encoding='utf-8') as manifest:
            manifest.write('maths = { path = "../maths", version = "0.1.0" }\n')
        lock = Project(app).write_lock()
        original = lock.read_bytes()
        p, q = app / 'src/main.sak', lib / 'src/lib.sak'
        source = 'import maths; func main() { print(maths.identity(3)); }'
        edit = 'pub func identity(x: Bool) -> Bool { return x; }'
        replies, reports = self.exchange(START + opened(p, source) + opened(q, edit) +
            closed(q) + query('hover', 1, p, 0, source.index('identity')) + STOP)
        errors = [r['diagnostics'] for r in reports if r['uri'] == p.as_uri()]
        self.assertIn('expected Bool, found Int', next(d[0]['message'] for d in errors if d))
        self.assertEqual(errors[-1], [])
        self.assertIn('-> Int', replies[1]['result']['contents']['value'])
        self.assertEqual(lock.read_bytes(), original)
        Project(app).verify_lock()
        q.write_text(edit, encoding='utf-8')
        _, reports = self.exchange(START + opened(p, source) + STOP)
        self.assertIn('sakust lock', reports[0]['diagnostics'][0]['message'])

    def test_array_callback_definition_hover_and_completion(self):
        p = self.path
        (self.root / 'ops.sak').write_text('pub func twice(x: Int) -> Int { return x*2; }', 'utf-8')
        line = 'func main() { let ys = array_map([1], ops.twice); }'
        src = 'import ops;\n' + line
        replies, reports = self.exchange(START + opened(p, src) +
            query('hover', 1, p, 1, line.index('array_map')) +
            query('definition', 2, p, 1, line.index('twice')) +
            query('hover', 3, p, 1, line.index('twice')) +
            query('completion', 4, p, 1, line.index('array_map')) + STOP)
        self.assertFalse(any(r['diagnostics'] for r in reports), reports)
        self.assertIn('array_map(Array<Int>, func) -> Array<Int>', replies[1]['result']['contents']['value'])
        self.assertEqual(replies[2]['result']['uri'], (self.root / 'ops.sak').as_uri())
        self.assertIn('twice(x: Int)', replies[3]['result']['contents']['value'])
        self.assertTrue({'array_map', 'array_filter', 'array_fold'} <= {v['label'] for v in replies[4]['result']})

    def test_lambda_parameter_capture_rename_and_no_duplicate_references(self):
        p = self.path
        line = '    let data = array_map([1], item => array_any([2], n => item + n > limit));'
        text = 'func main() {\n    let item = "outer"; let limit = 2;\n' + line + '\n    print(item);\n}'
        replies, reports = self.exchange(START + opened(p, text) +
            query('hover', 1, p, 2, line.index('=>')) +
            query('definition', 2, p, 2, line.rindex('item')) +
            query('rename', 3, p, 2, line.index('item'), newName='value') +
            query('references', 4, p, 2, line.index('limit'), context={'includeDeclaration': False}) +
            query('rename', 5, p, 2, line.index('item'), newName='limit') +
            query('completion', 6, p, 2, line.rindex('item')) +
            query('hover', 7, p, 2, line.index('array_any')) + STOP)
        self.assertFalse(any(r['diagnostics'] for r in reports), reports)
        self.assertIn('(Int) => Bool', replies[1]['result']['contents']['value'])
        start, end = line.index('item'), line.rindex('item')
        self.assertEqual(replies[2]['result']['range'], region(2, start, start + 4))
        edits = replies[3]['result']['changes'][p.as_uri()]
        self.assertEqual([e['range'] for e in edits], [region(2, at, at + 4) for at in (start, end)])
        at = line.index('limit')
        self.assertEqual([e['range'] for e in replies[4]['result']], [region(2, at, at + 5)])
        self.assertIn('change which declaration', replies[5]['error']['message'])
        items = {i['label']: i for i in replies[6]['result']}
        self.assertTrue({'item', 'limit', 'n', 'array_all', 'array_any'} <= items.keys())
        self.assertEqual(items['item']['detail'], 'Int')
        self.assertIn('array_any(Array<Int>, (Int) => Bool) -> Bool', replies[7]['result']['contents']['value'])

    def test_indexed_loop_hover_and_rename_keep_the_source_binding(self):
        p = self.path
        line = '    for pos, item in item { print(pos); print(item); }'
        text = 'func main() {\n    let item = ["x"];\n' + line + '\n}'
        replies, reports = self.exchange(START + opened(p, text) +
            query('hover', 1, p, 2, line.rindex('pos')) + query('hover', 2, p, 2, line.rindex('item')) +
            query('definition', 3, p, 2, line.index('item {')) +
            query('rename', 4, p, 2, line.index('item'), newName='word') + STOP)
        self.assertFalse(any(r['diagnostics'] for r in reports), reports)
        self.assertIn('pos: Int', replies[1]['result']['contents']['value'])
        self.assertIn('item: String', replies[2]['result']['contents']['value'])
        self.assertEqual(replies[3]['result']['range'], region(1, 8, 12))
        edits = replies[4]['result']['changes'][p.as_uri()]
        self.assertEqual([e['range'] for e in edits], [region(2, i, i + 4) for i in (line.index('item'), line.rindex('item'))])

    def test_compound_assignment_records_each_source_reference_once(self):
        p = self.path
        line = '    n += 2; a[n] *= n;'
        text = 'func main() {\n    var n = 0; var a = [1, 2, 3];\n' + line + '\n}'
        replies, reports = self.exchange(START + opened(p, text) +
            query('definition', 1, p, 2, line.index('n')) + query('hover', 2, p, 2, line.index('a')) +
            query('rename', 3, p, 2, line.rindex('n'), newName='pos') +
            query('references', 4, p, 2, line.index('a'), context={'includeDeclaration': False}) + STOP)
        self.assertFalse(any(r['diagnostics'] for r in reports), reports)
        self.assertEqual(replies[1]['result']['range'], region(1, 8, 9))
        self.assertIn('a: Array<Int>', replies[2]['result']['contents']['value'])
        edits = replies[3]['result']['changes'][p.as_uri()]
        self.assertEqual([e['range'] for e in edits], [region(1, 8, 9)] +
                         [region(2, i, i + 1) for i, ch in enumerate(line) if ch == 'n'])
        a = line.index('a')
        self.assertEqual([v['range'] for v in replies[4]['result']], [region(2, a, a + 1)])

    def test_shadowed_names_assignment_for_loop_and_references(self):
        p = self.path
        text = ('func main() {\n    var n = 12;\n    { let n = str(n); print(n); }\n'
                '    for n in 0..2 { print(n); }\n    n = (n) + 1;\n}')
        replies, _ = self.exchange(START + opened(p, text) + query('definition', 1, p, 2, 18) +
            query('hover', 2, p, 2, 28) + query('definition', 3, p, 3, 26) +
            query('references', 4, p, 4, 4, context={'includeDeclaration': False}) + STOP)
        self.assertEqual(replies[1]['result']['range'], region(1, 8, 9))
        self.assertIn('n: String', replies[2]['result']['contents']['value'])
        self.assertEqual(replies[3]['result']['range'], region(3, 8, 9))
        self.assertEqual([v['range'] for v in replies[4]['result']],
                         [region(2, 18, 19), region(4, 4, 5), region(4, 9, 10)])

    def test_generic_calls_fields_and_outline_resolve_to_source_not_generated_copies(self):
        p = self.path
        text = ('struct Box<T> { value: T; }\nfunc same<T>(x: T) -> T { return x; }\n'
                'func main() {\n    let b = Box<Int> { value: same(12) };\n'
                '    print("😀"); print(same(b.value));\n    print(same(true));\n}')
        replies, _ = self.exchange(START + opened(p, text) + query('hover', 1, p, 4, 25) +
            query('definition', 2, p, 4, 31) + query('definition', 3, p, 5, 12) +
            message('textDocument/documentSymbol', 4, textDocument={'uri': p.as_uri()}) +
            query('hover', 5, p, 1, 33) + STOP)
        self.assertIn('-> Int', replies[1]['result']['contents']['value'])
        self.assertEqual(replies[2]['result']['range'], region(0, 16, 21))
        self.assertEqual(replies[3]['result']['range'], region(1, 5, 9))
        outline = replies[4]['result']
        self.assertEqual([s['name'] for s in outline], ['Box', 'same', 'main'])
        self.assertEqual(outline[0]['children'][0]['selectionRange'], region(0, 16, 21))
        self.assertIn('x: T', replies[5]['result']['contents']['value'])

    def test_enum_arms_and_constructors_resolve_to_the_same_variant(self):
        p = self.path
        lines = ['enum Read<T> { Missing; Found(T); }', 'func main() {',
                 '    let r = Read<Int>::Found(7);', '    match r {',
                 '        Found(item) { print(item); }', '        Missing {}', '    }', '}']
        text = '\n'.join(lines)
        replies, reports = self.exchange(START + opened(p, text) +
            query('definition', 1, p, 4, lines[4].index('Found')) +
            query('references', 2, p, 2, lines[2].index('Found'), context={'includeDeclaration': False}) +
            query('hover', 3, p, 4, lines[4].rindex('item')) +
            query('rename', 4, p, 4, lines[4].index('item'), newName='stock') +
            message('textDocument/documentSymbol', 5, textDocument={'uri': p.as_uri()}) +
            query('definition', 6, p, 2, lines[2].index('Read')) +
            query('hover', 7, p, 2, lines[2].index('Found')) + STOP)
        self.assertFalse(any(r['diagnostics'] for r in reports), reports)
        self.assertEqual(replies[1]['result']['range'], region(0, 24, 29))
        self.assertEqual([x['range'] for x in replies[2]['result']], [region(2, 23, 28), region(4, 8, 13)])
        self.assertIn('item: Int', replies[3]['result']['contents']['value'])
        edits = replies[4]['result']['changes'][p.as_uri()]
        self.assertEqual([x['range'] for x in edits], [region(4, 14, 18), region(4, 28, 32)])
        outline = replies[5]['result'][0]
        self.assertEqual((outline['kind'], outline['detail']), (10, 'enum Read<T>'))
        self.assertEqual([(x['name'], x['kind']) for x in outline['children']], [('Missing', 22), ('Found', 22)])
        self.assertEqual(replies[6]['result']['range'], region(0, 5, 9))
        self.assertIn('Found(Int)', replies[7]['result']['contents']['value'])

    def test_enum_completion_after_double_colon_resolves_imported_payload_types(self):
        p = self.path
        (self.root / 'shop.sak').write_text('struct Hidden {} pub enum Order<T> { Ready(T); Wait; Bad(Hidden); }',
                                            encoding='utf-8')
        a = 'import shop; func main() { let r = shop.Order<Array<Int>>::'
        b = 'enum Light { Red; Green; } func main() { let enabled = Light::G'
        c = 'enum Light { Red; Green; } func main() { let r = Light::Red; r.'
        d = 'import shop; func main() { let r = Order<String>::'
        replies, _ = self.exchange(START + opened(p, a) + query('completion', 1, p, 0, len(a)) +
            changed(p, b) + query('completion', 2, p, 0, len(b)) +
            changed(p, c, 3) + query('completion', 3, p, 0, len(c)) +
            changed(p, d, 4) + query('completion', 4, p, 0, len(d)) + STOP)
        items = {c['label']: c for c in replies[1]['result']}
        self.assertEqual(set(items), {'Ready', 'Wait'})
        self.assertEqual(items['Ready']['kind'], 20)
        self.assertIn('Array<Int>', items['Ready']['detail'])
        self.assertIn('Green', [c['label'] for c in replies[2]['result']])
        self.assertEqual(replies[3]['result'], [])
        self.assertIn('String', next(c['detail'] for c in replies[4]['result'] if c['label'] == 'Ready'))

    def test_contextual_variant_completion_and_navigation_use_the_expected_enum(self):
        p = self.path
        prefix = 'enum A<T> { Good(T); Missing; } enum B { Other; } func g<T>(x:T) -> A<T> { return ::'
        source = prefix + 'Good(x); } func main() {}'
        nested = 'import std.option; import std.result; func f() -> Result<Option<Int>, String> { return ::Ok(::'
        unknown = 'enum A { Zero; } func main() { let a = ::'
        replies, reports = self.exchange(START + opened(p, source) +
            query('definition', 1, p, 0, len(prefix)) + query('hover', 2, p, 0, len(prefix)) +
            changed(p, prefix) + query('completion', 3, p, 0, len(prefix)) +
            changed(p, nested, 3) + query('completion', 4, p, 0, len(nested)) +
            changed(p, unknown, 4) + query('completion', 5, p, 0, len(unknown)) + STOP)
        self.assertFalse(reports[0]['diagnostics'], reports)
        self.assertEqual(replies[1]['result']['range'], region(0, 12, 16))
        self.assertIn('A<T>::Good(T)', replies[2]['result']['contents']['value'])
        self.assertEqual({c['label'] for c in replies[3]['result']}, {'Good', 'Missing'})
        self.assertEqual({c['detail'] for c in replies[4]['result']},
                         {'std.option.Option<Int>::Some(Int)', 'std.option.Option<Int>::None'})
        self.assertEqual(replies[5]['result'], [])

    def test_task_worker_and_specialized_join_navigation(self):
        p = self.path
        lines = ['import std.task; import std.result;', 'func twice(n: Int) -> Int { return n+n; }',
                 'func run() -> Result<Int, String> {', '    let t = task_start(3, twice)?;',
                 '    return std.task.join(t);', '}', 'func main() {}']
        replies, reports = self.exchange(START + opened(p, '\n'.join(lines)) +
            query('hover', 1, p, 3, lines[3].index('task_start')) +
            query('definition', 2, p, 3, lines[3].index('twice')) +
            query('definition', 3, p, 4, lines[4].index('join')) +
            query('hover', 4, p, 4, lines[4].index('join')) + STOP)
        self.assertFalse(any(r['diagnostics'] for r in reports), reports)
        self.assertIn('std.task.Task<Int>', replies[1]['result']['contents']['value'])
        self.assertEqual(replies[2]['result']['range'], region(1, 5, 10))
        self.assertTrue(replies[3]['result']['uri'].endswith('/std/task.sak'))
        self.assertIn('std.result.Result<Int, String>', replies[4]['result']['contents']['value'])

    def test_propagation_in_unused_generic_uses_the_actual_error_type(self):
        p = self.path
        lines = ['import std.result; import std.option;',
                 'func wrap<T>(r: Result<T, String>) -> Result<Array<T>, String> {',
                 '    return Result<Array<T>, String>::Ok([r?]);', '}',
                 'func wrap_opt<T>(r: Option<T>) -> Option<Array<T>> {',
                 '    return Option<Array<T>>::Some([r?]);', '}', 'func main() {}']
        replies, reports = self.exchange(START + opened(p, '\n'.join(lines)) +
            query('hover', 1, p, 2, lines[2].index('?')) + query('hover', 2, p, 5, lines[5].index('?')) +
            query('definition', 3, p, 2, lines[2].index('?')) + STOP)
        self.assertFalse(any(r['diagnostics'] for r in reports), reports)
        self.assertIn('::Err(String)', replies[1]['result']['contents']['value'])
        self.assertIn('-> T; return std.option.Option<Array<T>>::None', replies[2]['result']['contents']['value'])
        self.assertTrue(replies[3]['result']['uri'].endswith('/std/result.sak'))

    def test_propagation_hover_members_and_diagnostic_after_emoji(self):
        p = self.path
        lines = ['import std.result;', 'struct Row { amount: Int; }',
                 'func amount(row: Result<Row, String>) -> Result<Int, String> {',
                 '    print("🍵"); return Result<Int, String>::Ok(row?.amount);', '}', 'func main() {}']
        source = '\n'.join(lines)
        col = lines[3].index('?') + 1  # UTF-16
        changed_type = source.replace('-> Result<Int, String>', '-> Result<Int, Bool>')
        replies, reports = self.exchange(START + opened(p, source) + query('hover', 1, p, 3, col) +
            query('completion', 2, p, 3, col + 2) + query('definition', 3, p, 3, col + 2) +
            query('rename', 4, p, 3, col - 2, newName='entry') + changed(p, changed_type) + STOP)
        self.assertFalse(reports[0]['diagnostics'], reports)
        hover = replies[1]['result']
        self.assertEqual(hover['range'], region(3, col, col + 1))
        self.assertIn('Row', hover['contents']['value'])
        self.assertIn('Err(String)', hover['contents']['value'])
        self.assertIn(('amount', 'Int'), [(e['label'], e['detail']) for e in replies[2]['result']])
        self.assertEqual(replies[3]['result']['range'], region(1, 13, 19))
        self.assertEqual(len(replies[4]['result']['changes'][p.as_uri()]), 2)
        error, = reports[-1]['diagnostics']
        self.assertEqual(error['range'], region(3, col, col + 1))
        self.assertIn('expected Bool, found String', error['message'])

    def test_match_completions_omit_handled_cases_and_follow_nested_scope(self):
        p = self.path
        a = ('import std.option; import std.result; func main() { '
             'let v = Option<Result<Int, String>>::Some(std.result.integer("5")); match v { ')
        b = a + 'None {} So'
        c = a + 'Some(n) { match n { Ok(i) { print(i); } '
        d = c + 'Err(e) {} } } N'
        replies, _ = self.exchange(START + opened(p, a) + query('completion', 1, p, 0, len(a)) +
            changed(p, b) + query('completion', 2, p, 0, len(b)) +
            changed(p, c, 3) + query('completion', 3, p, 0, len(c)) +
            changed(p, d, 4) + query('completion', 4, p, 0, len(d)) + STOP)
        self.assertEqual([{item['label'] for item in replies[i]['result']} for i in (1, 2, 3, 4)],
                         [{'None', 'Some'}, {'Some'}, {'Err'}, {'None'}])
        self.assertIn('Err(String)', replies[3]['result'][0]['detail'])

    def test_completion_after_dot_handles_incomplete_text_and_filters_private_functions(self):
        p = self.path
        source = 'import std.sort; func main() { std.sort.'
        replies, _ = self.exchange(START + opened(p, source) +
                                   query('completion', 1, p, 0, len(source)) + STOP)
        labels = {item['label'] for item in replies[1]['result']}
        self.assertIn('indices', labels)
        self.assertNotIn('before', labels)

    def test_lambda_field_completion_respects_shadowed_imports_and_qualified_calls(self):
        p = self.path
        (self.root / 'ops.sak').write_text('pub func twice(n: Int) -> Int { return n*2; }', 'utf-8')
        prefix = ('import ops; struct Row { id: Int; } func main() { '
                  'let ids = array_map([Row { id: 2 }], ops => ops.')
        text = prefix + 'id + ops.twice(1)); }'
        scalar = 'import ops; func main() { let ids = array_map([1], ops => ops.'
        module = 'import ops; func main() { let ids = array_map([1], ops.'
        replies, reports = self.exchange(START + opened(p, text) + query('completion', 1, p, 0, len(prefix)) +
            query('completion', 2, p, 0, text.index('twice')) +
            changed(p, prefix) + query('completion', 3, p, 0, len(prefix)) +
            changed(p, scalar, 3) + query('completion', 4, p, 0, len(scalar)) +
            changed(p, module, 4) + query('completion', 5, p, 0, len(module)) + STOP)
        self.assertFalse(reports[0]['diagnostics'], reports)
        self.assertEqual([[c['label'] for c in replies[i]['result']] for i in range(1, 6)],
                         [['id'], ['twice'], ['id'], [], ['twice']])

    def test_named_callbacks_complete_in_incomplete_calls_without_capturing_locals(self):
        p = self.path
        declarations = ('func twice<T: Number>(n:T)->T {return n+n;} func positive(n:Int)->Bool {return n>0;} '
                        'func add<T: Number>(a:T,b:T)->T {return a+b;} func wrong(n:String)->Int {return 1;} '
                        'func sink(n:Int) {} func no_seed(a:Int,b:Int)->Bool {return true;} ')
        prefix = ('import std.task; import std.result; ' + declarations +
                  'func main() {let data = [1,2]; let twice = 9; ')
        rows = [('array_map(data, tw', {'twice', 'positive'}), ('array_filter(data, ', {'positive'}),
                ('array_any(data, po', {'positive'}), ('array_all(data, (po', {'positive'}),
                ('array_fold(data, 0, ad', {'add'}), ('parallel_map(data, 2, tw', {'twice', 'positive'}),
                ('task_start(1, tw', {'twice', 'positive'}), ('array_map(["x"], w', {'wrong'}),
                ('let r: Array<Int> = array_map(data, tw', {'twice'}),
                ('array_fold(data, 0, (s,n) => array_map([n], tw', {'twice', 'positive'})]
        packet = START
        for i, (fragment, _) in enumerate(rows, 1):
            text = prefix + fragment
            packet += (opened(p, text) if i == 1 else changed(p, text, i)) + query('completion', i, p, 0, len(text))
        later = 'func main(){array_map([1], twice);}' + declarations
        replies, _ = self.exchange(packet + changed(p, later, len(rows) + 1) +
                                   query('completion', 'later', p, 0, later.index('twice') + 2) + STOP)
        for i, (fragment, expected) in enumerate(rows, 1):
            with self.subTest(text=fragment):
                functions = [v for v in replies[i]['result'] if v['kind'] == 3]
                self.assertEqual({v['label'] for v in functions}, expected)
                self.assertFalse(any(v['kind'] == 6 for v in replies[i]['result']))
        self.assertIn('func twice<T: Number>(n: T) -> T', [c.get('detail') for c in replies['later']['result']])

    def test_parallel_completion_handles_worker_inputs_server_context_and_both_handler_forms(self):
        p = self.path
        prefix = ('import std.server; import std.result; import std.task; struct Config { size: Int; } '
                  'func handle(r:Request)->Reply {return std.server.reply_text(200, "ok");} '
                  'func with_size(r:Request, n:Int)->Reply {return std.server.reply_text(200, str(n));} '
                  'func serve(l:Listener) {let cfg=Config {size:2}; let data=[1]; ')
        server = 'parallel_serve(l, 2, 1024, 1000, 3, '
        rows = [('parallel_map(da', 'data'), ('parallel_map(data, cfg.', 'size'),
                ('task_start(cf', 'cfg'), ('parallel_serve(l', 'l'),
                ('parallel_map(array_map(data, x => x', 'x'), (server + 'ha', 'handle'),
                (server + 'cf', 'cfg'), (server + 'cfg.', 'size'), (server + 'cfg.size, wi', 'with_size'),
                (server + 'array_fold(data, 0, (state, x) => st', 'state'), (server + '[cfg][0].', 'size')]
        packet = START
        for i, (fragment, _) in enumerate(rows, 1):
            text = prefix + fragment
            packet += (opened(p, text) if i == 1 else changed(p, text, i)) + query('completion', i, p, 0, len(text))
        replies, _ = self.exchange(packet + STOP)
        for i, (fragment, label) in enumerate(rows, 1):
            with self.subTest(text=fragment):
                self.assertIn(label, [v['label'] for v in replies[i]['result']])
        self.assertEqual([v['label'] for v in replies[9]['result']], ['with_size'])

    def test_parallel_accept_suggests_connection_callbacks_and_optional_context(self):
        p = self.path
        prefix = ('import std.tcp; struct Config { size:Int; } '
                  'func handle(c:Connection)->Int{return 1;} '
                  'func with_size(c:Connection, n:Int)->Int{return n;} '
                  'func wrong(c:Connection, n:Int)->String{return "no";} '
                  'func start(l:Listener){let cfg=Config {size:4};parallel_accept(l, 2, 5000, 4, ')
        packet = START
        for i, suffix in enumerate(['ha', 'cfg.', 'cfg.size, wi', 'cfg.size, '], 1):
            source = prefix + suffix
            method = 'signatureHelp' if i == 4 else 'completion'
            packet += (opened(p, source) if i == 1 else changed(p, source, i)) + query(method, i, p, 0, len(source))
        replies, _ = self.exchange(packet + STOP)
        for i, label in enumerate(['handle', 'size', 'with_size'], 1):
            items = [item['label'] for item in replies[i]['result']]
            self.assertIn(label, items)
        # The fifth argument can still be any context expression. Only the
        # sixth argument unambiguously requires a callback returning Int.
        self.assertEqual([item['label'] for item in replies[3]['result']], ['with_size'])
        result = replies[4]['result']
        self.assertEqual((result['activeSignature'], result['activeParameter']), (1, 5))
        self.assertIn('std.tcp.Connection, T', result['signatures'][1]['label'])

    def test_qualified_builtin_export_is_visible_only_through_its_module(self):
        module = self.root / 'stats.sak'
        lib = ('pub func len(n: Int) -> Int { return n + len("abc"); }\n'
               'func example() { let xs = array_map([1], x => x); }')
        source = 'import stats; func main() { print(f"{stats.len(4)} {len("a")}"); array_map([1], stats.len); }'
        prefix = 'import stats; func main() { array_map([1], stats.'
        local = lib.split('x =>')[0]
        replies, reports = self.exchange(START + opened(module, lib) + opened(self.path, source) +
            query('definition', 1, self.path, 0, source.index('len')) +
            query('definition', 2, self.path, 0, source.index('len("a")')) +
            query('definition', 3, self.path, 0, source.rindex('len')) +
            query('completion', 4, module, 0, lib.index('len("abc")')) +
            query('references', 5, module, 0, lib.index('len'), context={'includeDeclaration': False}) +
            changed(self.path, prefix) + query('completion', 6, self.path, 0, len(prefix)) +
            changed(module, local) + query('completion', 7, module, 1, len(local.splitlines()[1])) + STOP)
        self.assertFalse([r for r in reports if r.get('version') == 1 and r['diagnostics']])
        location = {'uri': module.as_uri(), 'range': region(0, 9, 12)}
        self.assertEqual(replies[1]['result'], location)
        self.assertIsNone(replies[2]['result'])
        self.assertEqual(replies[3]['result'], location)
        self.assertEqual([i for i in replies[4]['result'] if i['label'] == 'len'], [{'label': 'len', 'kind': 3}])
        self.assertEqual([r['range']['start']['character'] for r in replies[5]['result']],
                         [source.index('len'), source.rindex('len')])
        self.assertEqual([i['label'] for i in replies[6]['result']], ['len'])
        self.assertEqual(replies[7]['result'], [])

    def test_qualified_callback_filters_signatures_with_and_without_a_complete_index(self):
        p = self.path
        (self.root / 'ops.sak').write_text(
            'pub func twice<T:Number>(x:T)->T {return x+x;} pub func add(a:Int,b:Int)->Int {return a+b;} '
            'pub func predicate(n:Int)->Bool {return true;} func hidden(n:Int)->Int {return n;} '
            'pub func other(x:String)->Int {return 2;} pub func sink(n:Int) {} pub struct Item {id:Int;}', 'utf-8')
        prefix = 'import ops; func main() {ops.twice(1); ops.twice(2.0); let out:Array<Int> = array_map([1], ops.tw'
        source = prefix + 'ice);}'
        replies, reports = self.exchange(START + opened(p, source) + query('completion', 1, p, 0, len(prefix)) +
            changed(p, prefix) + query('completion', 2, p, 0, len(prefix)) + STOP)
        self.assertFalse(reports[0]['diagnostics'], reports)
        self.assertEqual(replies[1]['result'], replies[2]['result'])
        self.assertEqual([item['label'] for item in replies[1]['result']], ['twice'])

    def test_callback_completion_checks_concrete_generic_results_before_offering_them(self):
        p = self.path
        prefix = ('import std.task; import std.result; import std.fs; '
                  'struct Container<T>{value:T;reader:Reader;} '
                  'func wrap<T>(x:T)->Container<T>{return Container<T>{value:x,reader:std.fs.open("x").value};} '
                  'func keymap<K>(key:K)->Map<K,Int>{return {key:1};} func main(){')
        a, b = prefix + 'array_map([1.0], ', prefix + 'task_start(1, '
        replies, _ = self.exchange(START + opened(p, a) + query('completion', 1, p, 0, len(a)) +
                                   changed(p, b) + query('completion', 2, p, 0, len(b)) + STOP)
        self.assertEqual([v['label'] for v in replies[1]['result']], ['wrap'])
        self.assertEqual([v['label'] for v in replies[2]['result']], ['keymap'])

    def test_callback_candidates_do_not_share_invalid_nested_generic_layouts(self):
        src = ('struct Bag<K>{values:Map<K,Int>;} '
               'func first<K>(k:K)->Bag<K>{return Bag<K>{values:{k:1}};} '
               'func second<K>(k:K)->Bag<K>{return Bag<K>{values:{k:1}};} '
               'func main(){array_map([1.0], ')
        valid = src.replace('1.0', '1')
        p = self.path
        replies, _ = self.exchange(START + opened(p, src) + query('completion', 1, p, 0, len(src)) +
                                   changed(p, valid) + query('completion', 2, p, 0, len(valid)) + STOP)
        self.assertEqual(replies[1]['result'], [])
        self.assertEqual([item['label'] for item in replies[2]['result']], ['first', 'second'])

    def test_server_context_can_share_a_name_with_the_handler_module(self):
        (self.root / 'cfg.sak').write_text('import std.server; '
            'pub func route(r:Request)->Reply{return std.server.reply_text(200,"ok");} '
            'pub func byport(r:Request,p:Int)->Reply{return std.server.reply_text(200,str(p));}', 'utf-8')
        prefix = ('import cfg; import std.server; struct Config {port:Int;} '
                  'func run(l:Listener){let cfg=Config {port:5};parallel_serve(l,1,5,300,1,cfg.')
        last = prefix + 'port,cfg.'
        p = self.path
        replies, _ = self.exchange(START + opened(p, prefix) + query('completion', 1, p, 0, len(prefix)) +
                                   changed(p, last) + query('completion', 2, p, 0, len(last)) + STOP)
        self.assertEqual({v['label'] for v in replies[1]['result']}, {'port', 'route'})
        self.assertEqual([v['label'] for v in replies[2]['result']], ['byport'])

    def test_contextual_completion_closes_unfinished_map_and_struct_literals_before_statement(self):
        p = self.path
        a = 'import std.result; func main() { let xs: Map<String, Result<Int, String>> = {"a": ::'
        b = ('import std.result; struct Box { data: Map<String, Array<Result<Int, String>>>; } '
             'func main() { let xs = array_map([1], n => Box { data: {"a": array_map([n], x => ::')
        replies, _ = self.exchange(START + opened(p, a) + query('completion', 1, p, 0, len(a)) +
            changed(p, b) + query('completion', 2, p, 0, len(b)) + STOP)
        for i in (1, 2):
            self.assertEqual({c['detail'] for c in replies[i]['result']},
                             {'std.result.Result<Int, String>::Ok(Int)', 'std.result.Result<Int, String>::Err(String)'})

    def test_fold_and_filter_completion_keep_generic_context_before_the_callback_is_typed(self):
        p = self.path
        prefix = 'import std.result; func wrap<T>(x: T) -> '
        seed = prefix + 'Result<T, String> { return array_fold([x], ::'
        fold = seed + 'Ok(x), (acc, n) => ::'
        item = prefix + 'Array<Result<T, String>> { return array_filter(array_map([x], n => ::'
        text = item + 'Ok(n)), r => true); } func main() { wrap(1); wrap("s"); }'
        replies, reports = self.exchange(START + opened(p, text) + query('completion', 1, p, 0, len(item)) +
            query('hover', 2, p, 0, len(item)) +
            changed(p, seed) + query('completion', 3, p, 0, len(seed)) +
            changed(p, fold, 3) + query('completion', 4, p, 0, len(fold)) +
            changed(p, item, 4) + query('completion', 5, p, 0, len(item)) + STOP)
        self.assertFalse(reports[0]['diagnostics'], reports)
        self.assertIn('Result<T, String>::Ok(T)', replies[2]['result']['contents']['value'])
        for i in (1, 3, 4, 5):
            with self.subTest(request=i):
                self.assertEqual({c['detail'] for c in replies[i]['result']},
                                 {'std.result.Result<T, String>::Ok(T)', 'std.result.Result<T, String>::Err(String)'})

    def test_field_completion_uses_concrete_type_inside_unfinished_expression(self):
        p = self.path
        prefix = ('struct Pair<T> { first: T; rest: Array<T>; }\n'
                  'func main() { let pairs = [Pair<Int> { first: 7, rest: [] }]; print(pairs[0].')
        fs = 'import std.fs; func main() { let input = std.fs.open("x"); input.value.'
        builtin = 'func main() { let r = try_parse_int("5"); print(r.v'
        replies, _ = self.exchange(START + opened(p, prefix) +
            query('completion', 1, p, 1, len(prefix.splitlines()[1])) + changed(p, fs) +
            query('completion', 2, p, 0, len(fs)) + changed(p, builtin, 3) +
            query('completion', 3, p, 0, len(builtin)) + STOP)
        items = {c['label']: c['detail'] for c in replies[1]['result']}
        self.assertEqual(set(items), {'first', 'rest'})
        self.assertIn('Array<Int>', items['rest'])
        self.assertEqual(replies[2]['result'], [])  # Reader.token is a private type.
        self.assertIn('value', [c['label'] for c in replies[3]['result']])

    def test_completion_respects_scope_forward_declarations_and_comments(self):
        p = self.path
        prefix = 'func f(x: Int) { { let gone = 1; } let s = str(x); { let x = true; print('
        text = prefix + 's); } } func later() {}'
        comment = 'func main() { // no suggestions here'
        replies, _ = self.exchange(START + opened(p, text) + query('completion', 1, p, 0, len(prefix)) +
            changed(p, comment) + query('completion', 2, p, 0, len(comment)) + STOP)
        items = {c['label']: c.get('detail', '') for c in replies[1]['result']}
        self.assertTrue({'x', 's'} <= items.keys())
        self.assertIn('Bool', items['x'])
        self.assertIn('String', items['s'])
        self.assertIn('later', items)
        self.assertNotIn('gone', items)
        self.assertEqual(replies[2]['result'], [])

    def test_rename_edits_only_the_selected_binding_and_preserves_original_text(self):
        p = self.path
        text = ('func main() {\n    var n = 1; // n\n    { let n = str(n); print(n); }\n'
                '    print("😀n"); n = n + 1;\n}')
        replies, _ = self.exchange(START + opened(p, text) + query('prepareRename', 1, p, 2, 18) +
            query('rename', 2, p, 1, 8, newName='count') + query('hover', 3, p, 1, 8) +
            query('prepareRename', 4, p, 0, 5) + STOP)
        self.assertEqual(replies[1].get('result'), region(2, 18, 19))
        edits = replies[2]['result']['changes'][p.as_uri()]
        self.assertEqual([e['range'] for e in edits], [region(1, 8, 9), region(2, 18, 19),
                                                      region(3, 18, 19), region(3, 22, 23)])
        self.assertTrue(all(e['newText'] == 'count' for e in edits))
        self.assertIn('n: Int', replies[3]['result']['contents']['value'])
        self.assertIsNone(replies[4]['result'])
        self.assertFalse(p.exists())

    def test_rename_refuses_both_directions_of_silent_capture_and_invalid_names(self):
        p = self.path
        text = 'func f(outer: Int) { let y = 2; { let inner = 3; print(outer + inner); } }'
        requests = [('outer', 'inner'), ('inner', 'outer'), ('outer', 'y'), ('outer', 'if'),
                    ('outer', '3bad'), ('outer', 'кот'), ('outer', 'x.y'), ('f(', 'newName')]
        replies, _ = self.exchange(START + opened(p, text) + b''.join(
            query('rename', i, p, 0, text.index(old), newName=new)
            for i, (old, new) in enumerate(requests, 1)) + STOP)
        for i in range(1, len(requests) + 1):
            self.assertEqual(replies[i]['error']['code'], -32803, (i, replies[i]))

    def test_rename_versioned_edits_for_loop_and_parameter(self):
        p = self.path
        start = message('initialize', 0, capabilities={'workspace': {'workspaceEdit': {'documentChanges': True}}})
        text = 'func use(xs: Array<Int>) { for v in xs { print(v); } }'
        replies, _ = self.exchange(start + message('initialized') + opened(p, '') + changed(p, text, 9) +
            query('rename', 1, p, 0, text.index('xs'), newName='values') +
            query('rename', 2, p, 0, text.rindex('v'), newName='element') + STOP)
        for i in (1, 2):
            self.assertIn('result', replies[i])
            doc, = replies[i]['result']['documentChanges']
            self.assertEqual(doc['textDocument'], {'uri': p.as_uri(), 'version': 9})
            self.assertEqual(len(doc['edits']), 2)
