# Sakust benchmarks

[Сравнение на русском](../docs/comparison.ru.md) · [Лабораторная работа](../course/16-compiler.md) · [Interactive charts](https://hristoforzxc.github.io/Sakust/comparison.html#measure)

[Revision be492b3](https://github.com/hristoforzxc/Sakust/commit/be492b3509567bb80f443f9f3a2497371a0f5f64) ran [18 workloads on two systems](https://github.com/hristoforzxc/Sakust/actions/runs/52872420157). The [archive](results/README.md) contains 21,632 timed observations from that run. Each report includes the build flags, input and output digests, order of execution and individual samples. Compare programs on the same host and input. For the Linux Rattle runs the workflow compiles its Rust dialect with `--unproved -O3`. These measurements cover specific programs and do not establish a general ranking of languages.

## Compare two builds on shared inputs

Run the commands below from a checkout. The [comparison tool](compare_results.py) verifies the archived reports and uses exact build labels. Each row compares two programs within a single report. The default counts strictly lower medians for elapsed time, peak process memory and both together. A positive margin requires savings above that percentage relative to the second program. Use it to see how much the count depends on small differences. It does not measure statistical significance.

```sh
python benchmarks/compare_results.py "Sakust musl" Rattle --revision be492b3 --details
python benchmarks/compare_results.py Sakust "Rust release" --revision be492b3 --system windows --margin 5
```

On 33 shared Linux inputs, Sakust musl had a lower median time and a lower median peak RSS on 27 against Rattle and 27 against Rust musl, and on 28 against static C++17. Requiring over 5% savings on both measures leaves 21 against Rattle. Rattle was faster on all four retained-slice inputs, binary frame composition and the early-exit zero-byte query. The ordinary Sakust build had a smaller median peak than Rattle on only one of 41 shared inputs. Dynamic and static linking affect both startup and memory accounting.

## Long-lived connections

[Subscribers](subscribers/README.md) keeps 16 or 512 loopback TCP connections open on Windows and Linux. Linux also runs a 2,048-connection case. Each program uses one server thread for both sparse traffic and bursts. Windows uses socket events to narrow the set passed to WSAPoll in Sakust, and WSAPoll alone in Rust and C++17. For 512 subscribers, the median total time on Windows was 428.760 ms for Sakust, 920.771 ms for Rust release and 928.593 ms for C++17. On Linux all implementations use epoll. With 2,048 connections the median peak RSS was 384 KiB for Sakust musl, 458 KiB for Rust musl and 392 KiB for Rattle.

[Binary round trips](roundtrip/README.md) compare single requests, pipelined messages, 256 KiB attachments, 16 active connections and a delayed reader. Compare the mutable-buffer servers first. Sakust channel uses immutable frames with a worker per connection. Sakust framed multiplexes peers on a single thread. For 256 KiB attachments on Linux the medians were 17.200 ms for Sakust, 17.551 ms for Sakust channel and 17.335 ms for Rattle.

The TCP timers exclude connection setup and a checked greeting. Server CPU and peak memory include setup and shutdown. The JSON records percentiles for each run. Pair each JSON with the corresponding XZ artifact to recompute them from individual observations.

## Ordered session snapshots

[Replay 1,048,579 events](presence/README.md) with deletions, reconnects, resets and updates to existing counters. The verifier checks every ID in insertion order along with its byte total. On the scattered input the Linux medians were 4.341 ms for Sakust, 12.299 ms for Rust release and 23.131 ms for C++17.

## Telegram Desktop JSON

[Import three synthetic exports](inbox/README.md#telegram-desktop-json) into SQLite and replay each one after local read marks have changed. All have 30,000 messages. For the 57,534,774-byte file, replay took 75.715 ms on Linux with a median peak RSS of 4,100 KiB. Streaming Rust took 194.832 ms and 4,522 KiB. Rust with the full input in memory took 127.074 ms and 60,464 KiB. This workload excludes network traffic, the user interface and other parts of a messaging client.

## Message archives

[Reproduce Inbox backup, restore and replay](inbox/README.md) on six chats with 30,000 messages in total. Replay took 17.046 ms on Linux and 34.889 ms on Windows, compared with 25.860 and 54.047 ms for the Rust implementation. The two programs use the same SQLite library on each host. This comparison uses the common JSON Lines format.

## Transcripts and binary frames

[Compare complete results](compose/README.md) built from 8 MiB plus 13 bytes. The reverse transcript case on Linux took 18.533 ms with incremental growth and 10.729 ms with preallocation. Rust release took 16.573 ms, C++17 took 15.689 ms and Rattle took 16.077 ms.

## Retained slices

[Retain up to 24 bytes per block](views/README.md) and emit them in reverse block order. With 6,168 bytes retained on Linux, the median peak RSS was 1,584 KiB in the default build, 17,968 KiB with compaction disabled and 1,584 KiB with a reusable array and one reservation.

## Streaming byte transformations

[Compare complete output files](transform/README.md) for ASCII lowercasing, normalized squares, inversion and their composition. The two-stage negative command took 5.854 ms on Linux and 14.036 ms on Windows. With compiler bcb2a81 the same source took 71.181 and 159.106 ms respectively. Allocation counts are measured separately from time and process memory.

## Byte filtering and queries

[Filter and convert bytes in one pass](filter/README.md), or [count matches and stop a query early](query/README.md). The input size is 16 MiB plus 29 bytes. Filters write all selected bytes to a file in input order. Queries report a weighted total over 257 blocks. Both suites compile the same Sakust source with 8a85139 for comparison and include explicit AVX2 controls. On Linux the letters filter took 42.733 ms with 8a85139 and 3.608 ms with be492b3. Counting separators took 83.156 and 1.787 ms respectively.

## Streaming byte reductions

[Run the telemetry comparison](telemetry/README.md) on x86-64 Linux or Windows. It measures the same checked Sakust expression with automatic SIMD, with a scalar implementation and with AVX2 disabled. Rust and C++ controls include both ordinary loops and explicit vector code. The Linux workflow also runs the same Rust-dialect loop with Rattle. Each run checks the entire result against an independent byte histogram.

## Storage, native buffer transfers and incremental updates

[Compare array widths and chat snapshot handoffs](buffers/README.md) with the same inputs, alternating order, separate allocation counters and full output checks. Run `python benchmarks/buffers.py --suite sync --output sync.json` for the native component and `python benchmarks/buffers.py --suite storage --output storage.json` for compact arrays. Run `python benchmarks/buffers.py --suite session --output session.json` to compare reconstructing chat state on each batch with keeping a live session. The [protocol client](../examples/chat_sync/live.py) can exercise the separate worker process. The session benchmark calls both APIs directly from Sakust. Run `python benchmarks/buffers.py --suite host --output host.json` to compare snapshots with a persistent Sakust handle in the same C host. Verify all output bytes, samples and allocation counters with `python benchmarks/buffers.py --verify host.json`.

## Message workloads after 0.3.0

[Linux and Windows reports with checksums](results/README.md) · [Results in Russian](../docs/comparison.ru.md#поиск-и-обработка-сообщений)

Scanning 300,000 short messages took 9.766 ms with GCC and 6.789 ms with Clang on Linux. Rust with memchr took 14.737 ms and Rattle 16.800 ms. Replaying one million binary events after reconnect took 4.506 ms for Sakust musl, 7.119 ms for Rust musl and 7.439 ms for Rattle.

Run `python benchmarks/check_results.py` from the root to check all archived samples. From a trusted Git clone add `--replay` to regenerate each revision's reference data.

## Sakust 0.3.0 on Windows x64

[Raw word counts](sakust-0.3.0-words.json) · [Raw compute samples](sakust-0.3.0-benchmarks.json) · [Russian analysis](../docs/comparison.ru.md#результаты-sakust-030)

The practical test reads a UTF-8 file and prints a count for each word in
first-seen order. Medians in milliseconds include process startup, reading,
counting and output capture. Every measured round uses the same file for
all three commands. The 12 rounds cover all six command orders twice after
three warmups. Each of the 135 invocations must return 0, leave stderr empty,
match the reference output byte for byte and preserve the input. Validation
and compilation take place outside the timer.

| File | Input bytes | Unique words | Sakust | Rust checked | CPython |
|---|---:|---:|---:|---:|---:|
| source | 73,210 | 1,560 | 3.908 | 4.395 | 40.283 |
| repeated | 7,077,888 | 8 | 25.697 | 36.028 | 187.744 |
| distinct | 2,255,560 | 100,000 | 23.028 | 27.235 | 94.269 |

Sakust specializes this counting loop. Rust uses `HashMap` and an ordered
key vector, compiled with `-C opt-level=3 -C overflow-checks=on`. Python
uses `Counter`. The ranges of individual Sakust and Rust times overlap on
all three inputs. Compare on the files and hardware that matter to you.

The five small compute tasks use 11 timed runs after two warmups and three
separate builds per native implementation. Run times include process startup
and the output check. Some constant-input loops fold at compile time.

| Program | Sakust | CPython | Rust release | Rust checked | Sakust build |
|---|---:|---:|---:|---:|---:|
| sum_loop | 20.719 | 6842.666 | 20.756 | 42.742 | 572.417 |
| function_calls | 31.352 | 4611.609 | 20.102 | 19.105 | 955.907 |
| branching | 18.918 | 4761.867 | 33.706 | 42.912 | 685.245 |
| array_sum | 26.251 | 111.534 | 22.655 | 23.089 | 557.310 |
| string_bytes | 22.179 | 673.062 | 19.485 | 20.712 | 700.886 |

```bash
python benchmarks/verify.py
python benchmarks/word_count_three.py --warmups 3 --runs 12 --output words-local.json
python benchmarks/word_count_three.py --verify words-local.json
python benchmarks/run_benchmarks.py --runs 11 --warmups 2 --build-runs 3 --output compute-local.json
```

The historical ten-language and compute tables below use their own reports
from Sakust 0.2.0. The two new series use MSVC 14.44, rustc 1.100.1 and
CPython 3.12.7 on the same Windows 10 x64 machine.

## Language server latency

```bash
python benchmarks/lsp_latency.py
python benchmarks/lsp_latency.py --modules 96 --output lsp-local.json
python benchmarks/lsp_latency.py --baseline ../sakust-before --modules 96 --output lsp-paired.json
```

The default run checks each scenario once. The client starts a fresh
`python -B -m sakust lsp` process for each scenario and keeps it alive
throughout the series. It sends framed JSON-RPC over stdio. No IDE or C
compiler is required. There are no latency pass/fail thresholds.

- Edit `order_release` and `inventory_api` in memory. Check the URI, version
  and empty diagnostics for each edit.
- Generate a temporary package with 32 direct imports by default, eight
  functions per module and one shared dependency. Measure edits, a type
  error after an emoji, recovery and local and qualified completion. After
  timing, rename an imported function on disk while preserving size and
  modification time. Check the watched-file error and its retraction.
- Query hover after 16,384 supplementary characters and navigate into an
  unopened module with 4,096 comment lines. Check definition and reference
  locations in UTF-16 code units. This stresses long lines and large files.

`--output` records two warmups followed by nine measured iterations. The
JSON contains raw milliseconds, medians, source hashes and a single separate
opening time per scenario. The timer starts before writing the prepared
request and stops when the decoded reply arrives. Startup, initialization,
request construction and response checks are outside the timer. Navigation
medians describe repeated requests to an unchanged document.

`--baseline` runs a second checkout with the same Python executable. Both
servers receive the same documents, and the order alternates each iteration.
Use checkouts with compatible LSP behavior. The examples always come from
the checkout containing this script.

## Repeated native builds and tests

```bash
python benchmarks/build_cache.py
python benchmarks/build_cache.py --output build-cache-local.json
python benchmarks/build_cache.py --verify build-cache-local.json
```

The default check uses a fresh private directory. It runs `word_count` on
80,000 words, `latency_report` on 20,000 requests and `order_release` on
5,000 orders. It checks exit status, both output streams, the published CSV,
input bytes and cache entries. The test suite runs in separate processes.

`--output` measures seven pairs after one warmup pair, alternating which
command runs first. Each sample starts a new Python CLI in the same checkout.
The baseline omits `--cache-dir`. The repeat uses an already built executable.
`build` includes writing the output, with a separate untimed execution to
check it. `run` and `test` include all child processes. Setup, validation and
cache inspection are outside the timer.

A separate series edits one digit in a temporary copy of the imported
`order_release/src/lib.sak`, preserving byte count and modification time.
Each edit changes the expected total and requires a new native executable.
The script records the uncached run, first cached build after the edit and
subsequent hit separately. It leaves the examples untouched. `--verify`
checks the local sources, fixtures, expected totals and timing summaries
against the JSON without invoking a compiler.

## CSV column selection

```bash
python benchmarks/select_csv.py
python benchmarks/select_csv.py --output select-csv-local.json
python benchmarks/verify.py
```

[select_csv](../examples/select_csv.sak) looks up column positions once. For
each row, `array_map(indices, i => fields[i])` reads from the current
record. The [driver](select_csv.py) builds a second Sakust program by
replacing just this expression with a loop that reserves the same space
and pushes the chosen fields into a new array. The [Python peer](select_csv_peer.py)
uses `csv.reader`, `itemgetter` and `csv.writer`. All three stream the input
and write a temporary file next to the destination. They replace the destination
only after reading the full input. The Python peer covers the measured data.
Only the Sakust CLI enforces the separate 65,536-byte limits on input and output
records.

The narrow projection selects `note`, `id` and `точка,код` in that order. The
wide projection reverses all eight columns of the same 4,426,528-byte input.
A generator constructs the expected bytes directly from the row number.
The inputs include a UTF-8 BOM, leading zeros, empty fields, doubled quotes
and embedded CRLF pairs. After each run the driver verifies the exact output,
JSON summary, input bytes and absence of temporary files. A separate test
appends a two-field row and requires exit code 1, the logical record number,
empty stdout and an unchanged previous report.

| Rows | Selected | Output bytes | Sakust lambda | Sakust loop | CPython 3.12.7 | Peak bytes in each Sakust build |
|---:|---:|---:|---:|---:|---:|---:|
| 257 | 3 | 10,573 | 4.766 ms | 4.678 ms | 47.507 ms | 187,447 |
| 65,536 | 3 | 2,699,286 | 106.757 ms | 103.925 ms | 163.539 ms | 524,842 |
| 65,536 | 8 | 4,098,844 | 139.663 ms | 135.265 ms | 192.398 ms | 525,063 |

[Medians of nine runs](select-csv-2026-12-26.json) after two warmups per command
in rotating order on Windows 10 x64, Ryzen 5 5600X, MSVC 14.44.35207. Timing
includes process startup, I/O and file replacement. It excludes building,
generating inputs and verifying the result. The two Sakust ranges overlap on
all three workloads. On eight columns the loop ranged from 131.385 to 316.671 ms,
including the slowest sample, and the lambda ranged from 129.377 to 160.940 ms.
Separate builds measured requested heap bytes in generated C under a 2 MiB
limit. All ended with zero live bytes on success and late rejection. The meter
excludes stacks, library internals and OS caches. [CLI tests](../tests/test_select_csv.py).

## HTTP latency

```bash
python benchmarks/latency.py
python benchmarks/latency.py --output latency-local.json
python benchmarks/verify.py
```

The [driver](latency.py) runs [Sakust array operations](../examples/latency_report.sak),
a generated single-loop variant of the same batch function and a
[streaming Python histogram](latency_peer.py). Each reads CSV, validates
every row, counts HTTP 2xx responses and computes nearest-rank p50 and p95.
An independent full sort checks the exact JSON. A final `500,60001` must
fail with the correct record number and empty stdout even though it is a
non-2xx response. The Python peer covers these fixtures; the CLI also
limits record bytes and accepts only signed decimal integers.

| Requests | Sakust arrays | Sakust loop | CPython 3.12.7 | C heap peak, arrays / loop |
|---:|---:|---:|---:|---:|
| 257 | 4.511 ms | 4.965 ms | 55.372 ms | 524,490 / 524,490 bytes |
| 262,147 | 87.654 ms | 77.851 ms | 200.512 ms | 970,249 / 969,494 bytes |

[Nine samples](latency-2026-12-26.json) per command after two warmups, rotating
the order, Windows 10 x64, Ryzen 5 5600X, MSVC 14.44.35207. Medians include
startup and I/O. On the larger input the single loop avoided intermediate
arrays and finished 9.803 ms sooner by median. Separate metered builds
reported zero live bytes on both success and late rejection. Counts exclude
stacks, libraries and OS caches. [Lesson](../course/45-arrays.md).

## Stable CSV sorting

```bash
python benchmarks/sort_csv.py
python benchmarks/sort_csv.py --output sort-csv-local.json
python benchmarks/verify.py
```

Compares three stable UTF-8 sorts over 65,536 records (1,870,182 bytes) with
quoted Cyrillic keys and a multiline note every 17th row:
[Sakust](../examples/sort_csv.sak) using a temporary SQLite `WITHOUT ROWID`
table, a [Python sqlite3 peer](sort_csv_peer.py) using the same schema and page
query, and Python in-memory `sorted()`. Every run checks byte-for-byte parity
with an independent bucket oracle and verifies rollback on a malformed record at
line 65,538.

| Workload | Distinct keys | Sakust (SQLite) | Python (SQLite) | Python (in memory) | Sakust heap peak |
|---|---:|---:|---:|---:|---:|
| repeated | 128 | 210.254 ms | 367.249 ms | 160.788 ms | 530,604 bytes |
| distinct | 65,536 | 379.622 ms | 551.161 ms | 153.722 ms | 530,573 bytes |

[Medians of nine runs](sort-csv-2026-12-24.json) after two warmups in rotating
order on Windows 10 x64, Ryzen 5 5600X, MSVC 14.44.35207, CPython 3.12.7
(linked SQLite `3.43.2` for Sakust vs `3.45.3` for Python). On the same external
SQLite design Sakust is faster on both workloads, while Python in-memory sorting
is faster on this 1.87 MB file because it skips B-tree writes and row encoding.
The emitted-C heap meter peaked at 530,604 / 530,573 bytes on success and
525,034 bytes on late rejection, all ending with `live=0`. SQLite's own cache,
stacks and OS file cache are outside that meter.
[Walkthrough](../course/44-sort-csv.md) · [Tests](../tests/test_csv_sort.py).

## Ordered payout reconciliation

```bash
python benchmarks/reconcile.py
python benchmarks/reconcile.py --output reconcile-local.json
python benchmarks/verify.py
```

Both [Sakust](../examples/reconcile_csv.sak) and [Python](reconcile_peer.py)
read two ordered CSV files, check settlement arithmetic and group adjacent
IDs. They publish the same discrepancy report and counts. The [generator](reconcile.py)
writes known outcomes directly. Appending one out-of-order key must preserve
the old report and produce no stdout. The Python peer uses `groupby` and
`Decimal` on these fixtures; the Sakust command also limits input record bytes.

| Distinct IDs | Settlement rows | Bank rows | Sakust | Python 3.12.7 | Sakust heap peak |
|---:|---:|---:|---:|---:|---:|
| 512 | 896 | 768 | 5.251 ms | 50.130 ms | 416,136 bytes |
| 65,536 | 114,688 | 98,304 | 140.526 ms | 663.364 ms | 524,919 bytes |
| 1 | 1 | 131,072 | 34.823 ms | 184.348 ms | 524,732 bytes |

[Medians of ten runs](reconcile-2026-12-24.json) with two warmups and alternating
order on Windows 10 x64, Ryzen 5 5600X, MSVC 14.44.35207. Includes process startup
and file publication; excludes sorting. A separate build meters requests from
the generated C, excluding stacks, library internals and OS caches. All three
workloads ended with zero live bytes on both acceptance and late rejection.
[Exercise](../course/43-reconcile.md) · [Dictionary oracle](../tests/test_reconcile.py).

## Payment fees

```bash
python benchmarks/settle.py
python benchmarks/settle.py --output settle-local.json
python benchmarks/verify.py
```

The [harness](settle.py) checks every CSV byte and the JSON summary for
[settle_csv](../examples/settle_csv.sak) and a [Python Decimal peer](settle_peer.py).
At 125 basis points the fee in cents is the amount in cents divided by 80.
An independent integer calculation uses the remainder to round ties to even.
The workloads include duplicate IDs, a quoted comma, negative amounts and
both tie directions. Appending a third fractional digit to a final payment
must preserve the previous report. Python covers these fixtures; the Sakust
CLI also enforces separate byte limits for input and output records.

| Payments | Sakust | Python 3.12.7 | Sakust heap peak |
|---:|---:|---:|---:|
| 512 | 5.419 ms | 46.740 ms | 524,665 bytes |
| 65,536 | 111.730 ms | 264.885 ms | 524,876 bytes |

[Ten samples](settle-2026-12-24.json) per command after two warmups, alternating
order on Windows 10 x64, Ryzen 5 5600X, MSVC 14.44.35207. Medians include
process startup, file I/O and publication. A separate build meters allocations
requested by the emitted C under a 2 MiB limit. Both successful and rejected
batches ended with zero live bytes. This excludes stacks, library internals
and the OS file cache. [Lesson and expected totals](../course/42-money.md).

## Binary file replacement

```bash
python benchmarks/rewrite_file.py
python benchmarks/rewrite_ab.py --output rewrite-ab-local.json
python benchmarks/verify.py
```

The [memory check](rewrite_file.py) builds [replace_file](../examples/replace_file.sak)
with the test allocator and a 2 MiB budget. It checks the count, exit status,
output bytes, preservation of the old destination one byte below the required
limit, and zero live allocations on both exits. Stacks, library internals and
the operating system's file cache are outside this measurement.

The [comparison](rewrite_ab.py) changes the `feed` loop in memory for the
scalar baseline. With no prefix pending, the current version skips to the next
possible first byte with `memchr`. The [Python peer](rewrite_peer.py) reads
the entire file, counts matches, checks the size, calls `bytes.replace` and
publishes through a sibling temporary file. Each command starts a new process.
The harness rotates the order, warms up three times, then times twelve runs
per implementation. It verifies each output after stopping the clock.

| Input bytes | Replacements | Scalar Sakust | Current Sakust | Python | Current peak bytes |
|---:|---:|---:|---:|---:|---:|
| 1,048,578 | 32 | 8.551 ms | 6.620 ms | 45.505 ms | 525,877 |
| 8,388,610 | 256 | 30.527 ms | 19.627 ms | 65.097 ms | 525,877 |
| 1,048,576 | 209,715 | 23.026 ms | 22.343 ms | 46.078 ms | 525,797 |

Medians on Windows 10 x64, Ryzen 5 5600X, MSVC 14.44.35207, CPython 3.12.7.
Each `猫` in the first two cases straddles a 16 KiB boundary. The dense case
replaces `aba` in repeated `ababa`; the small difference between the two Sakust
medians falls within the run-to-run variation. [Samples and digests](rewrite-skip-2026-12-23.json).
The [initial series](rewrite-file-2026-12-23.json) from `05c0719` had large
outliers. Use the same-session comparison above to assess the loop change.

## Stock snapshots

```bash
python benchmarks/stock_diff.py --output stock-local.json
python benchmarks/stock_memory.py
python benchmarks/verify.py
```

The [timing harness](stock_diff.py) builds two variants of [stock_diff](../examples/stock_diff.sak).
They use the same parser, per-record cancellation checks and output path. The serial
variant loads the current snapshot first, then the previous one. The task version
starts loading the previous snapshot on its own thread before loading the current
one. A [Python implementation](stock_peer.py) covers these valid LF inputs. Each
launch includes process startup, both reads and captured stdout. The harness checks
every output byte outside the timer, rotating the first implementation each round.
Two warmups precede nine samples per program and input size.

| Rows per file | Changes | Serial Sakust | Sakust with task | Python 3.12.7 |
|---:|---:|---:|---:|---:|
| 16 | 3 | 3.658 ms | 3.493 ms | 32.751 ms |
| 32,768 | 6,144 | 112.168 ms | 64.492 ms | 175.369 ms |

Medians on Windows x64, Ryzen 5 5600X, MSVC 14.44.35207. The two small Sakust
series overlap. The larger run took 1.74 times as long in the serial version.
The Python peer uses a different parser and starts a fresh interpreter each time.
[Raw samples, corpus and C hashes](stock-diff-2026-12-23.json).

The separate [allocation check](stock_memory.py) serializes the test meter's
updates across threads. Each file holds 128 rows of 65,536 bytes plus LF. The
two threads share a 2 MiB budget for allocations requested by the generated C.
Success and errors in either file must leave zero live bytes, with normal GC and
collection at every safe point. Stack reservations, library internals and RSS are
outside the meter. More distinct keys require more storage in the two maps.

## CSV totals: repeated and distinct groups

Run `python benchmarks/csv_memory.py` from the project root with the native
toolchain. The harness feeds 64 distinct groups with 65,536 padding spaces
each, then 20,000 or 500,000 updates to one group. It checks every output
byte from stdin and file runs, the 2 MiB live allocation budget and a zero
final balance. It repeats both cases with collection at every safe point.
The last experiment feeds 8,193 distinct names totaling 2,138,373 bytes.
The map must exhaust the budget before printing (exit 70). `csv_totals_db`
must publish the exact result (exit 0). This part needs native SQLite with
UPSERT support. The meter excludes SQLite's cache and any temporary files.
These are allocation requests inside the generated program. RSS, stack,
library internals and elapsed time are outside the experiment.
[Results and Python compatibility](../docs/comparison.ru.md#потоковый-csv).

## CSV to SQLite: cost of preparing the same UPSERT per row

```bash
python benchmarks/csv_sqlite.py --output csv-local.json
python benchmarks/verify.py
```

The first command builds two native variants from the same `csv_totals_db.sak`
and runs a Python peer with the default SQLite statement cache. Each reads
65,536 valid ASCII sales, uses one transaction, fetches 32 groups per query
and replaces a pre-existing file. We rotate launch order for two warmup and
nine measured rounds per corpus. Each sample includes process startup through
exit. The harness sets up the files and checks all output bytes outside the
timer. Separate instrumented builds count explicit `sqlite3_prepare_v2` calls
and verify the same output on each input. The timed C embeds logical module
paths in assertion messages so its hash survives checkout relocation.
The Python peer only covers this input format. The SQLite versions
in the two runtimes can differ. The second command checks the [published
samples](csv-sqlite-2026-12-23.json), the [repeat after the file registry change](csv-sqlite-task-2026-12-23.json),
the [repeat after extending std.utf8](csv-sqlite-utf8-2026-12-25.json), source files, generated C and corpora.
The last run measures the same two variants with the updated standard library. Both
still prepare 65,556 vs 21 statements for repeated keys and 67,588 vs 2,053 for
distinct keys. Elapsed times from different runs reflect host load as well as code changes.
[Medians and limitations](../docs/comparison.ru.md#время-импорта-csv-в-sqlite).

## Word count: ten implementations

Each program reads the same file, validates UTF-8, rejects NUL, counts exact
case-sensitive tokens and prints `token<TAB>decimal frequency<LF>` in order of
first appearance. Separators are ASCII space and bytes 9 through 13. Vertical
tab separates tokens; nonbreaking space does not. The harness computes an
independent reference with a byte regex. It checks the entire stdout byte
sequence and exit code after every warmup and timed process. Timing includes
launch, file I/O, validation by the program, counting, formatting and capture;
comparison by the harness is outside this timer. Each run is a fresh process,
including JVM/JavaScript/.NET startup. Warmups warm the OS caches, not a
persistent VM. Rotation changes the starting implementation in each round.

**Median milliseconds**, 8 samples after 2 warmups, Windows x64, 12 logical CPUs.
[Raw measurements, source digests and versions](words-release-2026-12-23.json).

| Implementation | source | repeated | distinct |
|---|---:|---:|---:|
| Sakust 0.2.0 | 4.033 | 25.514 | 22.636 |
| Python 3.12.7 | 31.208 | 166.224 | 82.309 |
| Rust 1.100.1, checked | 4.316 | 34.642 | 26.925 |
| C (MSVC) | 3.477 | 16.549 | 27.240 |
| C++20 (MSVC) | 3.648 | 34.222 | 38.670 |
| C# (Framework csc) | 19.811 | 175.675 | 56.133 |
| Go 1.27.5 | 5.756 | 76.190 | 44.853 |
| JavaScript (Node 22) | 38.676 | 143.303 | 120.561 |
| TypeScript (Bun 1.4.4) | 20.589 | 137.371 | 79.291 |
| Java 25 | 57.129 | 162.601 | 123.954 |

`source` is a frozen [snapshot](source.txt) of three test modules joined with
LF (73,210 bytes, 1,560 distinct tokens). `repeated` exercises updates on 8 keys
in 7,077,888 bytes. `distinct` emits 100,000 rows from 2,255,560 bytes. The
last Sakust series ranged from 21.580 to 32.842 ms. See [word_count.py](word_count.py)
for the exact generators and [words/](words/) for the peer programs. C uses a
custom hash table and platform UTF-8 validation; Rust uses its standard map.
Sakust fuses one common counter loop. These are choices of implementation;
the table cannot isolate type system, VM or language overhead.

From the project root, with the corresponding compilers on PATH:

```powershell
py -3.12 benchmarks/word_count.py --runs 8 --warmups 2 --output benchmarks/local-words.json
py -3.12 benchmarks/stream_memory.py --output benchmarks/local-memory.json
py -3.12 benchmarks/text_scan.py --output benchmarks/local-scan.json
py -3.12 benchmarks/profile_words.py --output benchmarks/local-phases.json
py -3.12 benchmarks/verify.py
```

The ten-way run needs Windows, MSVC, .NET Framework csc, Rust, Go, Node,
Bun and a JDK. `--go` and `--bun` accept executable paths. Check the participant
list: the runner omits optional tools it cannot find. The Windows phase profiler
instruments temporary C, prints the table twice and verifies both copies; its
operation replays are separate experiments, not summands of the end-to-end time.
`verify.py` checks the committed reports without running the peer compilers.
It recomputes statistics (allowing 0.001 ms for rounding), corpus and reference
hashes, the release input source hashes and the memory harness fingerprints.
It cannot reconstruct historical binaries or prove historical wall times.

## Compute workloads

[Raw release report](sakust-0.2.0-release-2026-12-23.json) · [Workloads](workloads/).
Reported values below are medians in ms. The last column is the Sakust build
time, measured twice, separate from 8 executions after 2 warmups.

| Program | Sakust | CPython | Rust release | Rust checked | Sakust build |
|---|---:|---:|---:|---:|---:|
| sum_loop | 15.329 | 5079.633 | 15.363 | 36.963 | 470.630 |
| function_calls | 27.045 | 3100.434 | 15.141 | 14.892 | 459.427 |
| branching | 15.015 | 3522.594 | 26.974 | 31.638 | 468.519 |
| array_sum | 17.521 | 68.150 | 17.319 | 17.326 | 487.058 |
| string_bytes | 18.514 | 460.088 | 15.361 | 15.204 | 479.222 |

`sum_loop` and `branching` have constant inputs. Sakust recognizes these
specific loops and folds their results; other compilers can also simplify
them. The release series allows Rust to inline `increment`, unlike earlier
experiments with `#[inline(never)]`. Compare launch-to-exit costs here, not
instructions per loop iteration. Python's array example uses `list(range())`
and `sum`; Rust uses `Vec` and `iter().sum()`; Sakust reserves then appends.
This suite measures two different costs:

- **runtime** — wall-clock time of an already-built program, including process
  startup and output validation;
- **build** — wall-clock time to compile the source into an executable. Python
  has no comparable native build step, so its build value is `n/a`.

The workloads are deliberately deterministic: integer accumulation, function
calls, integer branching, a heap-backed integer collection, and scanning UTF-8
string bytes. Every implementation must produce the same exact output before
its timing samples are accepted.

## Run

From `Sakust`:

```powershell
py -3.12 .\benchmarks\run_benchmarks.py --runs 8 --warmups 2 --build-runs 2 --output .\benchmarks\results.json
```

For a fast focused run:

```powershell
py -3.12 .\benchmarks\run_benchmarks.py `
    --workload sum_loop `
    --runs 3 `
    --warmups 1 `
    --build-runs 1
```

The runner finds a stable `rustc.exe` directly under `%USERPROFILE%\.rustup`
before trying PATH. This avoids accidentally selecting a broken rustup default
toolchain. It records the selected compiler version, CPU, OS, sample counts,
medians, standard deviations, raw sample times, executable sizes, and all
workload results in the optional JSON report. Runtime samples are interleaved
in rotating implementation order so one implementation is not always measured
after the same neighboring process.

## Interpretation

Use the median rather than the fastest sample. Runtime and build speed are
different dimensions, and executable size is reported separately. `Rust release`
uses `-C overflow-checks=off`; `Rust checked` uses `-C overflow-checks=on`.
Reports with the raw-sample fields use schema 2. A claim that Sakust is faster
than another language is valid only for the measured workload, compiler
settings, arithmetic mode, and machine recorded in the report.

## Workload parity criteria

A workload is eligible for cross-language timing only when all of these checks
hold:

1. Sakust, Python, and Rust have checked-in implementations of the same
   deterministic input and algorithm, with any language-specific differences
   (such as checked versus unchecked Rust arithmetic) stated in the report or
   implementation name.
2. Compare the same input values and observable semantics. For `string_bytes`,
   the shared input is `Sakust café`, encoded as
   UTF-8; the timed loop reads each byte by a zero-based byte index and sums its
   unsigned value. This is byte indexing, not Unicode code-point indexing.
3. The compute runner checks successful exit and exact stdout text (with
   universal newline conversion) against one registered
   expected result before accepting each warmup or timed sample.
4. The suite includes at least one workload for each claimed comparison area:
   arithmetic and loops, function calls, branching, arrays, and strings. The
   current names and outputs are the workload registry in
   `run_benchmarks.py`; adding a new feature to Sakust does not count as
   benchmark parity until equivalent implementations for all three languages
   and a passing runner check are present.

These criteria establish parity only for the listed workloads. They do not
establish complete language-feature parity, general-purpose language
superiority, or a universal speed ranking. Report per-workload medians, raw
samples, spread, build time, and executable size; keep runtime, build time, and
binary size as separate dimensions. Do not infer a suite-wide winner from a
subset of arithmetic-heavy results.

## Binary event replay

[chat_events.py](chat_events.py) streams one million 16-byte records into 64, 1,024 or 32,768 chats. It validates each record before deduplication and compares the complete six-field output with an independent Python model. It also checks late receipts, invalid retries across a block boundary and a transition back to ordered delivery.

The current [Sakust](../examples/chat_events.sak), [Rust and Rattle](events/consume.rs), and [C++17](events/consume.cpp) programs use eight bytes per chat. The sequence fits in 32 bits by construction. Each accepted event advances the sequence by at least one and adds at most one unread message. The unread count therefore fits in the same width. All four implementations use two unsigned 32-bit fields. The Sakust program initializes them with `array_filled` and widens the intermediate count before selecting a result, so a duplicate at the maximum cannot overflow. Revision `a9cd210` used `std.bits.pack32` for the same layout. Traffic is a single running total. If more than one record in sixteen was stale in the previous block, the next block uses conditional selection to avoid an unpredictable branch. Either path handles arbitrary retries. The [archived measurements](results/README.md) include the earlier 24-byte state and the 16-byte state from revision `65e86ce`.

```sh
python benchmarks/chat_events.py --rows 1000000 --cycles 3 --output events-local.json
python benchmarks/chat_events.py --verify events-local.json
```

## JSON Lines on the development branch

[jsonl_measure.py](jsonl_measure.py) compares two approaches on each of the
same 16,384-row files as the archived experiment below. The general readers
build a tree in [Sakust](../examples/jsonl_get.sak) and [Rust](jsonl/src/main.rs).
The [selective Sakust reader](../examples/jsonl_select.sak) accepts a runtime
JSON Pointer and checks the entire document including duplicate keys in
unselected objects. The [typed Rust program](jsonl_typed/src/main.rs) knows
that `payload.value` is a string, ignores other fields with serde, borrows
unescaped strings, reuses buffers and enables fat LTO. These programs agree
on the valid benchmark inputs. Their policies for malformed data differ.
Only Sakust supports changing the pointer without recompilation in this test.

Each measured command reads redirected stdin and writes the full ordered JSON
Lines result to a temporary file. An independent oracle encodes the original
values before the input rows are serialized. The runner compares every byte,
checks stderr, exit status and input integrity, and records wall time, CPU
and the OS peak resident size. The launch schedule reverses adjacent rounds
and balances each position. Windows CPU accounting can round a short run to
zero. Compare machines and worker counts separately. A worker count of four
includes the caller for Sakust and requests four Rayon workers for Rust.

```sh
cargo fetch --locked --manifest-path benchmarks/jsonl/Cargo.toml
cargo fetch --locked --manifest-path benchmarks/jsonl_typed/Cargo.toml
python benchmarks/jsonl_measure.py --output local-jsonl.json
python benchmarks/jsonl_measure.py --verify local-jsonl.json
```

Pass `--baseline PATH` during measurement to include a clean checkout of
`v0.3.0`. Run the verifier from the measured revision because it regenerates
both C files and checks the benchmark sources, input hashes and all summaries.
The archived driver below and its source hashes are unchanged.

## JSON Lines: ordered selection

Each command reads 16,384 LF-delimited UTF-8 documents from a redirected file,
parses each document, selects `/payload/value` and prints the selected string
as JSON on its own line. The generator constructs the expected output from
the original labels, including Unicode, quotes and escaped line breaks. It
checks every byte, empty stderr and exit status after every run. `small`
contains 784,692 bytes. `wide` adds 24 sensor objects per row (13,503,409
bytes total), with the same expected output. All records are valid. This
comparison does not test how peers treat duplicate names or malformed input.

**Median milliseconds**, Windows x64, 12 logical CPUs, 2 warmups followed by
12 runs in rotating order. Timing includes process launch, reading, parsing,
formatting and output capture. It excludes building and comparing the bytes.

| Implementation | small | wide |
|---|---:|---:|
| Sakust, 1 worker | 37.491 | 210.167 |
| Sakust, 4 workers | 25.140 | 114.694 |
| Rust, 1 thread | 18.178 | 163.435 |
| Rust, 4 Rayon threads | 11.682 | 83.186 |
| CPython 3.12.7 | 75.874 | 224.099 |
| Node 22.23.4 | 64.702 | 182.821 |

[Sakust](../examples/jsonl_get.sak) splits batches into contiguous ranges and
starts workers for each batch. [Rust](jsonl/src/main.rs) uses `serde_json`
and a persistent Rayon pool for the threaded case. Both use batches of 512
on these inputs. [Python](jsonl/select_rows.py) reads one line at a time;
[Node](jsonl/select_rows.mjs) batches output. Both use a fixed field access.
The table compares these particular commands, including their I/O choices.

The [first run](jsonl-before-2026-12-23.json) used compiler `184804e`.
The [second](jsonl-release-2026-12-23.json) locks the Windows input stream
once per record and scans up to eight direct JSON object members before
building an index. For four workers, `wide` fell from 332.151 to 116.629 ms
(−64.9%). That change includes both optimizations. Compare 212.348 with
116.629 to measure parallel speedup in the second run (1.82×).

The [third run](jsonl-fs-2026-12-23.json) added per-stream CR handling.
The table uses the [fourth run](jsonl-threads-2026-12-23.json), after the
compiler started using the same thread launcher for array transforms and HTTP
handlers. Four workers ran 1.49× and 1.83× as fast as one. These ratios compare
worker counts within one run. This measures `jsonl_get` on redirected stdin,
not HTTP latency or the cost of replacing a file with `jsonl_file`.

Reproduce with Python, Node, the native C toolchain, Rust and Cargo installed.
Fetch the pinned crates once, then the runner builds offline. `verify.py`
only needs Python to check the published reports, source and input digests,
generated C and statistics.

```powershell
cargo fetch --locked --manifest-path benchmarks/jsonl/Cargo.toml
python benchmarks/jsonl_bench.py --runs 12 --warmups 2 --output benchmarks/local-jsonl.json
python benchmarks/verify.py
```

## Memory and historical comparisons

[stream_memory.py](stream_memory.py) prepends a test-only allocator to the C of
`tail_lines 3`. It checks the last three records on every run. After 10,000,
100,000 and 500,000 discarded records, all five runs per size peaked at 524,393
requested bytes and ended with zero tracked bytes [in the release](stream-release-2026-12-23.json).
The [rerun after introducing per-thread heaps](stream-parallel-2026-12-23.json)
and the runs with [one lock per line](stream-lines-2026-12-23.json) and
[per-stream cursors](stream-fs-2026-12-23.json) gave the same peak and final
counts in all 15 runs each. This tests the serial
`tail_lines` program; it does not measure memory use across multiple workers.
At 500,000 records the [pre-GC run](stream-before-2026-12-23.json) peaked at
64,500,581 bytes. This meter excludes stack space, CRT internals, allocator
overhead and OS pages. Do not label it RSS.

The [early](words-before-2026-12-23.json), [table/print](words-after-2026-12-23.json),
[GC](words-gc-2026-12-23.json) and [pre-binary-I/O](words-final-2026-12-23.json)
reports have the same corpus fingerprints. The [paired fusion experiment](words-fusion-ab-2026-12-23.json)
uses different executables and 24 runs per variant. Separate [before](text-scan-before.json)
and [after](text-scan-after.json) scans use dynamic input to expose repeated
length scans. Historical snapshots predate the first commit; their file names
use local dates, while `generated_at_utc`, when present, is UTC.
