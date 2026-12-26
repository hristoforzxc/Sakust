"""Install a wheel offline and exercise the installed CLI outside the project."""

import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from urllib.parse import quote
import venv
from zipfile import ZipFile

from check_sync_install import check_sync
from course_api import serve
from local_server import overlap, running


ROOT = Path(__file__).resolve().parents[1]


def check(wheel: Path, *, with_js=False) -> None:
    with ZipFile(wheel) as archive:
        for directory, extension in [('.', 'py'), ('runtime', 'h'), ('std', 'sak')]:
            expected = {p.relative_to(ROOT).as_posix(): p.read_bytes()
                        for p in (ROOT / 'sakust' / directory).glob('*.' + extension)}
            if not expected or any(archive.read(name) != data for name, data in expected.items()):
                raise ValueError(f'stale or missing {directory} files')
            print(f'PASS wheel contents: {len(expected)} {extension} files')

    with tempfile.TemporaryDirectory(prefix='sakust-install-') as work:
        cwd = Path(work)
        env = {k: v for k, v in os.environ.items() if k.upper() not in ('PYTHONPATH', 'PYTHONHOME')}
        env.update(PYTHONUTF8='1', PYTHONNOUSERSITE='1')
        venv.create(cwd / 'env', with_pip=True)
        bin_dir = cwd / ('env/Scripts' if os.name == 'nt' else 'env/bin')
        python = bin_dir / ('python.exe' if os.name == 'nt' else 'python')
        cli = bin_dir / ('sakust.exe' if os.name == 'nt' else 'sakust')
        subprocess.run([python, '-I', '-m', 'pip', '--isolated', 'install', '--no-index', '--no-deps', wheel],
                       cwd=cwd, env=env, check=True, timeout=90)

        def run(*args, data=b''):
            result = subprocess.run([cli, *args], cwd=cwd, env=env, input=data, capture_output=True, timeout=90)
            if result.returncode or result.stderr:
                raise RuntimeError((args, result.returncode, result.stdout, result.stderr))
            return result.stdout.replace(b'\r\n', b'\n')

        if with_js:
            # Force the installed compiler and runtime to build outside the checkout.
            for filename in ('search.sak', 'demo.mjs', 'stream.mjs'):
                shutil.copyfile(ROOT / 'examples/web_search' / filename, cwd / filename)
            run('lib', 'search.sak', '--js', '--export', 'search', '--export', 'search_block')
            for suffix in ('.mjs', '.wasm', '.d.mts'):
                if not (cwd / 'build' / ('search' + suffix)).stat().st_size:
                    raise ValueError('empty generated library file ' + suffix)
            result = subprocess.run(['node', 'demo.mjs'], cwd=cwd, env=env, capture_output=True,
                                    timeout=30, check=True)
            if result.stderr or json.loads(result.stdout) != {
                    'lines': 3, 'count': 2, 'hits': [[3, 'чай 🍵'], [1, 'чай с мятой']]}:
                raise ValueError(('installed WebAssembly search', result.stdout, result.stderr))
            print('PASS JS/TypeScript bindings, WebAssembly and Node search from the installed wheel')

        check_sync(run, cwd, python, env, with_js=with_js)
        for name in ('series', 'metrics'):
            shutil.copytree(ROOT / 'examples' / name, cwd / name, ignore=shutil.ignore_patterns('build'))
            output = run('test', name)
            if b'2 passed, 0 failed' not in output:
                raise ValueError(output)
        run('publish', 'metrics', '--description', 'Сводка', '--registry', 'local')
        [item] = json.loads(run('search', 'сводка', '--registry', 'local', '--json'))
        published = (ROOT / 'registry/metrics-0.1.0.sakpkg').read_bytes()
        if item['sha256'] != sha256(published).hexdigest() or item['bytes'] != len(published):
            raise ValueError('installed publisher changed the metrics archive')
        run('fetch', 'metrics@0.1.0', '--registry', 'local', '--sha256', item['sha256'], '-o', 'report')
        shutil.rmtree(cwd / 'local')
        run('check', 'report/vendor/series')
        run('pack', 'report', '-o', 'verified.sakpkg')
        if (cwd / 'verified.sakpkg').read_bytes() != published:
            raise ValueError('installed fetch did not restore the published graph')
        print('PASS installed publish, search, pinned fetch and offline repack')
        run('init', 'demo')
        if run('run', 'demo') != b'Hello, demo!\n':
            raise ValueError('init/run failed')
        shutil.copyfile(ROOT / 'tests/storage.sak', cwd / 'storage.sak')
        if run('run', 'storage.sak').splitlines() != [b'-2147516544', b'65534', b'255/0/255', b'false']:
            raise ValueError('installed compiler changed fixed-width integers or byte snapshots')
        print('PASS fixed-width arithmetic, map keys and byte snapshots from the installed wheel')
        source = cwd / 'format.sak'
        mixed = b'func main(){print("// keep  ");}\n'
        want = b'func main() {\n    print("// keep  ");\n}\n'
        source.write_bytes(mixed)
        if run('fmt', '--stdout', source) != want or source.read_bytes() != mixed:
            raise ValueError('formatter preview changed the source or literal')
        run('fmt', source)
        if run('fmt', '--check', source) or source.read_bytes() != want:
            raise ValueError('installed formatter did not produce stable output')
        print('PASS installed formatter preview, rewrite and check')
        (cwd / 'numbers.sak').write_text('''
            import std.option;
            import std.result;
            func main() {
                let rows = parallel_map(["0", "7"], 2, std.result.integer);
                match std.result.collect(rows) {
                    Err(reason) { print(reason); }
                    Ok(xs) {
                        for i in [-1, 0, 1, 2] {
                            match std.option.at(xs, i) { None { print("missing"); } Some(n) { print(n); } }
                        }
                    }
                }
            }
        ''', encoding='utf-8')
        if run('run', 'numbers.sak') != b'missing\n0\n7\nmissing\n':
            raise ValueError('installed enum modules lost an index or a zero')
        print('PASS std.result and std.option across parallel_map and nested match')
        shutil.copyfile(ROOT / 'tests/propagation.sak', cwd / 'propagation.sak')
        if run('run', 'propagation.sak') != (b'30\ninvalid decimal Int\n0\nInt parsing overflow\n'
                                             b'expected two numbers\n0\n-1\n'):
            raise ValueError('installed compiler changed propagation or variant inference')
        print('PASS postfix ? and contextual variants in the installed compiler')
        shutil.copyfile(ROOT / 'tests/tasks.sak', cwd / 'tasks.sak')
        if run('run', 'tasks.sak') != b'42\n':
            raise ValueError('installed std.task lost borrowed input or worker results')
        shutil.copyfile(ROOT / 'examples/stock_diff.sak', cwd / 'diff.sak')
        data = ROOT / 'examples'
        if run('run', 'diff.sak', '--', data / 'ledger/expected.jsonl', data / 'stock/after.jsonl') != (
                data / 'stock/changes.jsonl').read_bytes():
            raise ValueError('installed stock_diff changed the inventory report')
        print('PASS installed std.task input lifetime, cancellation and streamed comparison')
        shutil.copyfile(ROOT / 'examples/replace_file.sak', cwd / 'replace_file.sak')
        binary = cwd / 'fixture.bin'
        original = b'\xff' * 16383 + 'чай'.encode() + b'\x00\r\n'
        binary.write_bytes(original)
        if (run('run', 'replace_file.sak', '--', binary, binary, 'чай', 'tea', '16389') != b'1\n' or
                binary.read_bytes() != original.replace('чай'.encode(), b'tea')):
            raise ValueError('installed std.rewrite lost a split match or changed surrounding bytes')
        print('PASS installed std.search and std.rewrite across a split UTF-8 character')
        shutil.copyfile(ROOT / 'examples/settle_csv.sak', cwd / 'settle.sak')
        paid = cwd / 'fees.csv'
        if (run('run', 'settle.sak', '--', '-', paid, '125', data=b'id,amount\n007,0.4\nr,-1.20') !=
                b'{"rows":2,"amount":"-0.80","fee":"-0.02","net":"-0.78"}\n' or
                paid.read_bytes() != b'id,amount,fee,net\n007,0.40,0.00,0.40\nr,-1.20,-0.02,-1.18\n'):
            raise ValueError('installed std.money changed a half-cent tie or refund')
        print('PASS installed std.money and CSV settlement')
        shutil.copyfile(ROOT / 'examples/reconcile_csv.sak', cwd / 'reconcile.sak')
        bank = cwd / 'bank.csv'
        bank.write_bytes(b'id,net\n007,0.10\n007,0.30\nr,-1.18')
        if (run('run', 'reconcile.sak', '--', paid, bank, 'diff.csv') !=
                b'{"matched":2,"missing":0,"unexpected":0,"different":0}\n' or
                (cwd / 'diff.csv').read_bytes() != b'id,expected,actual,status\n'):
            raise ValueError('installed reconciliation failed to group transfers')
        print('PASS installed terminal loops and reconciliation of the settlement output')
        shutil.copyfile(ROOT / 'examples/sort_csv.sak', cwd / 'sort_csv.sak')
        ordered = cwd / 'ordered.csv'
        if (run('run', 'sort_csv.sak', '--', '-', ordered, 'id',
                data=b'\xef\xbb\xbfid,note\r\n2,last\n"007","a\nb"\n007,second') != b'{"rows":3}\n' or
                ordered.read_bytes() != b'id,note\n007,"a\nb"\n007,second\n2,last\n'):
            raise ValueError('installed std.csv_sort changed order or multiline CSV fields')
        bad_sort = subprocess.run([python, '-I', '-X', 'utf8', '-m', 'sakust', 'run', 'sort_csv.sak',
                                   '--', '-', ordered, 'id'],
                                  input=b'id,note\n007,ok\nbad', cwd=cwd, env=env, capture_output=True, timeout=60)
        if (bad_sort.returncode != 1 or bad_sort.stdout or
                ordered.read_bytes() != b'id,note\n007,"a\nb"\n007,second\n2,last\n'):
            raise ValueError('installed std.csv_sort failed to preserve previous output on error')
        print('PASS installed std.csv_sort stability, BOM handling and rollback')
        shutil.copyfile(ROOT / 'examples/latency_report.sak', cwd / 'latency.sak')
        requests = b'status,ms\n' + b'200,40\n201,220\n503,0\n' * 257
        if run('run', 'latency.sak', data=requests) != b'{"requests":771,"ok":514,"p50_ms":40,"p95_ms":220}\n':
            raise ValueError('installed array operations changed HTTP latency ranks')
        print('PASS installed array_filter, array_map and array_fold across batches')
        (cwd / 'predicates.sak').write_text("""func main() {
    let limit = 2;
    let xs = array_filter([1, 2, 3], x => x >= limit);
    print(array_any(xs, x => x == limit));
    print(array_all(xs, x => x > limit));
    print(array_fold(xs, 0, (a, x) => a + x));
}""", encoding='utf-8')
        if run('run', 'predicates.sak') != b'true\nfalse\n5\n':
            raise ValueError('installed compiler lost lambda captures or predicate results')
        shutil.copyfile(ROOT / 'examples/select_csv.sak', cwd / 'select_csv.sak')
        run('pack', ROOT / 'examples/order_release', '-o', 'order_release.sakpkg')
        run('unpack', 'order_release.sakpkg', '-o', 'order_release')
        (cwd / 'orders.csv').write_bytes(b'id,buyer,sku,qty,note\n007,A,"tea,green",2,"top\nshelf"\n')
        if (run('run', 'select_csv.sak', '--', 'orders.csv', 'draft.csv', 'sku', 'id', 'qty', 'note') !=
                b'{"rows":1,"columns":4}\n' or
                run('run', 'order_release', '--', 'orders.csv', 'draft.csv', 'released.csv') !=
                b'{"rows":1,"units":2}\n' or
                (cwd / 'released.csv').read_bytes() != b'sku,id,qty,note\n"tea,green",007,2,"top\nshelf"\n'):
            raise ValueError('installed projection and release changed an order')
        print('PASS installed lambdas, projection and restored order_release package')
        rows = (cwd / 'metrics/records.jsonl').read_bytes()
        expected = (b'{"group":"east","count":1,"min":-2,"max":-2,"mean":-2}\n'
                    b'{"group":"west","count":2,"min":8.75,"max":13.25,"mean":11}\n')
        if run('run', 'metrics', data=rows) != expected:
            raise ValueError('installed compiler produced incorrect statistics')
        shutil.copyfile(ROOT / 'examples/jsonl_get.sak', cwd / 'jsonl.sak')
        if run('run', 'jsonl.sak', '--', '3', '/value', data=rows) != b'13.25\n-2\n8.75\n':
            raise ValueError('installed parallel transform lost order')
        print('PASS ordered parallel JSON Lines selection')
        shutil.copyfile(ROOT / 'examples/jsonl_file.sak', cwd / 'snapshot.sak')
        snapshot = cwd / 'snapshot.jsonl'
        snapshot.write_bytes(rows)
        if run('run', 'snapshot.sak', '--', snapshot, snapshot, '/value') or snapshot.read_bytes() != b'13.25\n-2\n8.75\n':
            raise ValueError('installed std.fs failed in-place JSON Lines selection')
        print('PASS streaming file replacement')
        for name in ('jsonl_file.sak', 'jsonl_dir.sak'):
            shutil.copyfile(ROOT / 'examples' / name, cwd / name)
        folder = cwd / 'отдел 1'
        folder.mkdir()
        (folder / 'ёж.jsonl').write_bytes(rows)
        (folder / '01.jsonl').write_bytes(b'{"value":0.00}')
        merged = folder / 'summary.ndjson'
        if run('run', 'jsonl_dir.sak', '--', folder, merged, '/value') or merged.read_bytes() != b'0.00\n13.25\n-2\n8.75\n':
            raise ValueError('installed std.dir lost files or changed JSON number spelling')
        print('PASS directory batch from the installed compiler')
        shutil.copyfile(ROOT / 'examples/csv_totals.sak', cwd / 'csv_totals.sak')
        run('build', 'csv_totals.sak', '-o', 'csv.exe')
        csv_file = cwd / 'суммы.csv'
        csv_file.write_bytes(b'group,amount\r\n"a\r\nb",7\n"a\nb",2\r"a\r\nb",-3')
        for argv, data in [([], csv_file.read_bytes()), ([csv_file], b'')]:
            result = subprocess.run([cwd / 'csv.exe', *argv], input=data, cwd=cwd, env=env,
                                    check=True, capture_output=True, timeout=15)
            if result.stderr or result.stdout != b'group,amount\n"a\r\nb",4\n"a\nb",2\n':
                raise ValueError('installed CSV reader changed embedded line endings')
        print('PASS streaming CSV from stdin and a file in the installed compiler')
        shutil.copyfile(ROOT / 'examples/csv_to_jsonl.sak', cwd / 'convert.sak')
        converted = cwd / 'converted.jsonl'
        if run('run', 'convert.sak', '--', csv_file, converted) or converted.read_bytes() != (
                b'{"group":"a\\r\\nb","amount":"7"}\n{"group":"a\\nb","amount":"2"}\n'
                b'{"group":"a\\r\\nb","amount":"-3"}\n'):
            raise ValueError('CSV conversion lost text or changed record order')
        print('PASS installed CSV to JSON Lines conversion')
        shutil.copyfile(ROOT / 'examples/csv_totals_db.sak', cwd / 'group.sak')
        totals = cwd / 'итоги.csv'
        if run('run', 'group.sak', '--', csv_file, totals) or totals.read_bytes() != b'group,amount\n"a\r\nb",4\n"a\nb",2\n':
            raise ValueError('installed temporary SQLite aggregation changed group keys or sums')
        print('PASS installed CSV aggregation with temporary SQLite')
        shutil.copytree(ROOT / 'examples/ledger', cwd / 'ledger', ignore=shutil.ignore_patterns('build'))
        if run('run', 'ledger', data=(cwd / 'ledger/events.jsonl').read_bytes()) != (cwd / 'ledger/expected.jsonl').read_bytes():
            raise ValueError('installed ledger replay failed')
        shutil.copytree(ROOT / 'examples/ledger_db', cwd / 'ledger_db', ignore=shutil.ignore_patterns('build'))
        run('build', 'ledger_db', '-o', 'inventory.exe')
        for data in [(cwd / 'ledger/events.jsonl').read_bytes(), b'']:
            result = subprocess.run([cwd / 'inventory.exe', 'inventory.db'], cwd=cwd, env=env,
                                    input=data, capture_output=True, check=True, timeout=30)
            if result.stderr or result.stdout != (cwd / 'ledger/expected.jsonl').read_bytes():
                raise ValueError('installed SQLite program failed across restart')
        print('PASS SQLite inventory, including restart')
        shutil.copyfile(ROOT / 'examples/fetch_json.sak', cwd / 'fetch.sak')
        with serve() as api:
            url = api + '/stock?item=' + quote('чай + кофе')
            if run('run', 'fetch.sak', '--', url, '/item') != '"чай + кофе"\n'.encode():
                raise ValueError('installed HTTP client produced incorrect JSON')
        print('PASS HTTP client on loopback')
        for name in ('inventory_api', 'outbox'):
            shutil.copytree(ROOT / 'examples' / name, cwd / name, ignore=shutil.ignore_patterns('build'))
        archive = cwd / 'delivery.sakpkg'
        run('pack', 'inventory_api', '-o', archive)
        checkout = cwd / 'outbox.sakpkg'
        run('pack', 'outbox', '-o', checkout)
        for name in ('inventory_api', 'ledger_db', 'ledger', 'outbox'):
            shutil.rmtree(cwd / name)
        digest = sha256(archive.read_bytes()).hexdigest()
        report = json.loads(run('inspect', archive, '--json', '--sha256', digest))
        graph = {k: v['dependencies'] for k, v in report['packages'].items()}
        if (report['sha256'] != digest or report['root'] != 'inventory_api' or
                graph != {'inventory_api': ['ledger', 'ledger_db'], 'ledger_db': ['ledger'], 'ledger': []}):
            raise ValueError(report)
        run('unpack', archive, '--sha256', digest, '-o', 'shop')
        for folder in ('shop', 'shop/vendor/ledger_db', 'shop/vendor/ledger'):
            run('test', folder)
        run('pack', 'shop', '-o', 'copy.sakpkg')
        if (cwd / 'copy.sakpkg').read_bytes() != archive.read_bytes():
            raise ValueError('repacked inventory differs from original')
        print('PASS offline inventory transfer, three test suites and exact repack', digest)
        checkout_digest = sha256(checkout.read_bytes()).hexdigest()
        report = json.loads(run('inspect', checkout, '--json', '--sha256', checkout_digest))
        if (report['root'] != 'outbox' or report['packages']['outbox']['version'] != '0.2.0' or
                {k: v['dependencies'] for k, v in report['packages'].items()} !=
                {'outbox': ['ledger', 'ledger_db'], 'ledger_db': ['ledger'], 'ledger': []}):
            raise ValueError(report)
        run('unpack', checkout, '--sha256', checkout_digest, '-o', 'checkout')
        run('test', 'checkout')
        run('pack', 'checkout', '-o', 'outbox-copy.sakpkg')
        if (cwd / 'outbox-copy.sakpkg').read_bytes() != checkout.read_bytes():
            raise ValueError('repacked outbox differs from original')
        run('build', 'checkout', '-o', 'till.exe')
        run('build', 'shop', '-o', 'api.exe')
        run('build', 'fetch.sak', '-o', 'fetch.exe')
        with running(cwd / 'api.exe', 'inventory.db', '0', '1', cwd=cwd) as url:
            result = subprocess.run([cwd / 'fetch.exe', url + '/stock?item=tea', '/stock'], cwd=cwd, env=env,
                                    capture_output=True, check=True, timeout=15)
            if result.stderr or result.stdout != b'5\n':
                raise ValueError('installed HTTP server did not read the CLI snapshot')
        print('PASS Sakust client and server sharing the SQLite ledger with the CLI')

        def till(verb, *args, data=b''):
            r = subprocess.run([cwd / 'till.exe', verb, 'till.db', *args], cwd=cwd, env=env,
                               input=data, capture_output=True, timeout=15, check=True)
            if r.stderr:
                raise ValueError(r.stderr)
            return json.loads(r.stdout)

        sale = {'id': 'from-wheel', 'item': 'tea', 'delta': -2}
        before = datetime.now(timezone.utc).replace(microsecond=0)
        if till('enqueue', data=json.dumps(sale).encode()) != {'added': 1}:
            raise ValueError('checkout did not accept the sale')
        status = till('status')
        queued = datetime.fromisoformat(status['queued_at'])
        if status['next'] != sale['id'] or not before <= queued <= datetime.now(timezone.utc):
            raise ValueError(status)
        empty = {'recorded': 0, 'missing': 0, 'conflict': 0}
        if till('audit', 'inventory.db') != {'pending': dict(empty, missing=1), 'confirmed': empty, 'first_issue': None}:
            raise ValueError('audit lost an unsent sale')
        with running(cwd / 'api.exe', 'inventory.db', '0', '2', cwd=cwd) as url:
            if till('flush', url) != dict(sale, committed=True):
                raise ValueError('missing receipt from the restored server')
            result = subprocess.run([cwd / 'fetch.exe', url + '/stock?item=tea', '/stock'], cwd=cwd, env=env,
                                    capture_output=True, check=True, timeout=15)
            if result.stderr or result.stdout != b'3\n':
                raise ValueError('wrong balance after checkout')
        if till('status') != {'pending': 0, 'confirmed': 1, 'next': None, 'queued_at': None}:
            raise ValueError('receipt not durable')
        if till('audit', 'inventory.db') != {'pending': empty, 'confirmed': dict(empty, recorded=1), 'first_issue': None}:
            raise ValueError('audit lost the confirmed sale')
        print('PASS offline outbox transfer, exact repack, UTC timestamp, delivery and audit', checkout_digest)
        shutil.copyfile(ROOT / 'examples/json_api.sak', cwd / 'json_api.sak')
        run('build', 'json_api.sak', '-o', 'json_api.exe')
        with running(cwd / 'json_api.exe', '0', '2', '2', cwd=cwd) as url:
            overlap(url, '/select?path=/1', '[false,"чай"]', '"чай"', '/health', '{"ok":true}')
        print('PASS installed parallel server during an unfinished upload')
        shutil.copytree(ROOT / 'examples/pcm', cwd / 'pcm', ignore=shutil.ignore_patterns('build'))
        if run('run', '--link-c', 'pcm/peak.c', 'pcm/main.sak', data=b'\x00\x80') != b'32768\n':
            raise ValueError('installed C adapter failed')
        print('PASS', run('--version').decode().strip(), 'isolated install, init, tests, locked project and output')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('wheel', type=Path)
    parser.add_argument('--with-js', action='store_true', help='also build a WebAssembly library with Zig and run Node.js')
    args = parser.parse_args()
    check(args.wheel.resolve(), with_js=args.with_js)
