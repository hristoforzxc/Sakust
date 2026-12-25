"""Execute the actual fenced Sakust programs, with no separate solution copies."""

import argparse
from contextlib import nullcontext
from hashlib import sha256
from http.client import HTTPConnection
from io import BytesIO
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import wave

from course_api import serve
from local_server import overlap, running


ROOT = Path(__file__).resolve().parents[1]
COURSE = ROOT / 'course'
BLOCK = re.compile(r'^```(\S*)\n(.*?)^```[ \t]*$', re.M | re.S)
CASE = re.compile(r'<!-- case: (.+?) -->\s*\Z')
AUDIT = re.compile(r'<!-- audit: (\w+) -->\s*\Z')
RECEIPTS = (b'{"id":"s1","item":"tea","delta":7,"committed":true}\n'
            b'{"id":"s2","item":"coffee","delta":3,"committed":true}\n'
            b'{"id":"s3","item":"tea","delta":-2,"committed":true}\n')


def require(ok, message):
    if not ok:
        raise ValueError(message)


def cli(*args):
    result = subprocess.run([sys.executable, '-X', 'utf8', '-m', 'sakust', *args], cwd=ROOT,
                            stdin=subprocess.DEVNULL, capture_output=True, timeout=120)
    require(result.returncode == 0, f'{args}: {result.stderr.decode(errors="replace")}')
    return result.stdout.replace(b'\r\n', b'\n')


def check(exe, label, want, data=b'', args=(), code=0, error='', env=None):
    run = subprocess.run([exe, *args], input=data, cwd=exe.parent, env=env, capture_output=True, timeout=15)
    require(run.returncode == code and run.stdout == want and
            (error.encode() in run.stderr if error else not run.stderr),
            f'{label}: expected exit {code}, stdout {want!r}, error {error!r}; '
            f'got {run.returncode}, {run.stdout[:500]!r}, {run.stderr[:500]!r}')
    return run.stdout


def chapters():
    pages = sorted(COURSE.glob('[0-9][0-9]-*.md'))
    require(pages and [int(p.name[:2]) for p in pages] == list(range(1, len(pages) + 1)), 'chapter numbering')
    return pages


def examples(page):
    doc = page.read_text(encoding='utf-8')
    blocks = list(BLOCK.finditer(doc))
    count = 0
    for i, block in enumerate(blocks):
        if block[1] != 'sakust':
            continue
        count += 1
        label = f'{page.stem}-{count}'
        require(i + 1 < len(blocks) and blocks[i + 1][1] == 'text', f'{label}: missing expected stdout')
        case = CASE.search(doc[:block.start()])
        options = json.loads(case[1]) if case else {}
        require(set(options) <= {'stdin', 'args', 'code', 'error', 'adapter', 'http', 'server', 'inventory', 'overlap',
                                 'reject', 'inspection', 'library', 'reconcile', 'audit', 'directory', 'csv_file',
                                 'csv_groups', 'batch_rollback', 'fmt', 'env', 'rewrite', 'catalog', 'pin', 'settlement',
                                 'payouts', 'sort_csv', 'latency', 'selection'},
                f'{label}: bad options')
        if 'pin' in options:
            pins = re.findall(r"^\$pin = '([a-f0-9]{64})'$", doc, re.M)
            require('library' in options and pins == [options['pin']], f'{label}: inconsistent SHA-256')
        if 'env' in options:
            require(set(options) == {'env'} and len(options['env']) == 1 and
                    set(options['env']) <= {'SHOP_LABEL', 'SHOP_WORKERS'}, f'{label}: expected one shop setting')
        require(sum(key in options for key in ('http', 'server', 'inventory', 'overlap', 'reconcile', 'audit',
                                               'directory', 'csv_file', 'csv_groups', 'batch_rollback', 'fmt', 'env',
                                               'rewrite', 'catalog', 'settlement', 'payouts', 'sort_csv', 'latency', 'selection')) <= 1,
                f'{label}: multiple peers')
        if 'selection' in options:
            options['files'] = [b[2].encode() for b in blocks if b[1] == 'csv']
            require(len(options['files']) == 2, f'{label}: expected orders and shipping CSV')
            [options['summary']] = [b[2].encode() for b in blocks if b[1] == 'json']
        if 'latency' in options:
            [options['requests']] = [b[2].encode() for b in blocks if b[1] == 'csv']
            [options['summary']] = [b[2].encode() for b in blocks if b[1] == 'json']
        if 'sort_csv' in options:
            options['files'] = [b[2].encode() for b in blocks if b[1] == 'csv']
            require(len(options['files']) == 4, f'{label}: expected paid, bank, sorted bank and issues')
        if 'payouts' in options:
            options['files'] = [b[2].encode() for b in blocks if b[1] == 'csv']
            require(len(options['files']) == 4, f'{label}: expected payments, bank, differences and corrected bank')
        if 'settlement' in options:
            options['files'] = [b[2].encode() for b in blocks if b[1] == 'csv']
            require(len(options['files']) == 2, f'{label}: expected payments and matching report')
        if 'csv_groups' in options:
            data = [b[2].encode() for b in blocks if b[1] == 'csv']
            require(len(data) == 3, f'{label}: expected input, grouped output and overflowing input')
            options['csv_groups'] = data
        if 'csv_file' in options:
            data = [b[2].encode() for b in blocks if b[1] == 'jsonl']
            require(len(data) == 2, f'{label}: expected converted rows and selected IDs')
            options['outputs'] = data
        if 'directory' in options:
            data = [b[2].encode() for b in blocks if b[1] == 'jsonl']
            require(len(data) == 3, f'{label}: expected two input files and one report')
            options['files'] = data
        if 'audit' in options:
            reports = [(tag[1], b[1], b[2].encode()) for b in blocks if (tag := AUDIT.search(doc[:b.start()]))]
            require([(name, kind) for name, kind, _ in reports] == [
                ('before', 'json'), ('full', 'json'), ('restored', 'json'), ('balances', 'jsonl')],
                f'{label}: expected three checkout reports and the recovered balances in order')
            options['audit'] = {name: data for name, _, data in reports}
        if 'inspection' in options:
            published = re.search(r'^sha256 ([0-9a-f]{64})$', doc, re.M)
            require(published, f'{label}: expected a published SHA-256 before inspecting the archive')
            options['expected_digest'] = published[1]
        yield label, block[2], blocks[i + 1][2].encode(), options
    require(count and count == doc.count('```sakust'), f'{page}: missing or malformed example')


