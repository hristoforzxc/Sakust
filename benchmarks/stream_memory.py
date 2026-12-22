"""Instrument runtime allocation sizes on a fixed sliding window; never time the meter."""

import argparse
import hashlib
import json
import platform
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from sakust.compiler import compile_source_file
from sakust.native import compile_c_file


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    source = compile_source_file(ROOT / 'examples/tail_lines.sak').emit_c()
    meter = (ROOT / 'tests/heap_meter.h').read_text(encoding='ascii')
    report = {'platform': platform.platform(), 'python': platform.python_version(),
              'emitted_c_sha256': hashlib.sha256(source.encode()).hexdigest(),
              'meter_sha256': hashlib.sha256(meter.encode()).hexdigest(),
              'window': 3, 'workloads': []}
    with tempfile.TemporaryDirectory() as temp:
        c, exe = Path(temp) / 'tail.c', Path(temp) / 'tail.exe'
        c.write_text('#define HEAP_LIMIT (128 * 1024 * 1024)\n' + meter + '\n' + source,
                     encoding='ascii')
        compile_c_file(c, exe)
        for n in (10000, 100000, 500000):
            data = b'ignored\r\n' * n + 'one\ntwo\r\nёж'.encode()
            row = {'discarded': n, 'input_bytes': len(data), 'peak_bytes': [], 'final_bytes': []}
            for _ in range(5):
                run = subprocess.run([exe, str(report['window'])], input=data,
                                     capture_output=True, check=True, timeout=30)
                match = re.fullmatch(rb'heap peak=(\d+) live=(\d+)\s*', run.stderr)
                if not match or run.stdout != 'one\ntwo\nёж\n'.encode():
                    raise ValueError((run.stdout[:80], run.stderr[:80]))
                row['peak_bytes'].append(int(match[1]))
                row['final_bytes'].append(int(match[2]))
            print(row, flush=True)
            report['workloads'].append(row)
    args.output.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
