"""Publish once, select exact versions and restore checked projects without Git."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest


ROOT = Path(__file__).resolve().parents[1]


@contextmanager
def mirror(routes):
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            requests.append(self.path)
            status, headers, body = routes.get(self.path, (404, {}, b''))
            self.send_response(status)
            for name, value in headers.items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(body)

    with ThreadingHTTPServer(('127.0.0.1', 0), Handler) as server:
        worker = threading.Thread(target=server.serve_forever, args=(.02,), daemon=True)
        worker.start()
        try:
            yield f'http://127.0.0.1:{server.server_port}/packages/', requests
        finally:
            server.shutdown()
            worker.join(timeout=3)


class RegistryTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix='sakust catalog ')
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.registry = self.root / 'каталог 1'
        self.index = self.registry / 'index.json'
        self.dest = self.root / 'приложение'

    def cli(self, *args, code=0, registry=None, data=b''):
        cmd = [sys.executable, '-X', 'utf8', '-m', 'sakust', *args]
        if args[0] in ('search', 'publish', 'fetch'):
            cmd.extend(['--registry', registry or self.registry])
        proc = subprocess.run(cmd, cwd=ROOT, capture_output=True, input=data, timeout=45)
        if code is not None:
            self.assertEqual(proc.returncode, code, (args, proc.stdout, proc.stderr))
        self.assertNotIn(b'Traceback', proc.stderr)
        self.assertFalse(proc.stdout if proc.returncode else proc.stderr, proc)
        return proc

    def publish(self, name='series', **options):
        return self.cli('publish', ROOT / 'examples' / name, **options)

    def test_fetch_restores_dependencies_offline_and_repacks_identically(self):
        self.publish('metrics')
        raw = (self.registry / 'metrics-0.1.0.sakpkg').read_bytes()
        digest = sha256(raw).hexdigest()
        p = self.cli('fetch', 'metrics@0.1.0', '--sha256', digest.upper(), '-o', self.dest)
        self.assertIn(digest.encode(), p.stdout)
        self.registry.rename(self.root / 'disconnected')
        for path in [self.dest, self.dest / 'vendor/series']:
            self.cli('check', path)
            self.assertIn(b'2 passed, 0 failed', self.cli('test', path).stdout)
        data = b'{"group":"A","value":4}\n{"group":"A","value":8}\n'
        self.assertEqual(self.cli('run', self.dest, data=data).stdout,
                         b'{"group":"A","count":2,"min":4,"max":8,"mean":6}\n')
        copy = self.root / 'copy.sakpkg'
        self.cli('pack', self.dest, '-o', copy)
        self.assertEqual(copy.read_bytes(), raw)
        source = self.dest / 'vendor/series/src/lib.sak'
        source.write_bytes(source.read_bytes() + b'\n')
        self.assertIn(b'stale', self.cli('check', self.dest, code=1).stderr)

    def test_search_by_description_numeric_versions_and_immutable_republish(self):
        lib = self.root / 'prices'
        self.cli('init', lib, '--lib')
        manifest = lib / 'sakust.toml'
        first = manifest.read_bytes()
        for version in ['0.10.0', '0.2.0']:
            manifest.write_bytes(first.replace(b'0.1.0', version.encode()))
            self.cli('publish', lib, '--description', 'Сумма заказа')
        self.publish()
        self.assertEqual(self.cli('search', 'СУММА').stdout.decode().splitlines(),
                         ['prices@0.2.0  Сумма заказа', 'prices@0.10.0  Сумма заказа'])
        hits = json.loads(self.cli('search', 'PriCe', '--json').stdout)
        self.assertEqual([row['version'] for row in hits], ['0.2.0', '0.10.0'])
        self.assertEqual(self.cli('search', 'absent').stdout, b'')
        self.assertEqual(json.loads(self.cli('search', 'absent', '--json').stdout), [])
        previous = {p.name: p.read_bytes() for p in self.registry.iterdir()}
        self.cli('publish', lib, '--description', 'Сумма заказа')
        self.cli('publish', lib, '--description', 'changed', code=1)
        (lib / 'src/lib.sak').write_bytes(b'pub func value() -> Int { return 4; }')
        self.cli('publish', lib, '--description', 'Сумма заказа', code=1)
        self.assertEqual({p.name: p.read_bytes() for p in self.registry.iterdir()}, previous)
        self.cli('fetch', 'prices@0.1.0', '-o', self.dest, code=1)
        self.assertFalse(self.dest.exists())

    def test_corrupt_and_mislabelled_archives_never_reach_destination(self):
        self.publish()
        entry = self.registry / 'series-0.1.0.sakpkg'
        raw = entry.read_bytes()
        entry.write_bytes(raw.replace(b'Summary', b'Summarz'))
        self.assertIn(b'SHA-256', self.cli('fetch', 'series@0.1.0', '-o', self.dest, code=1).stderr)
        self.publish(code=1)
        entry.write_bytes(raw)
        doc = json.loads(self.index.read_bytes())
        for name, version in [('other', '0.1.0'), ('series', '0.2.0')]:
            doc['releases'][0].update(name=name, version=version)
            self.index.write_text(json.dumps(doc), 'utf-8')
            (self.registry / f'{name}-{version}.sakpkg').write_bytes(raw)
            self.assertIn(b'identity', self.cli('fetch', f'{name}@{version}', '-o', self.dest, code=1).stderr)
        self.assertFalse(self.dest.exists())

    def test_invalid_index_and_unchecked_project_cannot_replace_a_catalog(self):
        self.publish()
        original = self.index.read_bytes()
        item = json.loads(original)['releases'][0]
        for entries in [[item, item], [dict(item, name='../bad')], [dict(item, version='1.0.*')],
                        [dict(item, description='one\ntwo')], [dict(item, bytes=True)],
                        [dict(item, sha256='z' * 64)], [dict(item, url='elsewhere')], [None]]:
            invalid = json.dumps({'format': 1, 'releases': entries}).encode()
            self.index.write_bytes(invalid)
            self.cli('search', code=1)
            self.publish('metrics', code=1)
            self.assertEqual(self.index.read_bytes(), invalid)
            self.assertFalse((self.registry / 'metrics-0.1.0.sakpkg').exists())
        self.index.write_bytes(original)
        app = self.root / 'broken'
        self.cli('init', app)
        (app / 'src/unused.sak').write_bytes(b'func bad() -> Int { return false; }')
        self.assertIn(b'type mismatch', self.cli('publish', app, code=1).stderr)
        self.assertEqual(self.index.read_bytes(), original)
        self.assertEqual(sorted(p.name for p in self.registry.iterdir()), ['index.json', 'series-0.1.0.sakpkg'])

    def test_http_mirror_uses_exact_name_and_pin_before_fetching_bytes(self):
        self.publish()
        index = self.index.read_bytes()
        data = (self.registry / 'series-0.1.0.sakpkg').read_bytes()
        a, b = '/packages/index.json', '/packages/series-0.1.0.sakpkg'
        routes = {a: (200, {}, index), b: (200, {'Content-Length': str(len(data))}, data)}
        with mirror(routes) as (base, calls):
            self.assertEqual(self.cli('search', registry=base).stdout.splitlines(), [b'series@0.1.0'])
            self.cli('fetch', 'series@0.1.0', '--sha256', '0' * 64, '-o', self.dest, code=1, registry=base)
            self.assertEqual(calls, [a, a])
            self.assertFalse(self.dest.exists())
            self.cli('fetch', 'series@0.1.0', '-o', self.dest, registry=base)
            self.assertEqual(calls, [a, a, a, b])
            original = (self.dest / 'src/lib.sak').read_bytes()
            self.cli('fetch', 'series@0.1.0', '-o', self.dest, registry=base, code=1)
            self.assertEqual((self.dest / 'src/lib.sak').read_bytes(), original)

    def test_network_errors_and_invalid_selectors_leave_no_project(self):
        self.publish()
        a, b = '/packages/index.json', '/packages/series-0.1.0.sakpkg'
        routes = {a: (200, {}, self.index.read_bytes())}
        with mirror(routes) as (base, calls):
            for selector in ['series', 'series@latest', 'series@0.1', '../series@0.1.0', 'std@1.2.3']:
                self.cli('fetch', selector, '-o', self.dest, registry=base, code=1)
            self.assertEqual(calls, [])
            for reply in [(404, {}, b''), (302, {'Location': base + 'elsewhere'}, b''),
                          (200, {'Content-Length': '67108865'}, b''), (200, {}, b'x'),
                          (200, {}, b'x' * 1475), (200, {}, b'x' * 1474)]:
                routes[b] = reply
                self.cli('fetch', 'series@0.1.0', '-o', self.dest, registry=base, code=1)
                self.assertFalse(self.dest.exists())
            self.assertNotIn('/packages/elsewhere', calls)
            for payload in [b'{}', b'{"format":2,"format":1,"releases":[]}', b' ' * 1048577]:
                routes[a] = (200, {}, payload)
                self.cli('search', registry=base, code=1)
        for bad in ['http://example.invalid/repo', 'ftp://example.invalid', 'https://user@example.invalid/repo']:
            self.assertIn(b'registry', self.cli('search', registry=bad, code=1).stderr)

    def test_simultaneous_publishers_do_not_lose_an_accepted_version(self):
        with ThreadPoolExecutor(2) as executor:
            jobs = {name: executor.submit(self.publish, name, code=None) for name in ['series', 'metrics']}
            for name, job in jobs.items():
                outcome = job.result()
                if outcome.returncode:
                    self.assertIn(b'busy', outcome.stderr)
                    self.publish(name)
        self.assertEqual(self.cli('search').stdout.splitlines(), [b'metrics@0.1.0', b'series@0.1.0'])

    def test_orphan_recovery_never_overwrites_an_unpublished_archive(self):
        self.publish()
        index = self.index.read_bytes()
        self.index.unlink()
        archive = self.registry / 'series-0.1.0.sakpkg'
        raw = archive.read_bytes()
        archive.write_bytes(b'other')
        self.publish(code=1)
        self.assertEqual(archive.read_bytes(), b'other')
        self.assertFalse(self.index.exists())
        archive.write_bytes(raw)
        self.publish()
        self.assertEqual(self.index.read_bytes(), index)
        self.assertEqual(archive.read_bytes(), raw)

    def test_bad_metadata_no_case_aliases_and_no_remote_publish(self):
        self.publish()
        original = self.index.read_bytes()
        with mirror({}) as (base, calls):
            self.publish('metrics', registry=base, code=1)
            self.cli('fetch', 'series@0.1.0', '-o', self.dest, '--sha256', '123', registry=base, code=1)
            self.assertEqual(calls, [])
        app = self.root / 'Series'
        self.cli('init', app)
        self.cli('publish', app, code=1)
        self.cli('publish', ROOT / 'examples/metrics', '--description', 'a' * 201, code=1)
        self.assertEqual(self.index.read_bytes(), original)
        self.assertEqual(len(list(self.registry.glob('*.sakpkg'))), 1)
