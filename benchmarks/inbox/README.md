# Native message archives

This comparison runs the [Inbox application](../../examples/inbox/README.md) and a [Rust command](src/main.rs) against the same synthetic SQLite database and the same UTF-8 JSON Lines file. It measures the shared archive format. For a Telegram Desktop export use the [separate JSON comparison](#telegram-desktop-json) below. Both comparisons run locally.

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

Both current implementations create and check the schema in the same immediate transaction as the import. The driver checks that a late conflict on the first load leaves no schema or application metadata, then retries on the same path. The two historical controls commit the schema first. Their failure case must leave the expected empty tables.

The default is 5,000 messages in each of six chats. The [independent reference](../inbox_oracle.py) includes multilingual text, escaped quotes, newlines, long messages and read state. The three operations have distinct effects and are reported separately. Each operation gets two warm-up rounds followed by three complete cycles. Four programs give 24 samples per program per operation. Adjacent rounds reverse their order and a full cycle balances launch positions.

Time includes starting a fresh process, opening files, database I/O, publication or commit and shutdown. The file cache is not flushed between runs. Disk sync, antivirus and host load can strongly affect tail latency. Data generation, builds, validation and allocation instrumentation are outside the timer. The report retains wall time, CPU, OS peak RSS and Windows peak commit for every sample. Windows CPU times can be quantized. The median of peak RSS includes SQLite, executable pages and system libraries. The separately instrumented Sakust run counts calls and bytes requested through the generated C allocator macros, including resizes. It excludes the internals of SQLite, libc, stack buffers and the OS file cache. There is no equivalent allocator measurement for Rust in this suite.

The JSON report records both a local physical SHA-256 for the source database and a portable logical SHA-256 of the ordered table rows. SQLite versions can produce different physical layouts. Verification recreates the reference stream, checks compiler and source fingerprints, then recomputes launch order, sample counts, medians and nearest-rank p95. It does not claim to reconstruct OS timing or binary contents from a report.

## Telegram Desktop JSON

The [Telegram importer](../../examples/inbox/src/telegram.sak) has a separate comparison. Use the same prerequisites and Cargo fetch command as above. All input is synthetic. The driver only opens files in its temporary directory for the imports.

```sh
python -B benchmarks/telegram_measure.py --output telegram.json
python -B benchmarks/telegram_measure.py --verify telegram.json
python -B benchmarks/rattle/report.py telegram.json
```

The default export contains six chats with 5,000 messages and one skipped service record per chat. Chat names, IDs and the account ID follow the records that need them. The generator alternates numeric and quoted fields, direct strings, formatted fragments, fallback text entities and reversed field order. It produces three files.

| Profile | Message bodies |
| --- | --- |
| mixed | The multilingual messages used by the archive comparison |
| short | A short phrase and an index in every message |
| long | A long body with quotes, tabs, backslashes and line breaks in one message out of eight, with the remaining bodies from the mixed profile |

Each file has two independent operations. The first creates and commits a new database. The second replays the export against a prebuilt database containing local read markers. On the first load, a metadata pass identifies the chats and account, then a second pass writes the messages. The common replay path compares ordered rows without rewriting the database. Both implementations can fall back to temporary tables for merges.

* Sakust reads the file in blocks using the full Inbox application. Its typed JSON reader validates ignored properties too.
* [Rust release](src/telegram.rs) uses a buffered reader with Serde visitors. `Rust slice` uses the same executable, visitors and SQL, reading the entire file into memory once. The timed interval includes that read. Both Rust paths cover the generated format. They do not implement the full Inbox user interface or every validation rule for arbitrary exports.
* All three request 8,192-byte pages for a new Telegram database and a 256 KiB page cache on the same system SQLite build. The page size of an existing database is preserved. Foreign keys, journaling and synchronization remain enabled. Each import uses one immediate transaction. The cache setting is a request to SQLite, independent of the process memory limit.

Before timing, the driver checks rollback on a malformed tail, a retry, conflict handling and preservation of local state. The [reference generator](../telegram_oracle.py) computes the expected ordered rows without using either decoder. For every new database the driver checks integrity, relationships and all rows. For replay it also checks that the initial database remains byte-for-byte unchanged. All runs must leave the JSON input intact and no journal files behind.

Two warmup rounds and four cycles give 24 measured launches per build per case, 432 in total. Timing and memory definitions follow the archive comparison above. File-system synchronization can dominate first-load p95. The JSON import measures local archive processing only. It excludes Telegram servers, network delivery and client rendering.
