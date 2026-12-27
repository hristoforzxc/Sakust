# Native message archives

This comparison runs the [Inbox application](../../examples/inbox/README.md) and a [Rust command](src/main.rs) against the same synthetic SQLite database and the same UTF-8 JSON Lines file. It measures the shared archive format. It covers neither Telegram's network service nor the separate Telegram Desktop JSON importer.

## Reproduce a run

Use Python 3.11+, a C11 compiler, stable Rust with Cargo and the system SQLite development library. On Windows use MSVC and a Windows SDK with WinSQLite. On Ubuntu install build-essential and libsqlite3-dev. From the repository root run the following commands.

```sh
cargo fetch --locked --manifest-path benchmarks/inbox/Cargo.toml
python -B benchmarks/inbox_measure.py --output inbox.json
python -B benchmarks/inbox_measure.py --verify inbox.json
python -B benchmarks/rattle/report.py inbox.json
```

The first invocation of Cargo may need internet access. The driver builds offline using the checked-in lock file. For a quick check add `--per-chat 100 --cycles 1`. To reproduce the four-build comparison, extract the old source into an empty adjacent directory and supply it to the driver.

```sh
mkdir ../pre-inbox
git archive --format=tar -o ../inbox-sources.tar 9748bcf1363d5fa5ba6336c299f254d87b2f60ff
tar -xf ../inbox-sources.tar -C ../pre-inbox
python -B benchmarks/inbox_measure.py --baseline ../pre-inbox --output inbox-four.json
python -B benchmarks/inbox_measure.py --verify inbox-four.json
```

| Program | Source and settings |
| --- | --- |
| Sakust | Current full application, including its local server and Telegram import code. Archive operations request a 256 KiB SQLite page cache. |
| Rust release | Only the shared archive commands, with rusqlite, serde, serde_json, fat LTO and one codegen unit. Same 256 KiB request and system SQLite. |
| Sakust compat | The unchanged 9748bcf application compiled with the current compiler. SQLite uses the system default cache. |
| Sakust 9748bcf | Both application and compiler from 9748bcf. Same SQL and default cache as the compat build. |

Compare the last two rows to isolate changes to the compiler and runtime. The first row also changes the application, SQL, page cache and algorithms. The Rust implementation uses the same ordered comparison and fallback to lookup by key. All builds use one transaction per batch, foreign key enforcement and ordinary SQLite durability. The driver checks the SQLite version and source ID before timing. The Rust program accepts the common input schema. Its behavior on arbitrary unknown JSON properties can differ from the stricter Sakust reader.

## What is measured

* **backup** opens an existing database read-only, exports chats and messages in their original order and publishes a new file. Every output byte must match the independent Python encoder.
* **restore** creates a new database, initializes the schema and imports the archive. A separate Python connection checks integrity, foreign keys, database identity, chat names, all message columns and insertion order. Every restored database is compared with the reference rows.
* **replay** imports that same archive into the common populated database. The existing file has to remain byte-for-byte identical. Before timing, the driver also checks reordered inputs, duplicate keys, a local read marker, malformed tails, conflicts and rollback after a new message.

The default is 5,000 messages in each of six chats. The [independent reference](../inbox_oracle.py) includes multilingual text, escaped quotes, newlines, long messages and read state. The three operations have distinct effects and are reported separately. Each operation gets two warm-up rounds followed by three complete cycles. Four programs give 24 samples per program per operation. Adjacent rounds reverse their order and a full cycle balances launch positions.

Time includes starting a fresh process, opening files, database I/O, publication or commit and shutdown. The file cache is not flushed between runs. Disk sync, antivirus and host load can strongly affect tail latency. Data generation, builds, validation and allocation instrumentation are outside the timer. The report retains wall time, CPU, OS peak RSS and Windows peak commit for every sample. Windows CPU times can be quantized. The median of peak RSS includes SQLite, executable pages and system libraries. The separately instrumented Sakust run counts calls and bytes requested through the generated C allocator macros, including resizes. It excludes the internals of SQLite, libc, stack buffers and the OS file cache. There is no equivalent allocator measurement for Rust in this suite.

The JSON report records both a local physical SHA-256 for the source database and a portable logical SHA-256 of the ordered table rows. SQLite versions can produce different physical layouts. Verification recreates the reference stream, checks compiler and source fingerprints, then recomputes launch order, sample counts, medians and nearest-rank p95. It does not claim to reconstruct OS timing or binary contents from a report.
