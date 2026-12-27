"""Differential checks for repeated JSON documents with a changing payload."""

import json
import os
from pathlib import Path
import random
import shutil
import subprocess
import tempfile
import unittest

from sakust.compiler import build_executable, compile_source_file


ROOT = Path(__file__).resolve().parents[1]
PROGRAM = '''
    import std.json;
    func main() {
        var saved: Array<std.json.Value> = [];
        var index = 0;
        while true {
            let input = try_read_line();
            if input.done { break; }
            assert(input.ok, input.error);
            let doc = std.json.parse(input.value);
            if doc.ok {
                assert(doc.offset == len(input.value), "stale length");
                print(f"{doc.offset} {std.json.stringify(doc.value)}");
                if index < 3 || index % 373 == 0 { push(saved, doc.value); }
            } else {
                assert(std.json.kind(doc.value) == "invalid", "partial tree escaped");
                print(f"{doc.offset} error {doc.error}");
            }
            index = index + 1;
        }
        for v in saved { print(std.json.stringify(v)); }
    }
'''


class JsonTreeReuseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory(prefix='Sakust JSON tree ')
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        path = cls.root / 'tree.sak'
        path.write_text(PROGRAM, 'utf-8')
        cls.app = compile_source_file(path)
        cls.exe = build_executable(cls.app, cls.root / 'tree.exe')
        cls.plain = cls.variant('plain', '#define SK_JSON_NO_SHAPE 1\n' + cls.app.emit_c())

    @classmethod
    def variant(cls, name, code):
        c = cls.root / (name + '.c')
        c.write_text(code, 'ascii')
        exe = c.with_suffix('.exe')
        cls.app.link(c, exe, 'native', ())
        return exe

    def run_docs(self, docs, cmd):
        r = subprocess.run(cmd, input=('\n'.join(docs) + '\n').encode(), capture_output=True,
                           cwd=self.root, timeout=60)
        self.assertEqual((r.returncode, r.stderr), (0, b''), (r.stderr, r.stdout[-150:]))
        self.assertGreaterEqual(r.stdout.count(b'\n'), len(docs))
        return r.stdout

    def compare(self, docs):
        expected = self.run_docs(docs, [self.plain])
        self.assertEqual(self.run_docs(docs, [self.exe]), expected)
        return expected

    def test_alternating_types_empty_groups_and_fresh_keys(self):
        vals = [None, False, True, 0, -(10**67), '☕🎋', 'abc\n/\\"\t', '', '\x1f', 1.75e-21]
        objects = [{'': [[], {}, {'β': v}, [[{}], w]], 'other': {'k': w}, 'tail': v}
                   for v in vals for w in vals]
        docs = ['  ' + json.dumps(x, ensure_ascii=False) + '  ' for x in objects]
        lines = self.compare(docs).decode().split('\n')
        for line, obj in zip(lines, objects):
            self.assertEqual(json.loads(line.split(' ', 1)[1]), obj)
        # Make this exercise the optimized path, even if its eligibility changes.
        c = self.app.emit_c()
        success = 'if (sk_json_build_tree(plan, s, tree, &inspected)) {'
        self.assertEqual(c.count(success), 1)
        counted = self.variant('hits', c.replace(success, success + ' fputc(43, stderr);'))
        r = subprocess.run([counted], input=('\n'.join(docs) + '\n').encode(), capture_output=True, timeout=20)
        self.assertEqual((r.returncode, r.stderr), (0, b'+' * (len(docs) - 1)))

    def test_diagnostics_after_partial_matches_and_decoded_values(self):
        seed = r' { "a":[{},[],{"β":"\uD83D\uDE03"},0.002e-1], "b":true, "end":[null, "\n"] } '
        mutations = [seed[:i] for i in range(len(seed))]
        for i in range(len(seed)):
            mutations.extend(seed[:i] + x + seed[i+1:] for x in ('', '?', '"', '\\', '\t'))
        for val in ['00', '2e+', '0.', '-0e-0', 'false', 'null', '{}', '[1]', 't', '"', '1 2',
                    r'"\u0000"', r'"\ud800"', r'"\uD800\uDFFF"', r'"\U00000021"', r'"\u0a0x"']:
            mutations += [seed.replace(old, val) for old in ('0.002e-1', 'true', 'null', r'"\n"')]
        mutations += [seed + '1', seed.replace('end', r'\u0061'), seed.replace('end', 'a'),
                      seed.replace('end', 'abc'), seed.replace('"a"', r'"\u0061"'),
                      '{"b":true,"a":false}', '[{}, [], {"b":true}]']
        self.compare([doc for altered in mutations for doc in (seed, seed, altered)])

    def test_template_limits_and_changed_nesting(self):
        docs = []
        for n in (1, 7, 8, 9, 15, 16, 17, 63, 64, 65, 94, 95, 96, 97, 126, 127, 128, 129):
            for left, right in (('[' * n, ']' * n), ('[0,' * n, ']' * n),
                                ('[' + '0,' * (n - 1), ']'), ('{"' + 'x' * n + '":', '}')):
                docs.extend(left + v + right for v in ('0', '"abc"', 'null', '[1]', 'true', '0x'))
        for n in (1528, 1529, 1530, 1531, 1532, 65527, 65528, 65529, 65530):
            for v in ('0', '2', 'true', '"🐈"'):
                docs.extend(['{"' + 'x' * n + '":' + v + '}', '["' + 'x' * n + '",' + v + ']'])
        self.compare(docs)

    def test_retained_trees_survive_refills_relearning_and_collection(self):
        rng = random.Random(4197)
        docs = []
        for i in range(1850):
            row = {'number': i, 'data': [f'hello\n{i}', 'м' * rng.randrange(30, 180), {'': i % 2 == 0}]}
            if i % 47 == 30:
                row = dict(reversed(list(row.items())))
            doc = json.dumps(row, ensure_ascii=False, separators=(',', ':'))
            docs.append(doc[:-1] + '!' if i % 113 == 12 else doc)
        expected = self.compare(docs)
        retained = [docs[i] for i in range(len(docs)) if i < 3 or i % 373 == 0]
        self.assertEqual(expected.decode().split('\n')[len(docs):-1], retained)
        stress = self.variant('stress', '#define SK_GC_STRESS 1\n#define SK_JSON_SCALAR 1\n' + self.app.emit_c())
        self.assertEqual(self.run_docs(docs, [stress]), expected)

    def test_alternating_layouts_reuse_all_slots_and_reject_late_corruption(self):
        # Common suffix and distinct prefixes exercise the full ring. Every
        # replay must reconstruct the current fields, including escaped text.
        docs = [json.dumps({'k' + str(i % 8): [i, {'s': '猫\n' + str(i)}], 't': i % 2 == 0},
                           ensure_ascii=False, separators=(',', ':')) for i in range(128)]
        code = self.app.emit_c()
        hit = 'if (sk_json_build_tree(plan, s, tree, &inspected)) {'
        self.assertEqual(code.count(hit), 1)
        exe = self.variant('ring', code.replace(hit, hit + ' fputc(43, stderr);'))
        r = subprocess.run([exe], input=('\n'.join(docs) + '\n').encode(), capture_output=True, timeout=20)
        self.assertEqual((r.returncode, r.stderr), (0, b'+' * (len(docs) - 8)))
        self.assertEqual(r.stdout, self.run_docs(docs, [self.plain]))
        # Unfamiliar objects trigger backoff. A late miss must discard decoded
        # temporaries and recover the original diagnostic, even after a pause.
        changes = ['{"k' + str(i) + '":"\\n","z":false}' for i in range(40, 94)]
        for doc in docs:
            changes.extend([doc, doc[:-1] + ',"t":false}', doc[:-1] + ',"tail":1e-}', doc])
        self.compare(changes + docs)

    def test_stringify_allocates_one_result_for_a_complete_or_retained_subtree(self):
        source = self.root / 'render.sak'
        source.write_text('''
            import std.json;
            func main() {
                var saved: Array<std.json.Value> = [];
                while true {
                    let input = try_read_line();
                    if input.done { break; }
                    assert(input.ok, input.error);
                    let doc = std.json.parse(input.value);
                    assert(doc.ok, doc.error);
                    let part = std.json.get(doc.value, "sub");
                    assert(part.ok, part.error);
                    push(saved, part.value);
                    print(std.json.stringify(doc.value));
                }
                for part in saved { print(std.json.stringify(part)); }
            }
        ''', 'utf-8')
        app = compile_source_file(source)
        meter = (ROOT / 'tests/heap_meter.h').read_text('ascii')
        meter = meter.replace('static size_t meter_live, meter_peak;',
                              'static size_t meter_live, meter_peak, requests;').replace(
                                  '    meter_block *block = p ?', '    ++requests;\n    meter_block *block = p ?')
        code = app.emit_c()
        start = 'static sk_string sk_json_render(sk_array *tree, int64_t index) {'
        self.assertEqual(code.count(start), 1)
        # Include both traversal passes and publication in the count.
        wrapper = start + '''
            size_t before = requests;
            sk_string out = render_measured(tree, index);
            if (requests != before + 1) abort();
            fputc(43, stderr);
            return out;
        }'''
        end = code.index('\n}', code.index(start)) + 2
        code = code[:end].replace(start, start.replace('sk_json_render', 'render_measured')) + '\n' + wrapper + code[end:]
        prelude = '#define _POSIX_C_SOURCE 200809L\n#define HEAP_LIMIT 16777216\n#define SK_GC_STRESS 1\n'
        exe = self.variant('render', prelude + meter + '\n' + code)
        chars = ''.join(chr(i) for i in range(1, 32)) + '"/\\🍵音ё'
        groups = [[], {}, {'': [[], {}, False, 0, None, chars], chars: '😃'},
                  [{str(k): [k, chars]} for k in range(1200)]]
        parts = [json.dumps(g, ensure_ascii=False, separators=(',', ':')) for g in groups]
        parts.append('[' * 63 + '-0.1200E+98' + ']' * 63)
        roots = ['{"before":1,"sub":' + p + ',"after":[true,{}]}' for p in parts]
        docs = [json.dumps(json.loads(row), ensure_ascii=True) for row in roots[:-1]] + roots[-1:]
        r = subprocess.run([exe], input=('\n'.join(docs) + '\n').encode(), capture_output=True, timeout=40)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout, ('\n'.join(roots + parts) + '\n').encode())
        self.assertRegex(r.stderr, rb'^\+{10}heap peak=\d+ live=0\s*$')

    @unittest.skipUnless(shutil.which(os.environ.get('SAKUST_ZIG', 'zig')) and shutil.which('node'), 'WASI')
    def test_wasi_repeated_groups_and_tails(self):
        wasm = build_executable(self.app, self.root / 'tree.wasm', target='wasm32-wasi')
        docs = ['{"k":[' + v + ',{}]}' for v in ('1', 'false', '"✓"', 'null', '1e', '0', r'"\uDE00"')]
        self.assertEqual(self.run_docs(docs, ['node', '--no-warnings', ROOT / 'tests/wasi.cjs', wasm]),
                         self.run_docs(docs, [self.plain]))
