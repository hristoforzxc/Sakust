# Binary TCP round trips

A native [client](client.cpp) connects to a local server on an OS-assigned port. Each message has a big-endian four-byte length followed by an opcode, two 32-bit IDs and binary data. The server changes opcode 1 to status 0. It must return both IDs and the rest of the payload unchanged, in order, on the same connection.

| Case | Clients | Rounds per client | Frames per round | Payload per frame |
| --- | ---: | ---: | ---: | ---: |
| single | 1 | 4,096 | 1 | 64 B |
| pipeline | 1 | 1,024 | 128 | 96 B |
| attachment | 1 | 192 | 1 | 256 KiB |
| concurrent | 16 | 384 | 32 | 128 B |
| backpressure | 4 active + 1 delayed | 768 active | 1 | 64 B active |

The delayed peer sends 32 frames of 256 KiB on a dedicated thread and pauses its reads for 75 ms. Look at active time and batch p99 to see how the other clients fared. The overall duration includes the slow peer. Each active client starts the batch timer before preparing the IDs and sending. It stops the timer when all reply bytes arrive, then checks the replies before the next round. Total and active time include these checks and the end of writing. The delayed reader contributes to total time only. The reported batch p50, p95 and p99 are medians of per-run nearest-rank percentiles pooled across active clients.

* [Sakust](serve.sak), [Rust](serve.rs) and [C++17](serve.cpp) reuse a mutable input buffer per connection. A single connection uses the main thread. Multiple connections use workers. Rattle also compiles the Rust source on Linux.
* [Sakust channel](channel.sak) uses the same worker model with immutable messages and bounded reply queues. [Sakust framed](framed.sak) multiplexes every peer on a single thread. Report the implementation name alongside a number, especially under concurrency.
* The first exchange on each connection completes before the client barrier. CPU and peak memory cover the server process. On Linux the driver tries to place the server and client on separate physical cores of the same package for single-peer tests. The JSON records that choice. Network scheduling can outweigh small differences in executable code.

## Run and verify

From the repository root on x86-64 Linux or Windows, use Python 3.11+, C11, C++17 and rustc. The programs use IPv4 loopback only. The test suite includes partial headers, malformed frames, a full 1 MiB frame and truncation.

```sh
python benchmarks/roundtrip.py --output roundtrip.json --timings timings.xz
python benchmarks/roundtrip.py --verify roundtrip.json --timings timings.xz
python benchmarks/rattle/report.py roundtrip.json
```

Each executable has two warmups. Python checks separate wire captures from the first warmup against its own transcript generator. Every timed trial checks the reply bytes, frame count and end of stream. The XZ file holds individual client observations. With both files the verifier recomputes batch percentiles and checks each timing digest. With the JSON alone it checks the recorded observations and summaries. See the [workflow](../../.github/workflows/rattle-program.yml) for optional Clang and Rattle builds. Rattle runs in its Rust dialect with `--unproved -O3`.
