"""Exercise import reuse through the same workspace used by the stdio server."""

import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from sakust.compiler import ImportTokenCache
from sakust.lexer import Lexer
from sakust.lsp import Workspace
from sakust.project import Project, init_package
from sakust.source import CompileError, SourceFile


class WorkspaceImportTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix='sakust imports ')
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.main = self.root / 'main.sak'
        self.lib = self.root / 'lib.sak'
        self.messages = []
        self.workspace = Workspace(self.messages.append, False, False)

    def open(self, path, text):
        self.workspace.update('textDocument/didOpen', {'textDocument': {
            'uri': path.as_uri(), 'version': 1, 'text': text}})

    def change(self, path, text, version=2):
        self.workspace.update('textDocument/didChange', {
            'textDocument': {'uri': path.as_uri(), 'version': version}, 'contentChanges': [{'text': text}]})

    def watch(self, path):
        self.workspace.update('workspace/didChangeWatchedFiles', {'changes': [{'uri': path.as_uri(), 'type': 2}]})

    def errors(self, path):
        return self.workspace.published[path.as_uri()]['diagnostics']

    def test_reuse_tokens_but_parse_and_check_each_import_again(self):
        # The parser splits the >= token by replacing a member of its input list.
        lib = ('struct Box<T> { value: T; } pub func get() -> Int { '
               'let b: Box<Int>=Box<Int> { value: 7 }; return b.value; }')
        self.lib.write_bytes(lib.encode())
        main = 'import lib; func main() { print(lib.get()); }'
        scanned = []
        tokenize = Lexer.tokenize

        def record(lexer, **kwargs):
            scanned.append(lexer.source.path)
            return tokenize(lexer, **kwargs)

        with patch.object(Lexer, 'tokenize', record):
            self.open(self.main, main)
            first = self.workspace.indexes[self.main].files[self.lib]
            first.functions[0].body.statements.clear()
            self.change(self.main, main + '\n')
            self.assertFalse(self.errors(self.main))
            second = self.workspace.indexes[self.main].files[self.lib]
            self.assertIsNot(first, second)
            self.assertEqual(len(second.functions[0].body.statements), 2)
            self.assertEqual(scanned.count(str(self.lib)), 1)
            self.assertEqual(scanned.count(str(self.main)), 2)
            self.workspace = Workspace(self.messages.append, False, False)
            self.open(self.main, main)
            self.assertEqual(scanned.count(str(self.lib)), 2)

    def test_completion_and_rename_reuse_imports_and_observe_disk_changes(self):
        lib = 'pub struct Item { price: Int; } pub func get() -> Item { return Item { price: 1 }; }'
        self.lib.write_bytes(lib.encode())
        source = 'import lib; func main() { let item = lib.get(); print(item.price); }'
        scanned = []
        tokenize = Lexer.tokenize

        def record(lexer, **kwargs):
            scanned.append(lexer.source.path)
            return tokenize(lexer, **kwargs)

        def query(method, at, **options):
            return self.workspace.query('textDocument/' + method, {
                'textDocument': {'uri': self.main.as_uri()}, 'position': {'line': 0, 'character': at}, **options})

        with patch.object(Lexer, 'tokenize', record):
            self.open(self.main, source)
            result = query('completion', source.index('price'))
            self.assertEqual([c['label'] for c in result], ['price'])
            edits = query('rename', source.index('item'), newName='row')
            self.assertEqual(len(edits['changes'][self.main.as_uri()]), 2)
            self.assertEqual(scanned.count(str(self.lib)), 1)
            self.lib.write_bytes(lib.replace('price', 'count').encode())
            result = query('completion', source.index('price'))
            self.assertEqual([c['label'] for c in result], ['count'])
            self.assertEqual(scanned.count(str(self.lib)), 2)

    def test_watch_checks_content_even_at_same_size_and_timestamp_and_retracts_errors(self):
        source = b'pub func get() -> Int { return 42; }'
        self.lib.write_bytes(source)
        stamp = self.lib.stat()
        self.open(self.main, 'import lib; func main() { print(lib.get()); }')
        self.lib.write_bytes(source.replace(b'42', b'??'))
        os.utime(self.lib, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
        self.assertEqual((self.lib.stat().st_size, self.lib.stat().st_mtime_ns), (stamp.st_size, stamp.st_mtime_ns))
        self.watch(self.lib)
        self.assertNotIn(self.main, self.workspace.indexes)
        self.assertEqual(self.errors(self.lib)[0]['range']['start'], {'line': 0, 'character': source.index(b'42')})
        self.lib.write_bytes(source.replace(b'42', b'99'))
        self.watch(self.lib)
        self.assertIn({'uri': self.lib.as_uri(), 'diagnostics': []}, [m['params'] for m in self.messages])
        self.assertIn('99', self.workspace.indexes[self.main].files[self.lib].source.text)
        self.lib.unlink()
        self.watch(self.lib)
        self.assertIn('was not found', self.errors(self.main)[0]['message'])

    def test_open_buffer_wins_until_close_and_changes_recheck_importers(self):
        lib = 'pub func inc(n: Int) -> Int { return n; }'
        self.lib.write_bytes(lib.encode())
        self.open(self.main, 'import lib; func main() { print(lib.inc(2)); }')
        self.open(self.lib, lib.replace('Int', 'Bool'))
        self.assertIn('expected Bool, found Int', self.errors(self.main)[0]['message'])
        self.change(self.lib, lib)
        self.assertFalse(self.errors(self.main))
        self.lib.write_bytes(lib.replace('Int', 'String').encode())
        self.watch(self.lib)
        self.assertFalse(self.errors(self.main))
        self.workspace.update('textDocument/didClose', {'textDocument': {'uri': self.lib.as_uri()}})
        self.assertIn('expected String, found Int', self.errors(self.main)[0]['message'])

    def test_separate_packages_with_the_same_name_and_changed_lock(self):
        projects = []
        for folder, kind, value in [('one', 'Int', '3'), ('two', 'Bool', 'true')]:
            home = self.root / folder
            app, dep = home / 'app', home / 'maths'
            manifest = init_package(app, False)
            init_package(dep, True)
            with manifest.open('a', encoding='utf-8') as file:
                file.write('maths = { path = "../maths" }\n')
            lib, main = dep / 'src/lib.sak', app / 'src/main.sak'
            lib.write_bytes(f'pub func id(x: {kind}) -> {kind} {{ return x; }}'.encode())
            lock = Project(app).write_lock()
            self.open(main, f'import maths; func main() {{ print(maths.id({value})); }}')
            projects.append((main, lib, lock))
        self.watch(projects[0][1])
        for main, lib, _ in projects:
            self.assertFalse(self.errors(main))
            self.assertEqual(self.workspace.indexes[main].files[lib].source.text, lib.read_text('utf-8'))
        main, lib, lock = projects[0]
        original = lock.read_bytes()
        self.open(lib, lib.read_text('utf-8'))
        lib.write_bytes(lib.read_bytes() + b'\n')
        self.watch(lib)
        self.assertIn('sakust lock', self.errors(main)[0]['message'])
        self.assertFalse(self.errors(projects[1][0]))
        self.assertEqual(lock.read_bytes(), original)


class ImportTokenLimitTests(unittest.TestCase):
    def test_lru_counts_replacements_and_skips_oversized_inputs(self):
        cache = ImportTokenCache()
        cache.MAX_FILES, cache.MAX_TOKENS, cache.MAX_CHARS = 2, 5, 10
        for key in 'abac':
            cache.tokenize(SourceFile(key, 'x'))
        self.assertEqual(list(cache._entries), ['a', 'c'])
        cache.tokenize(SourceFile('a', 'x y'))
        self.assertEqual((cache._tokens, cache._chars), (5, 6))
        cache.tokenize(SourceFile('d', 'z z'))
        self.assertEqual(list(cache._entries), ['d'])
        cache.tokenize(SourceFile('e', ' ' * 8))
        self.assertEqual(list(cache._entries), ['e'])
        for text in (' ' * 10, 'x x x x x'):
            src = SourceFile('f', text)
            self.assertEqual(cache.tokenize(src), Lexer(src).tokenize())
            self.assertEqual(list(cache._entries), ['e'])
        with self.assertRaises(CompileError):
            cache.tokenize(SourceFile('e', '@'))
        self.assertEqual((len(cache._entries), cache._tokens, cache._chars), (0, 0, 0))
