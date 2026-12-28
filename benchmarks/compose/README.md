# Building transcripts and binary frames

[Compose](../../examples/compose.sak) reads a file into memory and returns one immutable value. The command writes that value to standard output. Each implementation includes file I/O, validation, formatting and process startup in its elapsed time.

| Mode | Input and output contract |
| --- | --- |
| `numbered` | For each line write its zero-based decimal index, a tab, the original line and LF. |
| `reverse` | Reverse line order. Add `> ` before each line and LF after it. |
| `frames` | Split arbitrary bytes into chunks of up to 32 bytes. Prefix each with its length as a little-endian unsigned 16-bit integer, including the last partial chunk. |

The two text modes require valid UTF-8 without NUL. CR, LF and CRLF each end a line. A trailing terminator creates no extra line. The empty file produces empty output in all modes.

## Run the example

From the repository root with Python 3.11 or later and a C11 compiler, run this Python snippet. Capturing bytes also preserves the binary output on Windows.

```python
from pathlib import Path
import subprocess
import sys
import tempfile

with tempfile.TemporaryDirectory() as tmp:
    path = Path(tmp) / 'chat.txt'
    data = b'one\r\n\ntwo'
    path.write_bytes(data)
    def render(mode):
        cmd = [sys.executable, '-m', 'sakust', 'run', 'examples/compose.sak',
               '--', path, mode, str(len(data))]
        return subprocess.check_output(cmd)
    assert render('numbered') == b'0\tone\n1\t\n2\ttwo\n'
    assert render('reverse') == b'> two\n> \n> one\n'
    assert render('frames') == len(data).to_bytes(2, 'little') + data
```

## Reproduce the comparison

Install rustc and a C++17 compiler on x86-64 Windows or Linux. Use MSVC on Windows. Run the following commands from the repository root.

```sh
python benchmarks/compose.py --output compose.json
python benchmarks/compose.py --verify compose.json
python benchmarks/rattle/report.py compose.json
```

The default and maximum benchmark input is 8 MiB plus 13 bytes. The generator uses SHAKE128 with the seed `Sakust transcript formatting v1` to vary line lengths, scripts and terminators. An independent Python encoder checks every output byte. Preflight checks include invalid UTF-8, NUL, incorrect file sizes, missing files and 31-, 32- and 33-byte inputs.

For a historical comparison, extract the indicated compiler into a new directory. The older compiler repeatedly copies the accumulated prefix, so the driver limits this comparison to 256 KiB. All Sakust builds compile the same current source.

```sh
mkdir ../pre-compose
git archive --format=tar -o ../compose-sources.tar a93253079f4e176d3e341ae40c1a752161a81a8c
tar -xf ../compose-sources.tar -C ../pre-compose
python benchmarks/compose.py --rows 131085 --cycles 2 --baseline ../pre-compose --output compose-small.json
python benchmarks/compose.py --verify compose-small.json
```

## How to read the results

* Sakust computes the final capacity for each loop. The last partial frame is appended after the loop. `Sakust incremental` recompiles the same generated C with `SK_NO_TEXT_LOOPS` and uses incremental growth.
* [Rust](scan.rs) and [C++17](scan.cpp) reserve space before building the output, scan the input directly and avoid per-line allocations. The two rustc builds differ in overflow checks. On Linux, `--clang` adds Sakust compiled by Clang. With `--rattle rattle-bin --rattle-sources upstream`, the pinned Rattle compiler uses the same Rust source in its Rust dialect with `--unproved -O3`.
* Each case starts with two warmup rounds. For N builds each cycle gives each build 2N measured launches in balanced positions. Adjacent rounds run in opposite order. The file cache stays warm. The speed calculation uses input bytes, even though the amount written varies by mode.
* Compare the median and p95 elapsed time, CPU time and median process memory peaks within a single report. Windows supplies peak working set and peak commit. Linux supplies peak RSS when available. Builds and output verification are outside the timer. Two separate instrumented executions of each Sakust build must agree on allocation counts, requested bytes and peak live bytes. These counters exclude stack and OS caches. The driver also checks for zero live bytes at exit.
