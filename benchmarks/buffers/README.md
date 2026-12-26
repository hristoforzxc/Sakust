# Buffer and integer storage measurements

Run these commands from the repository root on Windows x64 with MSVC or on Linux x64 with a C11 compiler.

```sh
python -B benchmarks/buffers.py --suite storage --output storage.json
python -B benchmarks/buffers.py --verify storage.json
python -B benchmarks/buffers.py --suite sync --output sync.json
python -B benchmarks/buffers.py --verify sync.json
python -B benchmarks/buffers.py --suite session --output session.json
python -B benchmarks/buffers.py --verify session.json
python -B benchmarks/buffers.py --suite host --output host.json
python -B benchmarks/buffers.py --verify host.json
```

Each program gets two warmups and 24 measured process launches by default. Each pair reverses the launch order. Over a cycle every program occupies each position twice. Set `--cycles 1` for a shorter run. Every timed launch checks all output bytes and expects empty stderr. The OS measures elapsed time, CPU time and peak resident memory or working set. On Windows we also record peak commit. CPU counters can round short invocations down to zero. A missing Linux peak stays null. The reported p95 is the nearest rank, including process startup, input and output.

A separate build uses the [test meter](../../tests/heap_meter.h) and [allocation counters](totals.h). Peak heap tracks simultaneously live requested bytes. The cumulative total includes the entire new request on each successful resize. It excludes static storage, stack, allocator metadata, CRT internals and the OS file cache. Every metered run must give the same output as its timed counterpart and return to zero live bytes. The verifier regenerates inputs, expected output and generated C at the measured revision, checks hashes, order and sample fields, and recomputes summaries. Run the benchmark again to check the timings on your own hardware.

## Integer storage

Reserve a single array for one million or four million values. Append `i % 251` using `Int`, `U32`, `U16` or `U8`, then sum the elements in an `Int`. An arithmetic series gives the expected result. The timed work includes the checked conversions.

## Native chat snapshots

The [C host](sync_host.c) calls the [Sakust library](../../examples/chat_sync/sync.sak) through its generated C interface, compiled in the same translation unit. The two programs differ in one operation. `copy` calls `bytes_from(state)`, which preserves the local array. `take` calls `take_bytes(state)`, which empties it. Both retain the previous snapshot until the call succeeds and return identical independently owned results. This exercises the native interface without SQLite, a network, a GUI or a managed host language.

| Case | Records | Chats | Records per call | Calls |
| --- | ---: | ---: | ---: | ---: |
| one | 65,536 | 64 | 1 | 65,536 |
| large | 1,024 | 32,768 | 1 | 1,024 |
| burst | 65,536 | 32,768 | 64 | 1,024 |
| bulk | 1,048,576 | 32,768 | 65,536 | 16 |

The host reads up to 1 MiB at a time and passes each batch as a borrowed view. Every call validates the full previous snapshot, checks event ordering including retries, updates the state and returns a terminated buffer. A deterministic generator models the number of incoming messages since the last receipt for each chat and checks all eight output bytes per chat. Separate negative cases check invalid events and sequence gaps both inside a call and after a successful call. Use [the integration tests](../../tests/test_chat_sync.py) to check rollback across SQLite transactions and equivalence with WebAssembly.

## Incremental chat sessions

The `session` suite replays the four cases in the table through two native Sakust programs. Both programs start with empty chats, read the same redirected stdin in 64 KiB blocks (1 MiB for `bulk`), split each block at identical batch boundaries and write one final snapshot. A Python model checks the entire snapshot on every run. There are no host-language calls, network round trips, worker protocol frames or database commits in these timings.

* `snapshots` calls `sync.apply_batch` for every batch. It validates the entire prior snapshot and takes ownership of the updated buffer on success.
* `session` calls `sync.start` once, `sync.apply` on every batch and `sync.snapshot` once. A single event needs no undo data. Sparse batches save the first prior value of each changed chat. Dense batches reuse a full backup until a snapshot takes its storage. The next dense update creates a new backup.

The timed inputs include duplicate deliveries and stale sequences. Both programs enforce contiguous updates. The [worker tests](../../tests/test_chat_worker.py) check late errors, atomic rollback, restart, shared access and bounded memory separately. Compare results within one case and one machine. This suite measures state-management choices within Sakust. Use [the binary event suite](../chat_events.py) for the separate language comparison.

## Persistent state in a native library

The `host` suite measures the same C host and batches as `sync`. Both variants read up to 1 MiB at a time and check the full final state. They differ in how the host stores state between calls.

* `take` passes the previous snapshot to `apply_batch`. Each call validates every row, updates a private copy and returns the new snapshot to the host.
* `handle` calls `start` once, `apply` once per batch, then `snapshot` and `handle_free` once each. The library validates each incoming event, retains mutable rows and owns the rollback journal. The native host borrows no internal memory. A direct `bytes_from` return copies the rows into the output buffer once.

Both drivers include input, startup, validation, final output and cleanup. A C compiler can inline calls within each translation unit. Loading a DLL, crossing a managed runtime boundary, persisting a checkpoint and recovering from a crash have separate costs. Compare the two variants on the same machine. Frequent small updates can greatly reduce allocator traffic, while a dense batch needs enough space for a full backup. The snapshot reuses the backup so no third full-size image is needed. Cumulative allocation requests, simultaneous live bytes and process memory answer different questions.