def get(url, path, status, expected):
    client = HTTPConnection(url.removeprefix('http://'), timeout=5)
    try:
        client.request('GET', path)
        with client.getresponse() as r:
            data = r.read()
            require(r.status == status and data == expected, f'{path}: got {r.status}, {data[:80]!r}')
    finally:
        client.close()


def audit_lesson(exe, label, want, reports, *, prebuilt=False):
    # Compare the same queue to the same partial ledger before and after
    # acquiring real receipts from a separate, complete ledger.
    root = exe.parent
    till, importer, server = root / 'till.exe', root / 'import.exe', root / 'api.exe'
    if not prebuilt:
        for project, out in [('outbox', till), ('ledger_db', importer), ('inventory_api', server)]:
            cli('build', 'examples/' + project, '-o', out)
    rows = (ROOT / 'examples/ledger/events.jsonl').read_bytes()
    first = rows.splitlines()[0]
    stock = b'{"item":"tea","stock":7}\n'
    conflict = b'{"id":"s1","item":"tea","delta":8}'
    check(till, label, b'{"added":3}\n', rows, ['enqueue', 'q.db'])
    check(importer, label, stock, first, ['partial.db'])
    check(till, label, reports['before'], args=['audit', 'q.db', 'partial.db'])
    check(exe, label, b'', args=['q.db', 'partial.db'])
    with running(server, 'full.db', '0', '3', cwd=root) as url:
        check(till, label, RECEIPTS, args=['flush', 'q.db', url])
    originals = {path: path.read_bytes() for path in (root / 'q.db', root / 'full.db', root / 'partial.db')}
    check(till, label, b'{"pending":0,"confirmed":3,"next":null,"queued_at":null}\n', args=['status', 'q.db'])
    check(till, label, reports['full'], args=['audit', 'q.db', 'full.db'])
    check(till, label, reports['restored'], args=['audit', 'q.db', 'partial.db'], code=3)
    check(till, label, b'', args=['audit', 'q.db', 'absent.db'], code=1, error='ledger open:')
    check(till, label, b'', args=['audit', 'q.db'], code=2, error='usage: outbox')
    require(not (root / 'absent.db').exists(), f'{label}: audit created a missing ledger')
    check(exe, label, want, args=['q.db', 'partial.db'])
    check(exe, label, b'', args=['q.db', 'full.db'])
    check(importer, label, b'{"item":"tea","stock":8}\n', conflict, ['other.db'])
    check(exe, label, want, args=['q.db', 'other.db'])
    check(till, label, b'{"pending":{"recorded":0,"missing":0,"conflict":0},'
          b'"confirmed":{"recorded":0,"missing":2,"conflict":1},'
          b'"first_issue":{"id":"s1","confirmed":true,"state":"conflict"}}\n',
          args=['audit', 'q.db', 'other.db'], code=3)
    check(exe, label, b'', args=['q.db', 'absent.db'], code=1, error='ledger open')
    require(not (root / 'absent.db').exists(), f'{label}: lost created a missing ledger')
    print(f'PASS {label}: three published audit reports, missing IDs, conflict and open failure', flush=True)

    # A late conflict must roll back both the new event and its balance.
    candidate = 'candidate.db'
    check(importer, label, stock, first, [candidate])
    check(importer, label, b'', rows.splitlines()[1] + b'\n' + conflict, [candidate], 1, 'line 2: event id conflict')
    check(till, label, reports['restored'], args=['audit', 'q.db', candidate], code=3)
    check(exe, label, want, args=['q.db', candidate])
    check(importer, label, stock, args=[candidate])
    for _ in range(2):
        check(importer, label, reports['balances'], rows, [candidate])
    check(till, label, reports['full'], args=['audit', 'q.db', candidate])
    check(exe, label, b'', args=['q.db', candidate])
    for path, before in originals.items():
        require(path.read_bytes() == before, f'{label}: changed {path.name} during recovery')
    print(f'PASS {label}: rollback, recovery, replay and three unchanged original databases', flush=True)


def directory_lesson(exe, label, want, mode, files):
    folder = exe.parent / 'inbox'
    folder.mkdir()
    first, second, expected = files
    last = folder / '2.jsonl'
    last.write_bytes(second)
    (folder / '10.jsonl').write_bytes(first)
    (folder / 'archive.jsonl').mkdir()
    (folder / 'note.txt').write_bytes(b'ignore')
    check(exe, label, want, args=['inbox'])
    if mode == 'list':
        check(exe, label, b'', args=['absent'], code=1, error='directory')
        (folder / 'extra').touch()
        check(exe, label, b'', args=['inbox'], code=1, error='entry limit')
        return
    require(mode == 'validate', f'{label}: unknown directory exercise {mode}')
    app = exe.parent / 'jsonl_dir.exe'
    cli('build', 'examples/jsonl_dir.sak', '-o', app)
    report = folder / 'values.ndjson'
    args = ['inbox', 'inbox/values.ndjson', '/value']
    for _ in range(2):
        check(app, label, b'', args=args)
        require(report.read_bytes() == expected, f'{label}: changed output or report fed back into batch')
    last.write_bytes(second + b'{}\n')
    original = {p.name: p.read_bytes() for p in folder.iterdir() if p.is_file()}
    check(exe, label, b'', args=['inbox'], code=1, error='"2.jsonl": line 2: missing value')
    check(app, label, b'', args=args, code=1, error='"2.jsonl": line 2: pointer byte 1: pointer target not found')
    check(app, label, b'', args=['inbox', 'inbox/10.jsonl'], code=2, error='usage:')
    require(original == {p.name: p.read_bytes() for p in folder.iterdir() if p.is_file()},
            f'{label}: inputs, report or temporary files changed after rejection')
    last.write_bytes(second)
    check(app, label, b'', args=args)
    require(report.read_bytes() == expected, f'{label}: wrong report after repair')
    print(f'PASS {label}: directory, replay, late failure, bad target and recovery', flush=True)


