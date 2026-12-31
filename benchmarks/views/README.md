# Retaining file slices

[The Sakust program](../../examples/saved_views.sak) reads a regular file in 65,536-byte blocks. It keeps one slice of each block, closes the file, then writes the slices in reverse block order. The first output line contains the input size and the sum of the first and last byte of each block. The remaining output is binary.

| Mode | Maximum bytes kept per block | Purpose |
| --- | ---: | --- |
| `none` | 0 | Cost of reading, counting and checking the input |
| `sparse` | 24 | Short identifiers retained for the life of the program |
| `page` | 4,096 | Medium-sized fragments |
| `dense` | 61,440 | Nearly all of the input remains live |

If a block has more than 256 bytes, its first byte plus one selects the starting offset. Shorter blocks use offset zero. The final slice ends at the end of its block if fewer bytes are available. The program checks the supplied file size, including the last partial block.

## Reproduce

Use Python 3.11 or later, a C/C++ compiler and rustc on x86-64 Linux or Windows. Run from the repository root. The first command demonstrates the format with a small input. It captures stdout as bytes to avoid shell conversions.

```python
from pathlib import Path
import subprocess
import sys
import tempfile

with tempfile.TemporaryDirectory() as tmp:
    path = Path(tmp) / 'data.bin'
    data = bytes(range(256)) * 256 + b'end'
    path.write_bytes(data)
    cmd = [sys.executable, '-m', 'sakust', 'run', 'examples/saved_views.sak',
           '--', path, 'sparse', str(len(data))]
    assert subprocess.check_output(cmd) == b'65539 456\nend' + data[1:25]
```

```sh
python benchmarks/views.py --output views.json
python benchmarks/views.py --verify views.json
python benchmarks/rattle/report.py views.json
```

The default input is 16 MiB plus 29 bytes. Use `--rows 33554461 --cycles 2` for 32 MiB with the same tail and twice as many measurements. The maximum file size is 64 MiB. The generator uses SHAKE128 with the ASCII seed `Sakust retained byte slices v1`. Python independently computes the header and every output byte. The driver checks empty files, short last blocks, missing files, invalid arguments and size mismatches before timing. It hashes the input after each successful run.

## Controls and metrics

* `Sakust` stores ordinary slices. The collector can move short, unpinned slices into smaller allocations. This is an optional optimization. A direct reference to the original block keeps it alive.
* `Sakust keep` compiles the same C with `SK_KEEP_WINDOWS` to disable compaction. Each retained slice keeps its whole block. `Sakust copy` explicitly copies each slice with `copy_bytes` at insertion time.
* [`Sakust buffer`](../../examples/buffered_views.sak) uses the same strategy as the Rust and C++ programs. It reuses one 64 KiB array, appends each selection to a single reserved array and consumes that array with `take_bytes`. The driver checks that the number of heap requests stays bounded as the block count grows. With `--static` on Linux, `Sakust musl` builds the original slice program and `Sakust buffer musl` builds the reusable-buffer program.
* [Rust](scan.rs) and [C++17](scan.cpp) reserve one contiguous vector and copy the selected bytes into it. Both reuse a fixed read buffer. Rust is built with overflow checks both off and on. On Linux, `--clang` adds the Clang build of Sakust. The optional `--rattle rattle-bin --rattle-sources upstream` compiles the same Rust source in Rattle's Rust dialect with `--unproved -O3`.

Two warmups precede each case. Each cycle gives each build two measured launches per possible position. The next launch order in a pair reverses the previous one. Wall time covers process startup, reading a warm file, saving the slices, output to a temporary file and exit. File caching and the volume of output affect the result. CPU time can fall below the system's accounting resolution.

Compare median and p95 time, throughput in input bytes per second, and the median of process memory peaks within one report. Windows reports peak working set and peak commit. Linux reports peak RSS where available. Two separate instrumented runs per Sakust variant must agree on the number of allocation requests, total requested bytes, peak live bytes and zero bytes remaining at exit. These counters exclude stack space, OS caches and allocations internal to system libraries. Use the process measurements for cross-language comparisons.
