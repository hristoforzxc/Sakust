# Streaming byte reductions

The [Sakust program](../../examples/telemetry.sak) reads a binary file in 64 KiB blocks. Each byte is an unsigned reading. It prints the number of bytes read, a tab, and the sum of readings in an inclusive band. A file with bytes `00 40 7f bf ff` and limits 64 and 191 yields `5` and `382`. Empty input yields two zeros.

## Run it

Use Python 3.11 or newer, rustc and a C/C++ toolchain on x86-64 Linux or Windows. Start at the repository root.

```sh
python -c "from pathlib import Path; Path('readings.bin').write_bytes(bytes([0, 64, 127, 191, 255]))"
python -m sakust run examples/telemetry.sak -- readings.bin 64 191
python -m sakust emit-c examples/telemetry.sak -o readings.c
python benchmarks/telemetry.py --output telemetry.json
python benchmarks/telemetry.py --verify telemetry.json
python benchmarks/rattle/report.py telemetry.json
```

For a before/after comparison, pass `--baseline PATH` to the measurement command. Use a checkout or source archive of [47baea2](https://github.com/hristoforzxc/Sakust/commit/47baea2055b51a66cd0c382fe82505ae541ef957). The driver verifies the emitted C for the same Sakust source. On Linux, `--clang` adds a second backend. The [workflow](../../.github/workflows/rattle-program.yml) also passes `--rattle` and `--rattle-sources` with the pinned compiler and library. It builds the [same loop](scan.rs) with rustc and the Rust dialect of Rattle using `--unproved -O3` for Rattle. The comparison does not assess formal verification.

## What the test isolates

* The original expression constructs a mutable byte array, filters it, widens the retained bytes and folds them. The current compiler can combine these steps into one traversal. In `readings.c`, look for the call to `sk_byte_fold` in `sk_fn_8_band_sum`. The ordinary checked suffix handles any iterations beyond the proven safe prefix.
* The three current Sakust builds have the same traversal and input buffer. The default build checks hardware and OS support before entering AVX2 code. `SK_NO_AVX2` limits the helper to SSE2 on x86-64. `SK_FOLD_SCALAR` disables its explicit intrinsics. The C backend can still optimize scalar code.
* [Rust](scan.rs) and [C++17](scan.cpp) include ordinary loops. Rust also has a checked build. [Rust SIMD](simd.rs) and the intrinsic variants in the C++ source supply hand-written controls. On a capable host the driver adds ordinary builds with AVX2 enabled and explicit AVX2 implementations. Enabling an instruction set alone does not guarantee that the compiler uses those instructions.
* The default input has 16 MiB plus 29 bytes. The driver runs three bands, 64–191, 0–255 and 249–255. It checks empty input, endpoints, tails, invalid ranges and malformed arguments before timing. The reference sum comes from a histogram built in Python. At the maximum allowed input of 128 MiB all totals fit in signed 64-bit integers.
* Each case has two warmups followed by a balanced launch schedule. One cycle gives each implementation twice as many runs as there are implementations. Increase `--cycles` to repeat it. Elapsed time includes process launch, file I/O and output. Input verification, compilation and allocation tracing are outside the timed region. The reports include raw observations, build flags, file digests, median, p95 and CPU time. A short process can use less than one tick of CPU accounting time.
* Process memory is peak RSS on Linux and peak working set on Windows. The separate instrumented Sakust builds measure requests, total bytes requested, peak live bytes and bytes left after shutdown. Those counters exclude stack buffers, OS caches and allocations inside system libraries. Compare programs within the same job and keep process memory separate from the allocation counters.