def csv_lesson(exe, label, want, options):
    root = exe.parent
    source = root / 'shop.csv'
    source.write_bytes(options['csv_file'].encode())
    check(exe, label, want, args=[source])
    folder = root / 'incoming'
    folder.mkdir()
    rows, selected = folder / 'shop.jsonl', root / 'ids.ndjson'
    expected, ids = options['outputs']
    convert, merge = root / 'convert.exe', root / 'merge.exe'
    cli('build', 'examples/csv_to_jsonl.sak', '-o', convert)
    cli('build', 'examples/jsonl_dir.sak', '-o', merge)
    check(convert, label, b'', args=[source, rows])
    require(rows.read_bytes() == expected, f'{label}: wrong converted rows')
    source.write_bytes(source.read_bytes() + b'009,one\r\n')
    for app, args in [(exe, [source]), (convert, [source, rows])]:
        check(app, label, b'', args=args, code=1, error='record 4: expected 3 fields, got 2')
    require(list(folder.iterdir()) == [rows] and rows.read_bytes() == expected, f'{label}: failed replacement')
    check(merge, label, b'', args=[folder, selected, '/id'])
    require(selected.read_bytes() == ids, f'{label}: lost leading zeros')
    source.write_bytes(options['csv_file'].encode() + b'009,one,\r\n')
    check(exe, label, b'3\n', args=[source])
    check(convert, label, b'', args=[source, rows])
    check(merge, label, b'', args=[folder, selected, '/id'])
    require(selected.read_bytes() == ids + b'"009"\n', f'{label}: missing corrected record')
    print(f'PASS {label}: CSV, JSON Lines, rollback, ID selection and recovery', flush=True)


