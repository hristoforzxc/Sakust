"""Snapshot-scoped paths and UTF-16 positions in the language server."""

from collections import Counter
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from sakust.lsp import Text, Workspace
from sakust.project import init_package
from sakust.source import SourceFile


class TextPositionTests(unittest.TestCase):
    def test_utf16_positions_round_trip_and_split_surrogates_round_down(self):
        for text in ('', 'abc\ndef\n', '🐘\n\nA😀😀ё\u0301z\n𐀀\U0010ffff'):
            view = Text(SourceFile('main.sak', text))
            start = 0
            for line, body in enumerate(text.split('\n')):
                for i in range(len(body) + 1):
                    column = len(body[:i].encode('utf-16-le')) // 2
                    pos = {'line': line, 'character': column}
                    self.assertEqual(view.position(start + i), pos)
                    self.assertEqual(view.offset(pos), start + i)
                    if i < len(body) and ord(body[i]) > 0xffff:
                        self.assertEqual(view.offset({'line': line, 'character': column + 1}), start + i)
                self.assertEqual(view.offset({'line': line, 'character': 10**9}), start + len(body))
                start += len(body) + 1
            self.assertEqual(view.offset({'line': 100, 'character': 1}), len(text))

    def test_long_line_after_supplementary_characters_on_previous_lines(self):
        text = '🙂\n' + '😀' * 65536 + 'x\n😀'
        view = Text(SourceFile('main.sak', text))
        self.assertEqual(view.offset({'line': 1, 'character': 131071}), 65537)
        self.assertEqual(view.offset({'line': 1, 'character': 131072}), 65538)
        self.assertEqual(view.position(len(text)), {'line': 2, 'character': 2})


class EditorPathTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix='sakust paths ')
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.workspace = Workspace(lambda packet: None, False, False)

    def open(self, path, source):
        self.workspace.update('textDocument/didOpen', {'textDocument': {
            'uri': path.as_uri(), 'version': 1, 'text': source}})

    def watch(self, path):
        self.workspace.update('workspace/didChangeWatchedFiles', {'changes': [{'uri': path.as_uri(), 'type': 2}]})

    def query(self, path, method, column):
        return self.workspace.query('textDocument/' + method, {'textDocument': {'uri': path.as_uri()},
            'position': {'line': 0, 'character': column}, 'context': {'includeDeclaration': True}})

    def test_each_check_resolves_shared_import_once_and_rechecks_cycles(self):
        app = self.root / 'demo'
        init_package(app, False)
        src = app / 'src'
        main, shared = src / 'main.sak', src / 'shared.sak'
        shared.write_bytes(b'pub func get() -> Int { return 7; }')
        for branch in ('a', 'b'):
            (src / (branch + '.sak')).write_bytes(b'import demo.shared;')
        counts = Counter()
        original = Path.resolve

        def resolve(path, *args, **kwargs):
            counts[path] += 1
            return original(path, *args, **kwargs)

        with patch.object(Path, 'resolve', resolve):
            self.open(main, 'import demo.a; import demo.b; func main() {}')
            self.assertIn(main, self.workspace.indexes)
            self.assertEqual(counts[shared], 1)
            self.watch(shared)
            self.assertEqual(counts[shared], 2)
            shared.write_bytes(b'import demo.a;')
            self.watch(shared)
            self.assertIn('cyclic module import', self.workspace.published[shared.as_uri()]['diagnostics'][0]['message'])

    def test_definition_and_references_reuse_positions_until_disk_changes(self):
        main, lib = self.root / 'main.sak', self.root / 'lib.sak'
        source = 'import lib; func main() { print(lib.get()); }'
        module = '/*🐘*/ pub func get() -> Int { return 1; }'
        lib.write_bytes(module.encode())
        self.open(main, source)
        built = []
        original = Text.__init__

        def init(view, src):
            built.append(src.path)
            original(view, src)

        with patch.object(Text, '__init__', init):
            for line in (0, 1):
                if line:
                    lib.write_bytes(('// new\r\n' + module).encode())
                    self.watch(lib)
                definition = self.query(main, 'definition', source.index('get'))
                self.assertEqual(definition['range']['start'], {'line': line, 'character': 16})
                refs = self.query(main, 'references', source.index('get'))
                self.assertIn(definition, refs)
                self.assertEqual(len(refs), 2)
                self.assertEqual(built, [str(lib)] * (line + 1))

    def test_watched_symlink_retargets_then_cannot_escape_package(self):
        app = self.root / 'demo'
        init_package(app, False)
        src = app / 'src'
        main, link = src / 'main.sak', src / 'alias.sak'
        source = 'import demo.alias; func main() { print(demo.alias.get()); }'
        for i, target in enumerate((src / 'one.sak', src / 'two.sak', self.root / 'outside.sak')):
            target.write_bytes(b'\n' * i + b'pub func get() -> Int { return 1; }')
            if i:
                link.unlink()
            try:
                link.symlink_to(target)
            except OSError as error:
                if os.name == 'nt' and error.winerror == 1314:
                    self.skipTest('Windows requires permission to create symlinks')
                raise
            if i:
                self.watch(link)
            else:
                self.open(main, source)
            if i < 2:
                loc = self.query(main, 'definition', source.index('get'))
                self.assertEqual(loc['uri'], target.as_uri())
                self.assertEqual(loc['range']['start'], {'line': i, 'character': 9})
            else:
                self.assertNotIn(main, self.workspace.indexes)
                detail = self.workspace.published[main.as_uri()]['diagnostics'][0]['message']
                self.assertIn('outside package src directory', detail)
