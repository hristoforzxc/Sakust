"""Run one verified Linux workload, preserving every sample in the artifact."""
from pathlib import Path
import json
import subprocess
import sys

name = sys.argv[1]
assert name == 'subscribers'
cmd = [sys.executable, '-B', '-u', 'benchmarks/' + name + '.py']
report = Path(name + '.json')
extra = ['--timings', 'subscribers.xz']
opts = ['--static']
subprocess.run([*cmd, '--clang', '--rattle', 'rattle-bin', '--rattle-sources', 'upstream',
                *opts, *extra, '--output', report], check=True)
subprocess.run([*cmd, '--verify', report, *extra], check=True)
data = json.loads(report.read_bytes())
assert data['system'] == 'linux' and 'Rattle' in data['builds']
for key, case in data['cases'].items():
    results = []
    for label, measurements in case['results'].items():
        row = measurements['summary']
        rss = row['median_peak_rss_bytes']
        results.append((row['median_ms'], label, '-' if rss is None else str(int(rss / 1024))))
    for phase in ('single', 'wave'):
        speeds = [(r['latency'][phase]['median_ms'], label, r['latency'][phase]['p99_us']) for label,r in case['results'].items()]
        print('::notice::', key, phase, 'ms / p99 us', ' | '.join(f'{label} {ms}/{p99}' for ms,label,p99 in sorted(speeds)), flush=True)
    print('::notice::', name, key, 'n=' + str(data['runs']), 'ms/KiB',
          ' | '.join(f'{label} {ms}/{rss}' for ms, label, rss in sorted(results)), flush=True)