def run_lesson(exe, label, want, options):
    if 'selection' in options:
        selector = exe.parent / 'select.exe'
        cli('build', 'examples/select_csv.sak', '-o', selector)
        check_selection(selector, options, reader=exe, want=want)
        print(f'PASS {label}: fields, quoted lines, in-place selection, rollback and audit', flush=True)
        return
    if 'latency' in options:
        tool = exe.parent / 'latency.exe'
        cli('build', 'examples/latency_report.sak', '-o', tool)
        summary = check_latency(tool, options)
        check(exe, label, want, summary)
        check(exe, label, b'no samples\n', b'{"ok":0,"p95_ms":null}')
        check(exe, label, b'within budget\n', b'{"ok":1,"p95_ms":200}')
        for bad in (b'{}', b'{"ok":0,"p95_ms":0}', b'{"ok":1,"p95_ms":null}', b'{"ok":2,"p95_ms":"1"}'):
            check(exe, label, b'', bad, code=1, error='invalid summary')
        print(f'PASS {label}: exact ranks, missing data, threshold and rejected reports', flush=True)
        return
    if 'sort_csv' in options:
        sorter = exe.parent / 'sort.exe'
        compare = exe.parent / 'compare.exe'
        cli('build', 'examples/sort_csv.sak', '-o', sorter)
        cli('build', 'examples/reconcile_csv.sak', '-o', compare)
        check_sort_csv(sorter, compare, options, reader=exe, want=want)
        print(f'PASS {label}: stable sort, reconciliation, rollback and overflow preservation', flush=True)
        return
    if 'payouts' in options:
        settle = exe.parent / 'settle.exe'
        compare = exe.parent / 'compare.exe'
        cli('build', 'examples/settle_csv.sak', '-o', settle)
        cli('build', 'examples/reconcile_csv.sak', '-o', compare)
        check_payouts(settle, compare, options, reader=exe, want=want)
        print(f'PASS {label}: split payments, three discrepancies, late rejection and corrected transfer', flush=True)
        return
    if 'settlement' in options:
        tool = exe.parent / 'settle.exe'
        cli('build', 'examples/settle_csv.sak', '-o', tool)
        data, report = options['files']
        summary = check_settlement(tool, data, report, str(options['settlement']))
        check(exe, label, want, summary)
        check(exe, label, b'', summary.replace(b'"net":"', b'"net":"1'), code=1, error='totals disagree')
        check(exe, label, b'', b'{"net":1}', code=1, error='expected money strings')
        print(f'PASS {label}: fees per payment, rollback, exact CSV and inconsistent totals', flush=True)
        return
    if 'catalog' in options:
        rows = cli('search', options['catalog'], '--registry', ROOT / 'registry', '--json')
        check(exe, label, want, rows)
        check(exe, label, want, json.dumps(json.loads(rows)[::-1]).encode())
        check(exe, label, b'', b'[]', code=1, error='release missing')
        check(exe, label, b'', b'{}', code=1, error='expected array')
        check(exe, label, b'', rows.rstrip()[:-1] + b',{}]', code=1, error='bad row')
        print(f'PASS {label}: exact match, reversed order, absent version and late error', flush=True)
        return
    if 'rewrite' in options:
        path = exe.parent / 'sample.bin'
        original = bytes.fromhex(options['rewrite'])
        expected = original.replace(b'\r\n', b'\n')
        path.write_bytes(original)
        check(exe, label, b'', args=[path, str(len(expected) - 1)], code=1, error='output limit exceeded')
        require(path.read_bytes() == original, f'{label}: failed rewrite changed source')
        check(exe, label, want, args=[path, str(len(expected))])
        require(path.read_bytes() == expected, f'{label}: wrong output bytes')
        check(exe, label, b'0\n', args=[path, str(len(expected))])
        require(path.read_bytes() == expected, f'{label}: repeat changed the fixture')
        print(f'PASS {label}: one byte short, exact budget and repeat on binary input', flush=True)
        return
    if 'env' in options:
        name, value = next(iter(options['env'].items()))
        base = {key: text for key, text in os.environ.items() if key.upper() != name}
        check(exe, label, want, env={**base, name: value})
        if name == 'SHOP_LABEL':
            check(exe, label, b'Daily sales\n007: 120\n', env=base)
            check(exe, label, b'007: 120\n', env={**base, name: ''})
        elif name == 'SHOP_WORKERS':
            check(exe, label, b'4\n', env=base)
            for raw, out in [('1', b'1\n'), ('64', b'64\n'), ('+8', b'8\n')]:
                check(exe, label, out, env={**base, name: raw})
            for raw in ('', '65', '0', '-1', '1.5', ' 4', '9223372036854775808'):
                check(exe, label, b'', code=2, error='SHOP_WORKERS: expected 1..64', env={**base, name: raw})
        print(f'PASS {label}: {name} defaults, explicit values and boundaries', flush=True)
        return
    if 'fmt' in options:
        source = (exe.parent / 'main.sak').read_text(encoding='utf-8')
        compact = exe.parent / 'compact.sak'
        original = ''.join(line.strip() for line in source.splitlines()).encode()
        compact.write_bytes(original)
        require(cli('fmt', '--stdout', compact) == source.encode(), f'{label}: wrong formatting preview')
        require(compact.read_bytes() == original, f'{label}: preview wrote to disk')
        check_fmt = [sys.executable, '-X', 'utf8', '-m', 'sakust', 'fmt', '--check', compact]
        result = subprocess.run(check_fmt, capture_output=True, timeout=15)
        require(result.returncode == 1 and result.stdout and not result.stderr and compact.read_bytes() == original,
                f'{label}: check must reject and preserve compact source')
        cli('fmt', compact)
        require(compact.read_bytes() == source.encode(), f'{label}: unexpected file bytes')
        require(not cli('fmt', '--check', compact), f'{label}: second pass differs')
        rebuilt = exe.parent / 'formatted.exe'
        cli('build', compact, '-o', rebuilt)
        for app in (exe, rebuilt):
            check(app, label, want)
        print(f'PASS {label}: preview, check, stable file and unchanged program output', flush=True)
        return
    if 'batch_rollback' in options:
        check(exe, label, want)
        source = (exe.parent / 'main.sak').read_text(encoding='utf-8')
        for old, new, code, output, error in [
            ('defer cancel_pending(db);', '', 70, b'sale 3: SQLite 19\n', 'still inside transaction'),
            ('PRIMARY KEY', 'PRIMARY KEY ON CONFLICT ROLLBACK', 0, want, ''),
        ]:
            require(source.count(old) == 1, f'{label}: expected one occurrence of {old!r}')
            variant = exe.parent / 'variant.sak'
            variant.write_text(source.replace(old, new), encoding='utf-8')
            app = exe.parent / 'variant.exe'
            cli('build', variant, '-o', app)
            check(app, label, output, code=code, error=error)
        print(f'PASS {label}: pending transaction, automatic rollback and corrected retry', flush=True)
        return
    if 'csv_groups' in options:
        check(exe, label, want)
        data, expected, overflow = options['csv_groups']
        app = exe.parent / 'group.exe'
        target = exe.parent / 'totals.csv'
        cli('build', 'examples/csv_totals_db.sak', '-o', app)
        check(app, label, b'', data, ['-', target])
        require(target.read_bytes() == expected, f'{label}: unexpected group order or amount')
        check(app, label, b'', overflow, ['-', target], 1, 'record 3: integer overflow')
        require(target.read_bytes() == expected, f'{label}: overflow replaced the old file')
        check(app, label, b'', args=[target, target])
        require(target.read_bytes() == expected, f'{label}: grouping again changed totals')
        print(f'PASS {label}: grouped CSV, overflow and in-place replay', flush=True)
        return
    if 'csv_file' in options:
        csv_lesson(exe, label, want, options)
        return
    if 'directory' in options:
        directory_lesson(exe, label, want, options['directory'], options['files'])
        return
    if 'audit' in options:
        audit_lesson(exe, label, want, options['audit'])
        return
    if 'inspection' in options:
        name = options['inspection']
        archive = exe.parent / 'delivery.sakpkg'
        cli('pack', ROOT / 'examples' / name, '-o', archive)
        digest = sha256(archive.read_bytes()).hexdigest()
        require(digest == options['expected_digest'], f'{label}: update the published digest, got {digest}')
        report = cli('inspect', archive, '--sha256', digest, '--json')
        check(exe, label, want, report)
        dest = exe.parent / 'received'
        cli('unpack', archive, '-o', dest, '--sha256', digest)
        copy = exe.parent / 'again.sakpkg'
        cli('pack', dest, '-o', copy)
        require(copy.read_bytes() == archive.read_bytes(), f'{label}: repack changed the delivery')
        print(f'PASS {label}: {name} inspect, transfer and exact repack {digest}', flush=True)
        return
    if 'reconcile' in options:
        # Prepare the same two files as the reader: a cash register that has
        # not saved any receipts, and a warehouse that knows only s1.
        till = exe.parent / 'outbox.exe'
        importer = exe.parent / 'ledger_db.exe'
        cli('build', 'examples/outbox', '-o', till)
        cli('build', 'examples/ledger_db', '-o', importer)
        rows = (ROOT / 'examples/ledger/events.jsonl').read_bytes()
        check(till, label, b'{"added":3}\n', rows, ['enqueue', 'queue.db'])
        check(importer, label, b'{"item":"tea","stock":7}\n', rows.splitlines()[0], ['shop.db'])
        check(exe, label, want, args=['queue.db', 'shop.db'])
        check(importer, label, b'{"item":"tea","stock":8}\n', b'{"id":"s1","item":"tea","delta":8}', ['other.db'])
        check(exe, label, b'"s1" conflict\n"s2" missing\n"s3" missing\n', args=['queue.db', 'other.db'])
        check(exe, label, b'', args=['queue.db', 'absent.db'], code=1, error='open')
        require(not (exe.parent / 'absent.db').exists(), f'{label}: audit created a missing ledger')
        print(f'PASS {label}: recorded, missing, conflict and failure to open a ledger', flush=True)
        return
    if 'overlap' in options:
        with running(exe, cwd=exe.parent) as url:
            overlap(url, **options['overlap'])
        require(want == b'http://127.0.0.1:PORT\n', f'{label}: expected a dynamic port')
        return
    if 'server' in options:
        with running(exe, cwd=exe.parent) as url:
            for path, code, text in options['server']:
                get(url, path, code, text.encode())
        require(want == b'http://127.0.0.1:PORT\n', f'{label}: expected a dynamic port')
        return
    if 'inventory' in options:
        server = exe.parent / 'inventory.exe'
        cli('build', 'examples/inventory_api', '-o', server)
        peer = running(server, 'shop.db', '0', str(options['inventory']), cwd=exe.parent)
    else:
        peer = serve() if options.get('http') else nullcontext()
    with peer as api:
        args = ([api] if api else []) + options.get('args', [])
        check(exe, label, want, options.get('stdin', '').encode(), args,
               options.get('code', 0), options.get('error', ''))


