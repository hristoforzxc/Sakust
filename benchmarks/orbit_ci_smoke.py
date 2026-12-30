"""Run one verified Linux workload, preserving every sample in the artifact."""
from pathlib import Path
import json
import subprocess
import sys

name = sys.argv[1]
assert name in ('roundtrip', 'presence', 'filter_bytes', 'query_bytes', 'views')
cmd = [sys.executable, '-B', '-u', 'benchmarks/' + name + '.py']
report = Path(name + '.json')
extra = ['--timings', 'roundtrip.xz'] if name == 'roundtrip' else []
opts = [] if name == 'roundtrip' else ['--static']
if name in ('filter_bytes', 'query_bytes'):
    opts.extend(['--baseline', 'pre-filter'])
if name == 'presence':
    opts.extend(['--rows', '4194304'])
subprocess.run([*cmd, '--clang', '--rattle', 'rattle-bin', '--rattle-sources', 'upstream',
                *opts, *extra, '--output', report], check=True)
subprocess.run([*cmd, '--verify', report, *extra], check=True)
data = json.loads(report.read_bytes())
assert data['system'] == 'linux' and 'Rattle' in data['builds']
if name == 'views':
    assert all(n in data['builds'] for n in ('Sakust buffer', 'Sakust buffer musl', 'Sakust musl', 'Rust musl', 'C++17 static'))
for key, case in data['cases'].items():
    results = []
    for label, measurements in case['results'].items():
        row = measurements['summary']
        rss = row['median_peak_rss_bytes']
        results.append((row['median_ms'], label, '-' if rss is None else str(int(rss / 1024))))
    print('::notice::', name, key, 'n=' + str(data['runs']), 'ms/KiB',
          ' | '.join(f'{label} {ms}/{rss}' for ms, label, rss in sorted(results)), flush=True)
