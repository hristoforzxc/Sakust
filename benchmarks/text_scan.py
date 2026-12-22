"""Measure byte indexing on real input whose size is unknown to the compiler."""

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

from run_benchmarks import PROJECT_ROOT, WORKLOAD_ROOT, _stats, _report_environment
from time import perf_counter


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    source = WORKLOAD_ROOT / "text_scan.sak"
    report = {
        "environment": _report_environment("not used"),
        "source": source.read_text(encoding="utf-8"),
        "pattern": "0123456789abcdef",
        "warmups": 1,
        "runs": 7,
        "results": [],
    }
    with tempfile.TemporaryDirectory() as directory:
        exe = Path(directory) / "scan.exe"
        path = Path(directory) / "input.txt"
        subprocess.run([sys.executable, "-m", "sakust", "build", source, "-o", exe],
                       cwd=PROJECT_ROOT, check=True, timeout=90)
        for length in (65536, 131072, 262144):
            data = report["pattern"].encode("ascii") * (length // 16)
            path.write_bytes(data)
            expected = f"{sum(data)}\n".encode("ascii")
            samples = []
            for i in range(report["warmups"] + report["runs"]):
                start = perf_counter()
                result = subprocess.run([exe, path], capture_output=True, check=True, timeout=60)
                elapsed = (perf_counter() - start) * 1000
                if result.stdout != expected:
                    raise ValueError(f"wrong sum: {result.stdout!r}; expected {expected!r}")
                if i >= report["warmups"]:
                    samples.append(elapsed)
            row = {"bytes": length, "total": sum(data), **_stats(samples)}
            print(row, flush=True)
            report["results"].append(row)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