def run_chapter(page, base, export):
    for count, (label, source, want, options) in enumerate(examples(page), 1):
        folder = base / label
        folder.mkdir()
        path = folder / 'main.sak'
        if 'library' in options:
            name, version = options['library']
            path = folder / 'consumer'
            cli('init', path)
            if 'pin' in options:
                cli('fetch', f'{name}@{version}', '--sha256', options['pin'], '--registry', ROOT / 'registry',
                    '-o', path / 'vendor' / name)
            else:
                archive = folder / 'library.sakpkg'
                cli('pack', ROOT / 'examples' / name, '-o', archive)
                cli('unpack', archive, '-o', path / 'vendor' / name)
            with (path / 'sakust.toml').open('a', encoding='utf-8', newline='\n') as manifest:
                manifest.write(f'{name} = {{ path = "vendor/{name}", version = "{version}" }}\n')
            (path / 'src/main.sak').write_text(source, encoding='utf-8')
            cli('lock', path)
            cli('test', path / 'vendor' / name)
        else:
            path.write_text(source, encoding='utf-8')
        adapter = ['--link-c', ROOT / options['adapter']] if 'adapter' in options else []
        exe = folder / 'lesson.exe'
        cli('build', path, '-o', exe, *adapter)
        run_lesson(exe, label, want, options)
        if 'func test_' in source:
            cli('test', path, *adapter)
        if 'pin' in options:
            registry = folder / 'team'
            cli('publish', path, '--registry', registry, '--description', 'Приёмка чая')
            [entry] = json.loads(cli('search', 'ЧАЯ', '--json', '--registry', registry))
            copy = folder / 'recovered'
            cli('fetch', 'consumer@0.1.0', '--registry', registry, '--sha256', entry['sha256'], '-o', copy)
            registry.rename(folder / 'disconnected')
            cli('test', copy)
            require(cli('run', copy) == want, f'{label}: published client output changed')
            print(f'PASS {label}: pinned library, publish consumer, fetch and run offline', flush=True)
        for old, new, message in options.get('reject', []):
            require(source.count(old) == 1, f'{label}: expected one occurrence of {old!r}')
            broken = folder / 'broken.sak'
            broken.write_text(source.replace(old, new), encoding='utf-8')
            result = subprocess.run([sys.executable, '-X', 'utf8', '-m', 'sakust', 'check', broken, '--json'],
                                    cwd=ROOT, capture_output=True, timeout=30)
            require(result.returncode == 1 and not result.stderr, f'{label}: {result}')
            report = json.loads(result.stdout)
            require(not report['ok'] and [d['message'] for d in report['diagnostics']] == [message],
                    f'{label}: expected {message!r}, got {report}')
            print(f'PASS {label}: {message}', flush=True)
        if export:
            with (export / (label + '.sak')).open('x', encoding='utf-8', newline='\n') as f:
                f.write(source)
    print(f'PASS {page.stem}: {count}', flush=True)
    return count


def readme(base):
    doc = (ROOT / 'README.md').read_text(encoding='utf-8')
    sources = [b[2] for b in BLOCK.finditer(doc) if b[1] == 'sakust']
    require(sources, 'no README programs')
    for i, code in enumerate(sources):
        if code.startswith('// math.sak'):
            (base / 'math.sak').write_text(code, encoding='utf-8')
            continue
        path = base / 'main.sak'
        if 'func main(' not in code:
            code += '\nfunc main() {}\n'
        path.write_text(code, encoding='utf-8')
        cli('check', path)
        if i == 0:
            require(cli('run', path) == b'tea: 2\ncoffee: 1\n', 'README quick start')
    print(f'PASS README: {len(sources)} blocks')


def check_report_path(exe):
    check(exe, 'POSIX report name', '/in/reports/чай.12.summary.json\n'.encode(),
          args=['posix', '/in/2026/../чай.12.csv'])
    check(exe, 'UNC report name', (r'\\shop\stock\reports\чай.12.summary.json' + '\n').encode(),
          args=['windows', '//shop/stock/2026/../чай.12.csv'])
    check(exe, 'report suffix', b'', args=['windows', 'C:/x.csv/'], code=1, error='expected a .csv filename')


def check_audit_summary(exe, reports):
    for key, status, expected in [
            ('before', 0, b'{"pending":3,"confirmed":0,"issues":0,"first_id":null}\n'),
            ('full', 0, b'{"pending":0,"confirmed":3,"issues":0,"first_id":null}\n'),
            ('restored', 3, b'{"pending":0,"confirmed":3,"issues":2,"first_id":"s2"}\n')]:
        check(exe, 'audit summary ' + key, expected, reports[key], code=status)
    check(exe, 'incomplete summary', b'', reports['restored'].replace(b'"id":', b'"other":'),
          code=1, error='field "id": missing')


def check_rewrite(exe):
    source = exe.parent / 'rewrite.bin'
    data = b'\x00' * 16383 + b'ababa\r\n\xffab'
    source.write_bytes(data)
    args = [source, source, 'aba', 'X']
    check(exe, 'rewrite limit', b'', args=[*args, '16390'], code=1, error='output limit exceeded')
    require(source.read_bytes() == data, 'late error changed the input')
    check(exe, 'rewrite in place', b'1\n', args=[*args, '16391'])
    require(source.read_bytes() == data.replace(b'aba', b'X'), 'split match or final prefix lost')


