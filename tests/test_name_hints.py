"""Spelling hints only use names visible at the exact error site."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from sakust.compiler import compile_source_file
from sakust.lsp import Workspace
from sakust.source import CompileError


ROOT = Path(__file__).resolve().parents[1]


class NameHintTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory(prefix='sakust hints ')
        self.addCleanup(work.cleanup)
        self.root = Path(work.name).resolve()
        self.path = self.root / 'main.sak'

    def check(self, source, typo, message, candidate=None):
        self.path.write_bytes(source.encode())
        with self.assertRaises(CompileError) as raised:
            compile_source_file(self.path)
        error = raised.exception
        self.assertEqual(Path(error.source.path), self.path)
        self.assertEqual(source[error.span.start:error.span.end], typo)
        expected = message + (f" (did you mean '{candidate}'?)" if candidate else '')
        self.assertEqual(error.message, expected)
        self.assertEqual(error.replacement, candidate)

    def test_local_scopes_and_four_single_edits(self):
        for typo in ['amunt', 'ammount', 'amoumt', 'amoutn']:
            with self.subTest(typo=typo):
                self.check('func main() { let amount = 1; if true { print((' + typo + ')); } }',
                           typo, f"unknown variable '{typo}'", 'amount')
        self.check('func f(total: Int) { if true { let total = 1; print(totla); } } func main() {}',
                   'totla', "unknown variable 'totla'", 'total')
        self.check('func main() { var amount = 1; amoutn = 0; }', 'amoutn', "unknown variable 'amoutn'", 'amount')
        self.check('func main() { let amount = 5; array_map([1], x => amuont + x); }',
                   'amuont', "unknown variable 'amuont'", 'amount')
        self.check('func main() { for index in 0..2 { print(indxe); } }',
                   'indxe', "unknown variable 'indxe'", 'index')

    def test_ambiguous_short_distant_and_out_of_scope_remain_unchanged(self):
        for before, after, typo in [
                ('let amounts = 2; let mount = 1;', '', 'amount'),
                ('let bound = 1; let count = 2;', '', 'cound'),
                ('let count = 2; let bound = 1;', '', 'cound'),
                ('let id = 0;', '', 'idx'), ('let idx = 0;', '', 'id'), ('let count = 0;', '', 'total'),
                ('if true { let amount = 1; }', '', 'amunt'), ('', 'let amount = 1;', 'amunt'),
                ('for amount in 0..1 {}', '', 'amunt'), ('array_map([1], amount => amount);', '', 'amunt')]:
            with self.subTest(before=before, after=after, typo=typo):
                self.check('func main() { ' + before + ' print(' + typo + '); ' + after + ' }',
                           typo, f"unknown variable '{typo}'")

    def test_functions_builtins_and_callback_context(self):
        self.check('func main() { prnit(1); }', 'prnit', "unknown function 'prnit'", 'print')
        self.check('func main() { prnit(); }', 'prnit', "unknown function 'prnit'")
        self.check('func main() { read_stidn(1); }', 'read_stidn', "unknown function 'read_stidn'")
        self.check('func main() { reportt(); } func report() {}',
                   'reportt', "unknown function 'reportt'", 'report')
        self.check('func main() { reportt(); } func report(n: Int) {}', 'reportt', "unknown function 'reportt'")
        self.check('func main() { let report = 0; reportt(); }', 'reportt', "unknown function 'reportt'")
        self.check('func main() { array_map([1], prnit); }', 'prnit', "unknown function 'prnit'")
        self.check('func double(n: Int) -> Int { return n+n; } func main() { array_map([1], dobule); }',
                   'dobule', "unknown function 'dobule'", 'double')
        self.check('func double(n: Int) {} func main() { array_map([1], dobule); }',
                   'dobule', "unknown function 'dobule'")
        self.check('func main() { task_strat(1, 2); }', 'task_strat', "unknown function 'task_strat'")
        self.check('func pick<T>(n: T) -> T { return n; } func main() { pikc<Int>(1); }',
                   'pikc', "'pikc' is not generic", 'pick')
        self.check('func calc() {} func call() {} func main() { calk(); }', 'calk', "unknown function 'calk'")

    def test_imports_only_expose_public_names_from_the_requested_module(self):
        (self.root / 'stats.sak').write_text('''
            import other;
            struct Hidden { number: Int; }
            pub struct Report { count: Int; token: Hidden; }
            pub enum State { Ready; Detail(Hidden); }
            pub func report() -> Int { return 1; }
            pub func double(n: Int) -> Int { return n + n; }
            pub func expose(h: Hidden) {}
            pub func transit(h: other.Item) {}
            func secret() {}
        ''', encoding='utf-8')
        (self.root / 'other.sak').write_text('pub struct Item { id: Int; } pub func hidden() {}', encoding='utf-8')
        for body, typo, candidate in [
                ('stats.reprot();', 'reprot', 'report'), ('stats.secert();', 'secert', None),
                ('stats.exopse(1);', 'exopse', None), ('stats.trnasit(1);', 'trnasit', None),
                ('stats.prnit(1);', 'prnit', None), ('stats.hiddden();', 'hiddden', None),
                ('array_map([1], stats.dobule);', 'dobule', 'double')]:
            with self.subTest(body=body):
                self.check('import stats; func main() { ' + body + ' }', typo,
                           f"unknown function 'stats.{typo}'", candidate)
        self.check('import stats; func main() { reprot(); }', 'reprot', "unknown function 'reprot'")
        self.check('import stats; func main() { other.hiddden(); }', 'hiddden', "module 'other' is not imported")
        self.check('import stats; func f(r: stats.Report) { print(r.tokne); } func main() {}',
                   'tokne', "unknown field 'tokne' on struct 'Report'")
        self.check('import stats; func main() { let s = stats.State::Detali(1); }',
                   'Detali', "unknown variant 'Detali' on enum 'stats.State'")
        self.check('import stats; func main() { let h = stats.Hiddden { number: 1 }; }',
                   'Hiddden', "unknown type 'stats.Hiddden'")
        for source in ['func f(r: stats.Reprot) {} func main() {}',
                       'func f() -> Array<stats.Reprot> { return []; } func main() {}',
                       'struct Box { item: stats.Reprot; } func main() {}',
                       'func main() { let r: stats.Reprot = 1; }',
                       'func main() { let r = stats.Reprot { count: 1 }; }']:
            with self.subTest(source=source):
                self.check('import stats; ' + source, 'Reprot', "unknown type 'stats.Reprot'", 'Report')

    def test_qualified_type_range_uses_the_right_occurrence(self):
        (self.root / 'm.sak').write_text('pub struct Counter { value: Int; }', encoding='utf-8')
        for snippet, occurrence in [
                ('func f(Coutner: m.Coutner) {} func main() {}', 1),
                ('func main() { let q = m. /*c*/ Coutner { value: 1 }; let p: m.Coutner = q; }', 0),
                ('func Coutner<T>(v: T) {} func main() { Coutner<m.Coutner>(1); }', 2),
                ('struct Coutner<T> { item: T; } func main() { '
                 'let p = Coutner<m.Coutner> { item: m.Counter { value: 1 } }; }', 2),
                ('enum Coutner<T> { Item(T); } func main() { '
                 'let p = Coutner<m.Coutner>::Item(m.Counter { value: 1 }); }', 2),
                ('func main() { let p = m.Coutner { value: 1 }; }', 0)]:
            with self.subTest(snippet=snippet):
                text = 'import m; ' + snippet
                self.path.write_bytes(text.encode())
                with self.assertRaises(CompileError) as raised:
                    compile_source_file(self.path)
                error = raised.exception
                self.assertEqual(error.message, "unknown type 'm.Coutner' (did you mean 'Counter'?)")
                offset = -1
                for _ in range(occurrence + 1):
                    offset = text.index('Coutner', offset + 1)
                self.assertEqual((error.span.start, error.span.end), (offset, offset + 7))

    def test_fields_and_variants_use_the_owner_and_skip_existing_names(self):
        head = 'struct Box<T> { amount: T; } func main() { '
        for body in ['let b = Box<Int> { amuont: 1234 };',
                     'let b = Box<Int> { amount: 1 }; print(b.amuont);',
                     'var b = Box<Int> { amount: 1 }; b.amuont = 2;']:
            with self.subTest(body=body):
                self.check(head + body + ' }', 'amuont', "unknown field 'amuont' on struct 'Box'", 'amount')
        self.check(head + 'let b = Box<Int> { amuont: 4, amount: 1 }; }',
                   'amuont', "unknown field 'amuont' on struct 'Box'")
        head = 'enum State { Pending; Active; } func main() { '
        for body in ['let s = State::Pendign;', 'let s: State = ::Pendign;',
                     'match State::Active { Pendign {} Active {} }']:
            with self.subTest(body=body):
                self.check(head + body + ' }', 'Pendign', "unknown variant 'Pendign' on enum 'State'", 'Pending')
        self.check(head + 'match State::Active { Pendign {} Pending {} Active {} } }',
                   'Pendign', "unknown variant 'Pendign' on enum 'State'")

    def test_cli_json_and_lsp_agree_on_the_identifier_after_an_emoji(self):
        line = '    print("🐘"); let b = Box { amuont: 12345 };'
        source = 'struct Box { amount: Int; }\r\nfunc main() {\r\n' + line + '\r\n}'
        self.path.write_bytes(source.encode())
        start = line.index('amuont')
        expected = "unknown field 'amuont' on struct 'Box' (did you mean 'amount'?)"
        command = [sys.executable, '-X', 'utf8', '-m', 'sakust', 'check', self.path]
        plain = subprocess.run(command, capture_output=True, cwd=ROOT, timeout=10)
        self.assertEqual((plain.returncode, plain.stdout), (1, b''))
        header, excerpt, carets = plain.stderr.decode().splitlines()
        self.assertTrue(header.endswith(f':3:{start + 1}: error: ' + expected), header)
        self.assertEqual((excerpt, carets), (line, ' ' * (start + 1) + '^' * 6))
        machine = subprocess.run([*command, '--json'], capture_output=True, cwd=ROOT, timeout=10)
        self.assertEqual((machine.returncode, machine.stderr), (1, b''))
        item, = json.loads(machine.stdout)['diagnostics']
        self.assertEqual(item['replacement'], 'amount')
        self.assertEqual((item['message'], item['start'], item['end']), (expected, [3, start + 1], [3, start + 7]))
        sent = []
        workspace = Workspace(sent.append, False, False)
        workspace.update('textDocument/didOpen', {'textDocument': {
            'uri': self.path.as_uri(), 'version': 1, 'text': source}})
        diagnostic, = sent[-1]['params']['diagnostics']
        self.assertEqual(diagnostic['message'], expected)
        self.assertEqual(diagnostic['range'], {'start': {'line': 2, 'character': start + 1},
                                               'end': {'line': 2, 'character': start + 7}})
        workspace.update('textDocument/didChange', {'textDocument': {'uri': self.path.as_uri(), 'version': 2},
                         'contentChanges': [{'text': source.replace('amuont', 'amount')}]})
        self.assertEqual(sent[-1]['params']['diagnostics'], [])

    def test_quick_fix_is_versioned_and_confined_to_the_current_document_and_range(self):
        source = '\ufefffunc main() { print("🐘"); prnit(42); }'
        uri = self.path.as_uri()
        sent = []
        workspace = Workspace(sent.append, False, True)
        workspace.update('textDocument/didOpen', {'textDocument': {'uri': uri, 'version': 4, 'text': source}})
        diagnostic, = sent[-1]['params']['diagnostics']
        start = source.index('prnit') + 1  # count the emoji as two UTF-16 units, keep the BOM

        def region(left, right):
            return {'start': {'line': 0, 'character': left}, 'end': {'line': 0, 'character': right}}

        def fixes(left, right, **context):
            return workspace.query('textDocument/codeAction', {'textDocument': {'uri': uri},
                                   'range': region(left, right), 'context': {'diagnostics': [], **context}})

        self.assertEqual(diagnostic['range'], region(start, start + 5))
        fix, = fixes(start, start, only=['quickfix'])
        self.assertEqual(fix['kind'], 'quickfix')
        self.assertTrue(fix['isPreferred'])
        self.assertEqual(fix['diagnostics'], [diagnostic])
        self.assertEqual(fix['edit'], {'documentChanges': [{'textDocument': {'uri': uri, 'version': 4},
                         'edits': [{'range': diagnostic['range'], 'newText': 'print'}]}]})
        self.assertEqual(fixes(start - 1, start), [])
        self.assertEqual(fixes(start + 5, start + 7), [])
        self.assertEqual(fixes(0, start + 2, only=['refactor']), [])
        self.assertEqual(fixes(0, start + 2), [fix])
        workspace.update('textDocument/didChange', {'textDocument': {'uri': uri, 'version': 5},
                         'contentChanges': [{'text': source.replace('prnit', 'print')}]})
        self.assertEqual(fixes(start, start, diagnostics=[diagnostic]), [])
        self.assertFalse(self.path.exists())

    def test_workspace_edits_in_an_import_are_derived_only_from_active_diagnostics(self):
        module = self.root / 'lib.sak'
        text = 'pub func example() { prnit(1); }'
        module.write_bytes(text.encode())
        workspace = Workspace(lambda packet: None, False, False)
        for path, code in [(self.path, 'import lib; func main() { lib.example(); }'), (module, text)]:
            workspace.update('textDocument/didOpen', {'textDocument': {'uri': path.as_uri(), 'version': 1, 'text': code}})

        def actions(path):
            return workspace.query('textDocument/codeAction', {'textDocument': {'uri': path.as_uri()},
                'range': {'start': {'line': 0, 'character': 0}, 'end': {'line': 1, 'character': 0}},
                'context': {'diagnostics': [{'data': {'replacement': 'fabricated'}}]}})

        self.assertEqual(actions(self.path), [])
        action, = actions(module)
        edit, = action['edit']['changes'][module.as_uri()]
        self.assertEqual(edit['newText'], 'print')
        self.assertEqual(edit['range']['start']['character'], text.index('prnit'))
        workspace.update('textDocument/didChange', {'textDocument': {'uri': module.as_uri(), 'version': 2},
            'contentChanges': [{'text': 'pub func example() { let bound = 1; let count = 2; print(cound); }'}]})
        self.assertEqual(actions(module), [])
        self.assertEqual(module.read_bytes(), text.encode())
