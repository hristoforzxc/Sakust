"""Compare a local or published catalog with source packages and Python reference reports."""

import argparse
import csv
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
from statistics import mean
import tempfile
import tomllib

from check_course import ROOT, check, cli, require


def check_order_release(folder, archive, release):
    selector = f"order_release@{release['version']}"
    project = folder / 'warehouse'
    # Restore the exact bytes already checked against the local or public catalog.
    # Remove this disposable registry before building or running its consumer.
    with tempfile.TemporaryDirectory(dir=folder) as temp:
        registry = Path(temp)
        index = {'format': 1, 'releases': [release]}
        (registry / 'index.json').write_text(json.dumps(index), 'utf-8')
        (registry / f"order_release-{release['version']}.sakpkg").write_bytes(archive.read_bytes())
        cli('fetch', selector, '--registry', registry, '--sha256', release['sha256'], '-o', project)

    exe = folder / 'order_release.exe'
    cli('test', project)
    cli('build', project, '-o', exe)
    files = folder / 'Склад 1'
    files.mkdir()
    args = [files / name for name in ('orders.csv', 'candidate.csv', 'released.csv')]
    source, candidate, report = args
    data = ('\ufeffid,buyer,sku,qty,note\r\n"007",Алиса,"чай,зелёный",2,"ящик ""Б"""\r\n'
            '7,Борис,кофе,3,"верхняя\r\nполка"\r\n010,Карина,какао,1,').encode()
    source.write_bytes(data)
    with source.open(encoding='utf-8-sig', newline='') as stream:
        records = list(csv.DictReader(stream, strict=True))
    units = sum(int(record['qty']) for record in records)
    receipt = b'{"rows":%d,"units":%d}\n' % (len(records), units)

    def encode(quoting, newline):
        stream = StringIO(newline='')
        writer = csv.DictWriter(stream, ['sku', 'id', 'qty', 'note'], extrasaction='ignore',
                                quoting=quoting, lineterminator=newline)
        writer.writeheader()
        writer.writerows(records)
        return stream.getvalue().encode()

    good = encode(csv.QUOTE_ALL, '\r\n')
    want = encode(csv.QUOTE_MINIMAL, '\n')
    changed = good.replace(b'"007"', b'"7"')
    require(changed != good and good != want, 'missing ID substitution or noncanonical CSV fixture')
    report.write_bytes(b'previous')
    for body in (good, changed, good):
        candidate.write_bytes(body)
        if body == changed:
            check(exe, 'changed order ID', b'', args=args, code=1, error='record 2: id mismatch')
        else:
            check(exe, 'verified orders', receipt, args=args)
        require(report.read_bytes() == want, 'wrong report or failed release replaced verified orders')
        require(source.read_bytes() == data and candidate.read_bytes() == body and set(files.iterdir()) == set(args),
                'release changed its inputs or left a temporary file')
    print(f'PASS offline {selector} vs Python CSV: {len(records)} orders, {units} units, {len(want)} bytes, '
          f'sha256 {sha256(want).hexdigest()}, ID substitution rejected, rollback and replay')


def verify(folder, remote):
    catalog = ROOT / 'registry'
    options = [] if remote else ['--registry', catalog]
    rows = json.loads(cli('search', '--json', *options))
    index = (catalog / 'index.json').read_bytes()
    require(rows == json.loads(index)['releases'], 'catalog differs from the checked-in release list')
    expected = {f"{row['name']}-{row['version']}.sakpkg" for row in rows}
    require(expected == {p.name for p in catalog.glob('*.sakpkg')}, 'missing or unlisted archives')
    examples = {p.parent.name: tomllib.loads(p.read_text('utf-8'))['package']['version']
                for p in (ROOT / 'examples').glob('*/sakust.toml')}
    require(examples.items() <= {(r['name'], r['version']) for r in rows}, 'unpublished project version')

    for row in rows:
        name, version = row['name'], row['version']
        selector = f'{name}@{version}'
        raw = (catalog / f'{name}-{version}.sakpkg').read_bytes()
        digest = sha256(raw).hexdigest()
        require((row['bytes'], row['sha256']) == (len(raw), digest), f'{selector}: invalid metadata')
        project = folder / selector
        cli('fetch', selector, '--sha256', digest, '-o', project, *options)
        copy = folder / 'copy.sakpkg'
        cli('pack', project, '-o', copy)
        require(copy.read_bytes() == raw, f'{selector}: round trip changed the archive')
        if examples.get(name) == version:
            if name == 'order_release':
                check_order_release(folder, copy, row)
            cli('pack', ROOT / 'examples' / name, '-o', copy)
            require(copy.read_bytes() == raw, f'{selector}: source changed; publish a new version')
        print('PASS', selector, len(raw), 'bytes, exact repack', digest, flush=True)

    # Group i gets -128+i through 127+i exactly once. All intermediate
    # means are integers or half-integers, exact in binary64.
    groups = {f'g{i:02}': list(range(-128 + i, 128 + i)) for i in range(16)}
    records = [dict(group=name, value=values[j]) for j in range(256)
               for name, values in reversed(groups.items())]
    report = [dict(group=name, count=len(xs), min=min(xs), max=max(xs), mean=mean(xs))
              for name, xs in sorted(groups.items())]
    data = b''.join(json.dumps(r).encode() + b'\n' for r in records)
    want = b''.join(json.dumps(r, separators=(',', ':')).encode() + b'\n' for r in report)
    exe = folder / 'summary.exe'
    for project in [ROOT / 'examples/metrics', folder / 'metrics@0.1.0']:
        cli('build', project, '-o', exe)
        check(exe, str(project), want, data)
        check(exe, str(project), b'', data + b'{}\n', code=1, error='line 4097: expected string group')
    print(f'PASS checkout and fetched metrics vs Python: {len(records)} records, {len(groups)} groups, '
          f'{len(want)} bytes, sha256 {sha256(want).hexdigest()}; late error: empty stdout')
    print(f'{len(rows)} archives: {sum(row["bytes"] for row in rows)} bytes; local index: {len(index)} bytes')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--public', action='store_true', help='also fetch the published copies over HTTPS')
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix='sakust-catalog-') as temp:
        verify(Path(temp), args.public)