def check_settlement(exe, data, report, rate):
    target = exe.parent / 'settled.csv'
    target.write_bytes(b'previous')
    check(exe, 'settlement failure', b'', data + b'bad,1.001\n', ['-', target, rate], 1, 'record 6: invalid amount')
    require(target.read_bytes() == b'previous', 'settlement failure lost the previous file')
    summary = b'{"rows":4,"amount":"2.00","fee":"0.01","net":"1.99"}\n'
    target.write_bytes(data)
    actual = check(exe, 'settlement in place', summary, args=[target, target, rate])
    require(target.read_bytes() == report, 'wrong rounding, refund or identifier')
    return actual


def check_selection(selector, options, *, reader=None, want=None, release=None):
    data, projected = options['files']
    source, report, copy = (selector.parent / f for f in ('orders.csv', 'shipping.csv', 'copy.csv'))
    source.write_bytes(data)
    columns = ['sku', 'id', 'qty', 'note']
    summary = check(selector, 'project shipping fields', options['summary'], args=[source, report, *columns])
    require(report.read_bytes() == projected and source.read_bytes() == data, 'wrong projected fields or input changed')
    check(selector, 'reject partial order', b'', data + b'bad\n', ['-', report, *columns], 1,
          'record 5: expected 5 fields, got 1')
    require(report.read_bytes() == projected, 'incomplete order replaced the previous report')
    copy.write_bytes(data)
    check(selector, 'project fields in place', summary, args=[copy, copy, *columns])
    require(copy.read_bytes() == projected, 'in-place projection changed the result')
    if reader:
        check(reader, 'verify selected orders', want, summary, [report])
        for bad in (b'{}', b'{', b'{"rows":3,"columns":"4"}', b'{"rows":-1,"columns":4}', summary + b'\n'):
            check(reader, 'invalid projection summary', b'', bad, [report], 1, 'invalid summary')
        check(reader, 'missing rows', b'', b'{"rows":2,"columns":4}', [report], 1, 'row count mismatch')
        for old, new, error in [(b'sku,id,', b'id,sku,', 'invalid report header'),
                                (b'cocoa,010,1,', b'cocoa,,1,', 'invalid order'),
                                (b'cocoa,010,1,', b'cocoa,010,0,', 'invalid quantity'),
                                (b'cocoa,010,1,', b'cocoa,010,9223372036854775807,', 'unit count overflow')]:
            require(projected.count(old) == 1, f'missing fixture for {error}')
            copy.write_bytes(projected.replace(old, new))
            check(reader, 'reject changed report', b'', summary, [copy], 1, error)
    if release:
        published = selector.parent / 'released.csv'
        args = [source, report, published]
        check(release, 'release verified shipping file', b'{"rows":3,"units":6}\n', args=args)
        require(published.read_bytes() == projected, 'released data changed')
        for bad, error in [(projected.replace(b',007,', b',7,'), 'record 2: id mismatch'),
                           (projected.rsplit(b'cocoa,', 1)[0], 'record 4: missing candidate record'),
                           (projected + b'extra,42,1,\n', 'record 5: extra candidate record')]:
            report.write_bytes(bad)
            check(release, 'reject changed candidate', b'', args=args, code=1, error=error)
            require(published.read_bytes() == projected and source.read_bytes() == data and report.read_bytes() == bad,
                    'rejected release changed previous output or inputs')


def check_latency(exe, options):
    data = options['requests']
    path = exe.parent / 'requests.csv'
    path.write_bytes(data)
    summary = check(exe, 'latency percentiles', options['summary'], args=[path])
    check(exe, 'latency rejected row', b'', data + b'500,60001\n', ['-'], 1, 'record 8: expected ms 0..60000')
    check(exe, 'no successful responses', b'{"requests":1,"ok":0,"p50_ms":null,"p95_ms":null}\n',
          b'status,ms\n500,35')
    require(path.read_bytes() == data, 'latency report changed the input')
    return summary


def check_sort_csv(sorter, compare, options, *, reader=None, want=None):
    paid_raw, bank_raw, bank_sorted, expected_issues = options['files']
    folder = sorter.parent
    paid, bank, report = (folder / f for f in ('paid.csv', 'bank.csv', 'issues.csv'))
    paid.write_bytes(paid_raw)
    bank.write_bytes(bank_raw)
    check(sorter, 'sort paid', b'{"rows":5}\n', args=[paid, paid, 'id'])
    summary = check(sorter, 'sort bank', b'{"rows":7}\n', args=[bank, bank, 'id'])
    require(bank.read_bytes() == bank_sorted, 'wrong stable bank order')
    check(compare, 'reconcile sorted', b'{"matched":2,"missing":1,"unexpected":1,"different":1}\n',
          args=[paid, bank, report], code=3)
    require(report.read_bytes() == expected_issues, 'wrong discrepancies after sorting')
    if reader:
        check(reader, 'read sort summary', want, summary)
        for bad, err in [(b'{}', 'expected numeric rows'), (b'{"rows":-1}', 'expected nonnegative integer rows'),
                         (b'{"rows":"7"}', 'expected numeric rows'), (b'{"rows":7.0}', 'expected nonnegative integer rows')]:
            check(reader, 'reject sort summary', b'', bad, code=1, error=err)
    bank.write_bytes(bank_sorted + b'bad\n')
    check(sorter, 'reject malformed tail', b'', args=[bank, bank, 'id'], code=1, error='record 9: expected 2 fields, got 1')
    require(bank.read_bytes() == bank_sorted + b'bad\n', 'failed sort changed its input')
    dest = folder / 'sorted-copy.csv'
    dest.write_bytes(b'previous')
    check(sorter, 'reject into separate file', b'', bank_sorted + b'bad\n', ['-', dest, 'id'],
          code=1, error='record 9: expected 2 fields, got 1')
    require(dest.read_bytes() == b'previous', 'failed sort replaced previous report')
    swapped = bank_raw.replace(b'a,-0.01\n"007",0.70\na,0.01\n', b'a,0.01\n"007",0.70\na,-0.01\n')
    require(swapped != bank_raw, 'missing overflow-order fixture')
    bank.write_bytes(swapped)
    check(sorter, 'sort preserves swapped order', b'{"rows":7}\n', args=[bank, bank, 'id'])
    check(compare, 'overflow exposes preserved order', b'', args=[paid, bank, report],
          code=1, error='bank record 7: amount overflow')
    require(report.read_bytes() == expected_issues, 'overflow replaced previous discrepancy report')


