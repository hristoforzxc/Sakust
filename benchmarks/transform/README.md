# Streaming byte transformations

The [Sakust example](../../examples/byte_transform.sak) reads a file in blocks of at most 65,536 bytes. It writes every transformed byte to standard output in the original order. An empty file yields an empty stream. A later I/O error can leave an already written prefix.

| Mode | Result for unsigned input x |
| --- | --- |
| `lower` | Add 32 to ASCII A through Z. Preserve all other bytes, including UTF-8 continuation bytes. |
| `square` | Integer part of x² / 255 |
| `invert` | 255 − x |
| `negative` | 255 − floor(x² / 255), expressed as two functions in Sakust |

## Reproduce

Use Python 3.11 or later with rustc and a C/C++ toolchain on x86-64 Linux or Windows. Run these commands at the repository root.

```sh
python -c "from pathlib import Path; Path('pixels.bin').write_bytes(bytes(range(256)))"
python -m sakust emit-c examples/byte_transform.sak -o transform.c
python benchmarks/transform.py --output transform.json
python benchmarks/transform.py --verify transform.json
python benchmarks/rattle/report.py transform.json
```

To try the program without a shell text conversion, run this Python snippet at the repository root after creating `pixels.bin`.

```python
from pathlib import Path
import subprocess
import sys

cmd = [sys.executable, '-m', 'sakust', 'run', 'examples/byte_transform.sak', '--', 'pixels.bin', 'negative']
result = subprocess.check_output(cmd)
assert result == bytes(255 - x * x // 255 for x in range(256))
Path('negative.bin').write_bytes(result)
```

* For the previous compiler add `--baseline PATH` to the measurement command. Use a clean checkout or archive of [bcb2a81](https://github.com/hristoforzxc/Sakust/commit/bcb2a81f3e25be7c8b0e3a657458b71f7282bb20). The driver compares both compilers on the **same Sakust source** and verifies the previous emitted C and instrumented C by digest.
* The [Rust program](scan.rs) and [C++17 program](scan.cpp) update one fixed-size buffer in place. Each uses a single loop even for `negative`. Rust is compiled with and without integer overflow checks. On supported CPUs both compilers also get builds targeting AVX2. These variants allow automatic vectorization. They do not force a particular instruction sequence.
* On Linux the [comparison workflow](../../.github/workflows/rattle-program.yml) adds `--clang` and `--rattle rattle-bin --rattle-sources upstream`. It compiles the identical Rust source with the pinned Rattle Rust dialect in `--unproved -O3` mode. This measures execution with proof checking disabled.
* Sakust normally selects AVX2 when the CPU and OS support it. `SK_NO_AVX2` selects at most SSE2 on x86-64. `SK_MAP_SCALAR` disables the explicit map intrinsics. The backend can still vectorize ordinary loops. Inspect the emitted `convert` function for the read ownership check, byte translations and normalized products. The compiler only combines expressions when it can establish the result and all intermediate checks on each of 256 possible byte inputs.

## Reading results

The default `--rows 16777245` means 16 MiB plus a 29-byte tail. The source stream is the SHAKE128 output for the ASCII seed `Sakust byte transforms v1`. An independent Python reference computes the complete binary output. The driver compares every byte and checks the input digest after each successful launch. Before timing it also tests empty input, all byte values, vector and block boundaries, a missing file, incorrect argument counts and an invalid mode.

Each mode starts with two warmups per build. One `--cycles` unit gives each build twice as many measured runs as there are builds. The next round reverses the previous order within each pair. Each build occupies every launch position equally often. Wall time includes process creation, reading a warm file, transformation, writing to a temporary file and exit. Compilation, checking the captured bytes, hashing and heap instrumentation are outside that interval. The OS file cache and storage affect these times. A p95 far above the median deserves a repeat run.

The reports include build flags, source and executable digests, raw observations, median, p95, CPU time and throughput in **bytes per second**. Short runs can fall below one CPU accounting tick. Process memory is peak working set on Windows and peak RSS on Linux, where a missing counter is reported as unavailable. The Sakust-only meter separately counts allocator calls, requested bytes, peak live bytes and bytes remaining after shutdown. It excludes stack buffers, OS caches and system-library allocations. Two independent instrumented runs per case must agree. Compare builds within the same report.
