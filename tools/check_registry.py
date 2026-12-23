"""Compare a local or published catalog with checked-in sources and a Python report."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
from statistics import mean
import tempfile
import tomllib

from check_course import ROOT, check, cli, require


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