def check_payouts(settle, compare, options, *, reader=None, want=None):
    source, statement, expected, corrected = options['files']
    folder = compare.parent
    paid, bank, report = (folder / f for f in ('payouts.csv', 'bank.csv', 'issues.csv'))
    check(settle, 'prepare payouts', b'{"rows":4,"amount":"2.80","fee":"0.04","net":"2.76"}\n',
          source, ['-', paid, str(options['payouts'])])
    bank.write_bytes(statement)
    args = [paid, bank, report]
    check(compare, 'discrepancies', b'{"matched":1,"missing":1,"unexpected":1,"different":1}\n', args=args, code=3)
    require(report.read_bytes() == expected, 'wrong ordered payout differences')
    if reader:
        check(reader, 'read discrepancies', want, report.read_bytes())
        check(reader, 'reject unknown status', b'', expected + b'z,,,other\n', code=1, error='unknown status')
    bank.write_bytes(statement + b'007,1\n')
    check(compare, 'unsorted tail', b'', args=args, code=1, error='bank record 6: id out of order')
    require(report.read_bytes() == expected, 'unsorted bank replaced the last good report')
    bank.write_bytes(corrected)
    check(compare, 'corrected bank', b'{"matched":3,"missing":0,"unexpected":0,"different":0}\n', args=args)
    require(report.read_bytes() == b'id,expected,actual,status\n', 'stale payout differences after correction')
    if reader:
        check(reader, 'empty discrepancies', b'0 issues\n', report.read_bytes())


