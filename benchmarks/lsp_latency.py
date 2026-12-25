"""Measure the Sakust stdio language server and validate every response."""

import argparse
from collections import defaultdict
from contextlib import ExitStack
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
from queue import Empty, Queue
from statistics import median
import subprocess
import sys
import tempfile
from threading import Thread
from time import perf_counter_ns

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from sakust.lsp import read_frame


def check(condition, detail):
    if not condition:
        raise ValueError(detail)


def point(text, word):
    before = text[:text.index(word)]
    return {'line': before.count('\n'), 'character': len(before.rsplit('\n', 1)[-1].encode('utf-16-le')) // 2}


def frame(method, ident=None, **params):
    packet = {'jsonrpc': '2.0', 'method': method, 'params': params}
    if ident is not None:
        packet['id'] = ident
    data = json.dumps(packet, ensure_ascii=False, separators=(',', ':')).encode()
    return f'Content-Length: {len(data)}\r\n\r\n'.encode() + data


class Client:
    def __init__(self, root, stack):
        self.replies = Queue()
        self.versions = {}
        self.ident = 0
        self.stderr = stack.enter_context(tempfile.TemporaryFile())
        self.process = stack.enter_context(subprocess.Popen(
            [sys.executable, '-B', '-m', 'sakust', 'lsp'], cwd=root, env={**os.environ, 'PYTHONUTF8': '1'},
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self.stderr))
        stack.callback(self.stop)
        Thread(target=self.read, daemon=True).start()
        info, _ = self.request('initialize', capabilities={})
        check(info['capabilities']['positionEncoding'] == 'utf-16', info)
        self.send(frame('initialized'))

    def read(self):
        try:
            while True:
                self.replies.put(json.loads(read_frame(self.process.stdout)))
        except (OSError, ValueError) as error:
            self.replies.put(error)

    def send(self, data):
        self.process.stdin.write(data)
        self.process.stdin.flush()

    def exchange(self, data):
        start = perf_counter_ns()
        self.send(data)
        try:
            reply = self.replies.get(timeout=90)
        except Empty as error:
            raise TimeoutError('LSP did not reply') from error
        elapsed = (perf_counter_ns() - start) / 1e6
        if isinstance(reply, Exception):
            raise reply
        check(reply.get('jsonrpc') == '2.0' and 'error' not in reply, reply)
        return reply, round(elapsed, 3)

    def request(self, method, **params):
        self.ident += 1
        reply, elapsed = self.exchange(frame(method, self.ident, **params))
        check(reply.get('id') == self.ident, reply)
        return reply['result'], elapsed

    def query(self, method, path, pos, **params):
        return self.request('textDocument/' + method, textDocument={'uri': path.as_uri()}, position=pos, **params)

    def diagnostics(self, data, path, error=None):
        packet, elapsed = self.exchange(data)
        report = packet.get('params', {})
        check(packet.get('method') == 'textDocument/publishDiagnostics' and report.get('uri') == path.as_uri()
              and report.get('version') == self.versions[path], packet)
        if error is None:
            check(report['diagnostics'] == [], report)
        else:
            expected, start = error
            diagnostic, = report['diagnostics']
            check(diagnostic['severity'] == 1 and diagnostic['source'] == 'sakust' and
                  expected in diagnostic['message'] and diagnostic['range']['start'] == start, report)
        return elapsed

    def edit(self, path, text, error=None):
        self.versions[path] = version = self.versions.get(path, 0) + 1
        doc = {'uri': path.as_uri(), 'version': version}
        if version == 1:
            data = frame('textDocument/didOpen', textDocument={**doc, 'languageId': 'sakust', 'text': text})
        else:
            data = frame('textDocument/didChange', textDocument=doc, contentChanges=[{'text': text}])
        return self.diagnostics(data, path, error)

    def stop(self):
        if self.process.poll() is None:
            self.process.kill()
        self.process.wait()

    def close(self):
        self.request('shutdown')
        self.send(frame('exit'))
        self.process.stdin.close()
        code = self.process.wait(timeout=15)
        self.stderr.seek(0)
        errors = self.stderr.read()
        check(code == 0 and not errors, (code, errors[:512]))


def package(folder, count):
    src = folder / 'src'
    src.mkdir(parents=True)
    (folder / 'sakust.toml').write_bytes(b'[package]\nname="demo"\nversion="0.1.0"\n')
    (src / 'common.sak').write_bytes(b'pub func adjust(n: Int) -> Int { return n + 1; }\n')
    imports, calls = [], []
    for i in range(count):
        name = f'm{i:03}'
        functions = ''.join(f'pub func value{j}(n: Int) -> Int {{\n    let fee = demo.common.adjust(n);\n'
                            f'    if fee < 0 {{ return 0; }}\n    return fee + {i+j};\n}}\n' for j in range(8))
        (src / (name + '.sak')).write_bytes(('import demo.common;\n' + functions).encode())
        imports.append(f'import demo.{name};')
        calls.append(f'    total = total + demo.{name}.value0(seed);')
    main = src / 'main.sak'
    main.write_bytes('\n'.join([*imports, 'func main() {', '    /*🐘*/ let seed: Int = 1;', '    var total = 0;',
                                *calls, '    print(seed);', '    print(total);', '}', '']).encode())
    return main


def edits(client, path, source, i):
    text = source.replace('Int = 1;', f'Int = {2 + i % 2};')
    times = {'change': client.edit(path, text)}
    bad = source.replace('Int = 1;', 'Int = true;')
    times['type_error'] = client.edit(path, bad, ('expected Int, found Bool', point(bad, 'let seed')))
    times['recovery'] = client.edit(path, text)
    pos = point(text, 'value0(seed)')
    items, times['module_completion'] = client.query('completion', path, pos)
    check({f'value{j}' for j in range(8)} <= {item['label'] for item in items}, items)
    items, times['local_completion'] = client.query('completion', path, point(text, 'seed);\n    print(total)'))
    check('seed' in {item['label'] for item in items}, items)
    return times


def disk_change(client, path, text):
    module = path.parent / 'm000.sak'
    before, stamp = module.read_bytes(), module.stat()
    changed = before.replace(b'value0', b'valueZ')
    check(changed != before, 'missing declaration')
    event = frame('workspace/didChangeWatchedFiles', changes=[{'uri': module.as_uri(), 'type': 2}])
    for data, error in [(changed, ('unknown function', point(text, 'value0(seed)'))), (before, None)]:
        module.write_bytes(data)
        os.utime(module, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
        now = module.stat()
        check((now.st_mtime_ns, now.st_size) == (stamp.st_mtime_ns, stamp.st_size), 'file metadata changed')
        client.diagnostics(event, path, error)


def navigation(folder):
    folder.mkdir()
    main = folder / 'main.sak'
    lib = folder / 'helper.sak'
    text = 'import helper; func main() { /*' + '🙂' * 16384 + '*/ print(helper.inc(1)); }'
    imported = ('// abcdefghijklmnopqrstuvwxyz' * 4 + '\n') * 4096 + '/*🐘*/ pub func inc(n: Int) -> Int { return n+1; }'
    main.write_bytes(text.encode())
    lib.write_bytes(imported.encode())
    cursor, target = point(text, 'inc('), point(imported, 'inc(')

    def lookups(client, path, source, i):
        times = {}
        hover, times['hover_utf16'] = client.query('hover', path, cursor)
        check('inc(n: Int) -> Int' in hover['contents']['value'], hover)
        loc, times['definition'] = client.query('definition', path, cursor)
        check(loc['uri'] == lib.as_uri() and loc['range']['start'] == target, loc)
        refs, times['references'] = client.query('references', path, cursor, context={'includeDeclaration': True})
        check(len(refs) == 2 and loc in refs and any(r['uri'] == path.as_uri() and r['range']['start'] == cursor
                                                   for r in refs), refs)
        return times

    return main, lookups


def compare(roots, name, path, action, warmups, runs):
    source = path.read_text(encoding='utf-8')
    rows = {}
    with ExitStack() as stack:
        clients = {key: Client(root, stack) for key, root in roots.items()}
        for key, client in clients.items():
            rows[key] = {'open_ms': client.edit(path, source), 'samples_ms': defaultdict(list)}
        for i in range(-warmups, runs):
            for key in (reversed(clients) if i % 2 else clients):
                data = action(clients[key], path, source, i)
                if i >= 0:
                    for op, value in data.items():
                        rows[key]['samples_ms'][op].append(value)
        for key, client in clients.items():
            if action is edits:
                disk_change(client, path, source)
            client.close()
            summary = rows[key]['median_ms'] = {op: median(xs) for op, xs in rows[key]['samples_ms'].items()}
            print('PASS', name, key, summary, flush=True)
    return rows


def fingerprint(root, folders=('sakust',)):
    digest = sha256()
    for folder in folders:
        for file in sorted((root / folder).rglob('*')):
            if file.suffix in ('.py', '.sak', '.toml', '.lock') and file.is_file():
                digest.update(file.relative_to(root).as_posix().encode() + b'\0' + sha256(file.read_bytes()).digest())
    return digest.hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline', type=Path, help='alternate requests against another checkout')
    parser.add_argument('--modules', type=int, default=32, help='direct imports in the generated package')
    parser.add_argument('--output', type=Path, help='run two warmups and nine measured iterations, then write JSON')
    args = parser.parse_args()
    if args.modules < 1:
        parser.error('--modules must be positive')
    roots = {'baseline': args.baseline.resolve()} if args.baseline else {}
    roots['current'] = ROOT
    for root in roots.values():
        if not (root / 'sakust/lsp.py').is_file():
            parser.error(f'no Sakust LSP in {root}')
    warmups, runs = (2, 9) if args.output else (0, 1)
    result = dict(warmups=warmups, runs=runs, modules=args.modules, python=platform.python_version(),
                  platform=platform.platform(), sha256={k: fingerprint(v) for k, v in roots.items()}, workloads={})

    result['script_sha256'] = sha256(Path(__file__).read_bytes()).hexdigest()
    result['examples_sha256'] = fingerprint(ROOT / 'examples', ('order_release', 'inventory_api', 'ledger', 'ledger_db'))

    def example(client, path, source, i):
        return {'change': client.edit(path, source + f'\n// {i % 2}\n')}

    with tempfile.TemporaryDirectory(prefix='sakust lsp ') as tmp:
        folder = Path(tmp).resolve()
        for name, path, action in [('order_release', ROOT / 'examples/order_release/src/main.sak', example),
                                   ('inventory_api', ROOT / 'examples/inventory_api/src/main.sak', example),
                                   ('package', package(folder / 'demo', args.modules), edits),
                                   ('navigation', *navigation(folder / 'navigation'))]:
            result['workloads'][name] = compare(roots, name, path, action, warmups, runs)
        result['generated_sha256'] = fingerprint(folder, ('demo', 'navigation'))
    if args.output:
        args.output.write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8', newline='\n')


if __name__ == '__main__':
    main()