def labs(base):
    programs = set()

    def build(name, *extra):
        programs.add(name)
        exe = base / (Path(name).stem + '.exe')
        cli('build', ROOT / 'examples' / name, '-o', exe, *extra)
        return exe

    def fixture(name):
        return (ROOT / 'examples' / name).read_bytes()

    words = base / 'words.txt'
    words.write_bytes('чай coffee чай'.encode())
    check(build('word_count.sak'), 'tokens', 'чай\t2\ncoffee\t1\n'.encode(), args=[words])
    old = ROOT / 'examples/ledger/expected.jsonl'
    new = ROOT / 'examples/stock/after.jsonl'
    changes = build('stock_diff.sak')
    check(changes, 'task report', fixture('stock/changes.jsonl'), args=[old, new])
    check(changes, 'no changes', b'', args=[new, new])
    check_rewrite(build('replace_file.sak'))
    check(build('latency_report.sak'), 'nearest rank at 20', b'{"requests":20,"ok":20,"p50_ms":0,"p95_ms":0}\n',
          b'status,ms\n' + b'200,0\n' * 19 + b'200,60000')
    [case] = [e[3] for e in examples(COURSE / '47-selection.md') if 'selection' in e[3]]
    check_selection(build('select_csv.sak'), case, release=build('order_release'))
    check(build('settle_csv.sak'), 'full refund', b'{"rows":1,"amount":"-1.20","fee":"-0.02","net":"-1.18"}\n',
          b'id,amount\na,-1.2', ['-', base / 'refund.csv', '125'])
    (base / 'bank.csv').write_bytes(b'id,net\na,-1.10\na,-0.08')
    check(build('reconcile_csv.sak'), 'split refund', b'{"matched":1,"missing":0,"unexpected":0,"different":0}\n',
          args=['refund.csv', 'bank.csv', 'refund-issues.csv'])
    require((base / 'refund-issues.csv').read_bytes() == b'id,expected,actual,status\n', 'unexpected refund issue')
    sorted_csv = base / 'sorted.csv'
    check(build('sort_csv.sak'), 'stable CSV sort', b'{"rows":3}\n',
          b'id,note\r\n"2",x\n"007","a\nb"\n007,c', ['-', sorted_csv, 'id'])
    require(sorted_csv.read_bytes() == b'id,note\n007,"a\nb"\n007,c\n2,x\n', 'wrong sorted CSV')
    check(build('tail_lines.sak'), 'tail', b'b\nc\n', b'a\rb\r\nc', ['2'])
    check(build('csv_totals.sak'), 'CSV', b'group,amount\n"a,b",3\n',
          b'group,amount\r\n"a,b",5\n"a,b",-2')
    converted = base / 'converted.jsonl'
    check(build('csv_to_jsonl.sak'), 'CSV conversion', b'', b'id,note\r\n007,"a\r\nb"', ['-', converted])
    require(converted.read_bytes() == b'{"id":"007","note":"a\\r\\nb"}\n', 'wrong CSV conversion')
    report = base / 'totals.csv'
    check(build('csv_totals_db.sak'), 'CSV groups', b'', b'group,amount\n007,4\n7,1\n007,-2', ['-', report])
    require(report.read_bytes() == b'group,amount\n007,2\n7,1\n', 'wrong paged CSV totals')
    check(build('json_get.sak'), 'pointer', b'1.50\n', b'{"a/b":[1.50]}', ['/a~1b/0'])
    select = build('jsonl_get.sak')
    check(select, 'parallel values', b'13.25\n-2\n8.75\n', fixture('metrics/records.jsonl'), ['3', '/value'])
    check(select, 'first error in order', b'1.00\n', b'{"v":1.00}\n{}\n{', ['2', '/v'], 1, 'line 2: pointer')
    snapshot = build('jsonl_file.sak')
    data, report = base / 'input.jsonl', base / 'report.jsonl'
    data.write_bytes(fixture('metrics/records.jsonl'))
    check(snapshot, 'publish selection', b'', args=[data, report, '/value'])
    require(report.read_bytes() == b'13.25\n-2\n8.75\n', 'wrong snapshot')
    data.write_bytes(b'{"v":1.00}\n{}\n{')
    check(snapshot, 'reject partial file', b'', args=[data, report, '/v'], code=1, error='line 2: pointer')
    require(report.read_bytes() == b'13.25\n-2\n8.75\n', 'partial snapshot replaced old file')
    directory = build('jsonl_dir.sak')
    merged = base / 'merged.ndjson'
    check(directory, 'directory selection', b'', args=[ROOT / 'examples/metrics', merged, '/value'])
    require(merged.read_bytes() == b'13.25\n-2\n8.75\n', 'wrong directory snapshot')
    signal = BytesIO()
    with wave.open(signal, 'wb') as wav:
        wav.setparams((2, 2, 48000, 0, 'NONE', 'PCM'))
        wav.writeframes(b'\x00\x80\xff\x7f' * 3)
    exe = build('wav_info.sak')
    check(exe, 'WAV', b'channels=2 rate=48000 bits=16 frames=3\n', signal.getvalue())
    check(exe, 'short WAV', b'', signal.getvalue()[:-1], code=1, error='incorrect RIFF length')
    check(build('pcm/main.sak', '--link-c', 'examples/pcm/peak.c'), 'C adapter', b'32768\n', b'\x00\x80')
    check(build('metrics'), 'metrics', b'{"group":"east","count":1,"min":-2,"max":-2,"mean":-2}\n'
          b'{"group":"west","count":2,"min":8.75,"max":13.25,"mean":11}\n', fixture('metrics/records.jsonl'))
    ledger = build('ledger')
    rows = fixture('ledger/events.jsonl').rstrip(b'\r\n') + b'\n'
    check(ledger, 'replay', fixture('ledger/expected.jsonl'), rows * 2, ['3'])
    check(ledger, 'publish stock', b'', rows, ['--output', report, '3'])
    check(ledger, 'reject new stock', b'', rows, ['--output', report, '2'], 1, 'line 3:')
    require(report.read_bytes() == fixture('ledger/expected.jsonl'), 'wrong stock snapshot')
    check(ledger, 'conflict', b'', rows + b'{"id":"s1","item":"tea","delta":9}',
          code=1, error='line 5: event id conflict')
    durable = build('ledger_db')
    db = base / 'inventory.db'
    for data in [rows, rows, b'']:
        check(durable, 'persistent inventory', fixture('ledger/expected.jsonl'), data, [db])
    check(durable, 'transaction rollback', b'', b'{"id":"new","item":"tea","delta":1}\n'
          b'{"id":"s1","item":"tea","delta":9}', [db], code=1, error='line 2: event id conflict')
    check(durable, 'after rollback', fixture('ledger/expected.jsonl'), args=[db])
    fetch = build('fetch_json.sak')
    with serve() as api:
        stock = api + '/stock?item=%D1%87%D0%B0%D0%B9%20%2B%20%D0%BA%D0%BE%D1%84%D0%B5'
        check(fetch, 'inventory API', b'5\n', args=[stock, '/stock'])
        check(fetch, 'unknown item', b'', args=[api + '/stock?item=missing'], code=1, error='HTTP 404')
    server = build('inventory_api')
    with running(server, db, '0', '2') as api:
        check(fetch, 'Sakust server after CLI rollback', b'5\n', args=[api + '/stock?item=tea', '/stock'])
        get(api, '/stock?item=coffee', 200, b'{"item":"coffee","stock":3}')
    till = build('outbox')
    [reports] = [e[3]['audit'] for e in examples(COURSE / '32-propagation.md') if 'audit' in e[3]]
    check_audit_summary(build('audit_summary.sak'), reports)
    check_report_path(build('report_path.sak'))
    queue = base / 'queue.db'
    check(till, 'enqueue with replay', b'{"added":3}\n', rows, ['enqueue', queue])
    check(till, 'server committed before local receipt',
          b'{"pending":{"recorded":3,"missing":0,"conflict":0},'
          b'"confirmed":{"recorded":0,"missing":0,"conflict":0},"first_issue":null}\n', args=['audit', queue, db])
    with running(server, base / 'new.db', '0', '4') as api:
        check(till, 'ordered receipts', RECEIPTS, args=['flush', queue, api, '10000', '3'])
        get(api, '/stock?item=tea', 200, b'{"item":"tea","stock":5}')
    check(till, 'confirmed replay', b'{"added":0}\n', rows, ['enqueue', queue])
    check(till, 'offline empty flush', b'', args=['flush', queue, api])
    check(till, 'restarted outbox', b'{"pending":0,"confirmed":3,"next":null,"queued_at":null}\n',
          args=['status', queue])
    wav = base / 'transfer.wav'
    wav.write_bytes(signal.getvalue())
    with running(build('serve_file.sak'), wav) as api:
        get(api, '/file', 200, wav.read_bytes())
    with running(build('json_api.sak'), '0', '2', '2') as api:
        overlap(api, '/select?path=/a~1b/0', '{"a/b":[1.50]}', '1.50', '/health', '{"ok":true}')
    packages = ['series', 'metrics', 'ledger', 'ledger_db', 'inventory_api', 'outbox', 'order_release']
    for package in packages:
        cli('test', 'examples/' + package)
    print(f'PASS {len(programs)} command-line programs, {len(packages)} package suites')


def links(pages):
    index = (COURSE / 'README.md').read_text(encoding='utf-8')
    for page in pages:
        require(f']({page.name})' in index, f'chapter missing from index: {page.name}')
    for page in [ROOT / 'README.md', ROOT / 'benchmarks/README.md', COURSE / 'README.md',
                 *pages, *(ROOT / 'docs').glob('*.md')]:
        doc = page.read_text(encoding='utf-8')
        for target in re.findall(r'\]\(([^)]+)\)', BLOCK.sub('', doc)):
            path = target.split('#')[0]
            if path and '://' not in path:
                require((page.parent / path).exists(), f'{page}: missing {path}')
    print('PASS local documentation links')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--chapter', type=int, help='only run one chapter, e.g. 3')
    parser.add_argument('--export', type=Path, help='copy checked sources into a new directory')
    args = parser.parse_args()
    pages = chapters()
    if args.chapter is not None:
        if not 1 <= args.chapter <= len(pages):
            parser.error('chapter number out of range')
        pages = [pages[args.chapter - 1]]
    else:
        links(pages)
    if args.export:
        args.export.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory(prefix='sakust-course-') as tmp:
        root = Path(tmp)
        total = sum(run_chapter(p, root, args.export) for p in pages)
        if args.chapter is None:
            readme(root)
            labs(root)
        print(f'PASS {len(pages)} chapters, {total} programs (stdout, dynamic ports and HTTP bodies checked)')
