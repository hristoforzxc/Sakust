![Sakust](assets/sakust-social-preview.png)

# Sakust 0.3.0

**[Открыть учебный сайт](https://hristoforzxc.github.io/Sakust/)** · [Скачать Sakust](https://github.com/hristoforzxc/Sakust/releases) · [Первая программа в редакторе](https://hristoforzxc.github.io/Sakust/play.html#sample-01-start-1.sak) · [Курс в GitHub](course/README.md) · [VS Code](course/27-editor.md) · [Справочник](docs/reference.ru.md) · [Сравнение с 50 языками](docs/comparison.ru.md) · [Измерения](benchmarks/README.md)

Sakust is a statically typed language for native and WebAssembly libraries, CLI tools and local services. Its Python
compiler checks `.sak` source, specializes generic functions and types, and
emits a C11 translation unit with the Sakust runtime included. Native programs run
without Python. The standard library includes CSV, JSON, binary readers,
Unicode scalars, calendar conversions, URL components, sorting and queues. The library combines Sakust modules with C11 runtime routines for operations such as scanning UTF-8 and reading binary fields. Native
programs can store data with [SQLite](course/21-sqlite.md), make bounded
[HTTP and HTTPS requests](course/22-http.md), process independent records
on [multiple CPU cores](course/23-parallel.md) and handle [concurrent HTTP requests](course/28-concurrent-server.md).
Use [block-scoped `defer`](course/25-defer.md) and [streaming files](course/26-files.md)
to publish a complete report even when the input is too large to fit in memory.
Use [std.dir](course/33-directories.md) to process an entire folder in UTF-8 name order.
Parse or normalize [Windows and POSIX paths](docs/reference.ru.md#stdpath) on either platform or in WASI.
Use [enums and exhaustive `match`](course/29-enums.md) to distinguish a missing
entry, a valid zero and a malformed value without inventing a placeholder.
Use [process environment settings](course/38-environment.md) for scheduled runs,
and read them before launching parallel workers.
Start a [background task](course/39-tasks.md) to read one file while the main thread reads another.
Use [streaming search and replacement](course/40-search.md) for binary files, including matches split across reads.
Find a [published package](registry/index.json) and [build it offline](course/41-registry.md) after one download.
Calculate [fees and refunds](course/42-money.md) with checked integer hundredths and half-even rounding.
Compare [bank transfers and payouts](course/43-reconcile.md) even when the grand totals agree.
Compute [exact HTTP latency percentiles](course/45-arrays.md) from bounded batches of requests.
Select [CSV columns by name](course/47-selection.md) and [verify each order](course/48-release.md)
against the original before replacing a warehouse report.
Build messages with [typed string interpolation](course/49-interpolation.md) and read
[required JSON fields](course/50-json-fields.md) without confusing a missing value with zero.
For [partial updates](course/51-json-patch.md), [optional fields](docs/reference.ru.md#необязательные-поля) distinguish
an omitted key, an explicit `null` and a value such as `false` or `0`.
Use [postfix `?`](course/32-propagation.md) to pass a failure to the caller
and `return ::Ok(value);` when the signature already specifies the result type.

```sakust
func main() {
    var counts: Map<String, Int> = {};
    for word in words("tea coffee tea") {
        counts[word] = get_or(counts, word, 0) + 1;
    }
    for name, n in counts { print(f"{name}: {n}"); }
}
```

Output: `tea: 2`, then `coffee: 1`. A map iterates in first insertion order.

## Try the development branch

The following examples use changes after [v0.3.0](https://github.com/hristoforzxc/Sakust/releases/tag/v0.3.0). Run them from a checkout of `main` with Python 3.11+ and a native C11 toolchain.

* Launch [Беседы](examples/inbox/README.md), a local message archive with a web UI, search, SQLite storage and transactional imports from [Telegram Desktop JSON](examples/inbox/telegram-example.json) or JSON Lines. Run `python -m sakust run examples/inbox -- local.sqlite` and open the printed loopback URL.
* Move a search operation into a [native library](examples/chat_search/README.md). Run `python -m sakust lib examples/chat_search --export first --export recent --python --rust --java` to generate a C/C++ header, a shared library and bindings for Python, Rust and Java (64-bit JDK 22+).
* [Search messages in your browser](https://hristoforzxc.github.io/Sakust/demos/search.html) or [use the same code in Node.js](examples/web_search/README.md). With Zig 0.14.1, run `python -m sakust lib examples/web_search/search.sak --js --export search --export search_block` and then `node examples/web_search/demo.mjs`. The compiler generates a WebAssembly module, a JavaScript loader and TypeScript declarations. Run `python examples/web_search/standalone.py` to build one HTML file that works offline.
* Run a [local TCP relay with SQLite](examples/chat_sync/README.md#локальный-tcp-сервер-с-sqlite). Two clients exchange text, binary attachments and read receipts. The server checks duplicate deliveries and rolls back a whole batch on a gap or conflict. Build it with `python -m sakust build examples/chat_sync/relay.sak` and run `python -u examples/chat_sync/relay_client.py`. Use trusted loopback clients only. The example has no authentication or TLS.
* Handle [TCP streams](docs/reference.ru.md#stdtcp) with deadlines, gather writes, reusable buffers and readiness notifications. Try `python -m sakust run examples/tcp_frame.sak` for a loopback round trip that prints `000aff`. Use [parallel_accept](docs/reference.ru.md#parallel_accept) for isolated workers or [std.framed.poll_into](sakust/std/framed.sak) for a single event loop with bounded reply queues.
* Keep [TCP watches](docs/reference.ru.md#stdselector) across calls with `std.selector`. Run `python -m sakust run examples/watches.sak` to see [three clients](examples/watches.sak) send in a different order from their arrival. The server prints `303`, `101`, `303` and `202` on separate lines.
* Exchange [binary receipts](examples/receipts.sak) over a [framed channel](docs/reference.ru.md#канал-на-одно-соединение). Run `python -m sakust run examples/receipts.sak` to send two messages and check the running byte total after each one. Both endpoints use the same API.
* [Track connected clients](examples/presence.sak) in an ordered map with `reserve`, `map_remove` and `clear`. Update a nested field directly, as in `clients[id].unread += 1;`. The [compound assignment](docs/reference.ru.md#составное-присваивание) evaluates `id` once. [Filter binary data](examples/byte_filter.sak) or [count and test bytes](examples/byte_query.sak) without retaining intermediate arrays when the compiler can prove that the steps are safe to combine.
* [Synchronize chat counters](examples/chat_sync/README.md) in a native SQLite host or in [your browser](https://hristoforzxc.github.io/Sakust/demos/sync.html). The same Sakust library handles retries, detects missing events and returns a new snapshot only on success. For repeated updates, start a [local worker](examples/chat_sync/worker.sak) and drive it with the [Python client](examples/chat_sync/live.py). It keeps the state between requests and rolls back a rejected batch.
* Keep a [chat session in the application process](examples/chat_sync/README.md#сессия-внутри-приложения). Use `lib --handle Session` to update a live index with new events, read one counter and checkpoint only when needed. Run the same library from [Python](examples/chat_sync/direct.py) and [JavaScript](examples/chat_sync/direct.mjs).
* Read [binary delivery events](examples/chat_events.sak) with `for event in std.binary.records(data, 16)`. The loop checks the frame size and reads unaligned fields without allocating a list of records. Two `U32` fields store the sequence and unread count in eight bytes per chat. The example widens the count before processing retries, then checks the selected value before storing it.
* Use [fixed-width integers](course/52-storage.md) in structs, arrays and map keys. Initialize an entire buffer with `var pixels: Array<U8> = array_filled(4096, 0);`. Use `try_to_u8(n)` for untrusted numbers, `byte_array(data)` for a mutable copy and `bytes_from(pixels)` for an immutable snapshot.
* [Import a Telegram Desktop export](examples/inbox/README.md#импорт-из-telegram-desktop) with `std.json_record.Joined` for formatted fragments, `Number` for exact numeric spelling and `json("text", "text_entities")` for ordered field names. [Compare first import and replay](benchmarks/inbox/README.md#telegram-desktop-json) with streaming and whole-file Rust readers.
* [Decode JSON into a typed struct](examples/json_record.sak) with `std.json_record.decode<Message>(source)`. The compiler generates readers and writers for nested structs, arrays and optional fields. Use `std.json_record.Either` for fields with two distinct JSON kinds. [Read a mixed stream](examples/json_stream_record.sak) with `std.json_stream.read_record<T>`. [Export a SQLite query to JSON Lines](examples/inbox/src/archive.sak) with `std.sqlite_json.write_lines`. [Measure the complete archive commands](benchmarks/inbox/README.md) against Rust on the same database.
* Extract one field from each JSON line with [jsonl_select](examples/jsonl_select.sak). Both `std.json.extract` and `extract_compact` validate the entire document, including skipped fields. Use [std.json_stream](docs/reference.ru.md#stdjson_stream) to read a large file one object at a time.
* Scan a TSV history with [bounded reads](examples/history_scan.sak) and compare it against Rust, C++ and Rattle using [the same input and output checks](benchmarks/history_scan.py).
* Sum a range of sensor readings with [filter, map and fold](examples/telemetry.sak). For example, `python -m sakust run examples/telemetry.sak -- readings.bin 64 191` reports the number of bytes and the sum of values from 64 through 191. The compiler can process this expression in a single pass over each immutable block. [Compare it with ordinary loops and hand-written SIMD](benchmarks/telemetry/README.md).
* [Format a transcript or frame a binary file](examples/compose.sak) with ordinary loops. [Compare the same source](benchmarks/compose/README.md) with incremental growth, a previous compiler, Rust, C++ and Rattle.
* [Copy a binary file](examples/copy_file.sak) through one 64 KiB array, or [collect selected ranges](examples/buffered_views.sak) with `append_from` and write them in reverse block order.
* [Compare one-thread TCP servers](benchmarks/subscribers/README.md) on up to 2,048 long-lived connections. Measure single replies, bursts, per-wave tail latency and server memory on the same workload.
* Compare [TCP round trips](benchmarks/roundtrip/README.md) across three Sakust servers, Rust, Rattle and C++. Check [ordered session snapshots](benchmarks/presence/README.md), [byte filters](benchmarks/filter/README.md) and [log queries](benchmarks/query/README.md) against independent Python implementations.
* [Keep selected file slices](examples/saved_views.sak) after closing a reader. [Measure retained memory](benchmarks/views/README.md) for a few bytes, a page or most of each block. Use `std.fs.tell` and `std.fs.seek` to revisit a position in a regular file.
* [Transform a binary file](examples/byte_transform.sak) one 64 KiB block at a time with `array_map` and `bytes_from`. The compiler can combine multiple byte transforms and reuse private input blocks while preserving every retained view. [Run the output check and benchmark](benchmarks/transform/README.md).

## Learn Sakust in Russian

The [course](course/README.md) takes you from the first terminal command to a
warehouse service, incident recovery and a verified release. The [interactive
edition](https://hristoforzxc.github.io/Sakust/) includes 52 chapters, 135 downloadable examples,
19 output questions and nine compiler diagnostics to repair. Open the
[browser editor](https://hristoforzxc.github.io/Sakust/play.html) to run 91 examples in the
development build (the 0.3.0 download has 51 chapters, 131 sources and 85 runnable examples) or write your own program. It provides completions, signature help,
typo fixes, formatting and five assignments with 50 tests. Download the source
or the compiled WebAssembly module. Both compilation and execution work offline
when you extract the full course. The remaining examples use native features or project files. The lightweight [lab](https://hristoforzxc.github.io/Sakust/lab.html)
runs five precompiled programs with editable inputs. See the
[build instructions](site/README.md) for the standalone site. Use the two
project worksheets to demonstrate [recovery after a lost receipt](site/projects/checkout.md)
and [acceptance and rollback of a warehouse report](site/projects/release.md).

To change a program, follow [the five coding exercises](site/lab/README.md).
Run `python tools/check_practice.py --list` at the repository root, then
`python tools/check_practice.py --show cart`. Save your solution as `my_cart.sak`
and run `python tools/check_practice.py cart my_cart.sak`. The checker compiles
and executes your file locally. Use code you trust. Across the five exercises
there are 50 checks for correct answers, boundary cases and error handling.

## Windows x64 kit with the offline course

Download `sakust-0.3.0-windows-x64.zip` from [Releases](https://github.com/hristoforzxc/Sakust/releases).
For the offline course alone, choose `sakust-0.3.0-academy.zip` and open `index.html` after extraction.
The [release notes](docs/release-0.3.0.ru.md) describe each file and how to check its SHA-256 digest.
Development builds are also available under **Artifacts** in a successful
[Actions run](https://github.com/hristoforzxc/Sakust/actions/workflows/check.yml) when signed in.
Extract the whole Windows ZIP. Open `index.html` for the searchable
Russian course and [START.ru.txt](tools/book/START.ru.txt) for the commands.
Open `academy/index.html` for the interactive course and `academy/play.html` to write,
check and run Sakust code in the browser with no additional software.
The [portable CLI](docs/windows-cli.ru.md) in `cli` checks code, formats files,
emits C and runs the language server without a separate Python installation.
Keep `sakust.exe` next to its entire `runtime` folder. The standalone Actions
artifact is **sakust-0.3.0-cli-windows-x64**. Extract the inner ZIP too.
For native `run`, `build` and `test`, install MSVC x64 and the Windows SDK.
From the root of the full kit in PowerShell, try

```powershell
.\cli\sakust.exe --version
.\cli\sakust.exe check .\solutions\01-start-1.sak
.\cli\sakust.exe fmt --check .\solutions\51-json-patch-3.sak
```

The twenty-two Windows programs in `bin` run without a compiler. `install` contains
the CLI wheel and VS Code extension. Use `src` as the working directory for
the lessons. `solutions` contains the tested examples. `COMMIT` identifies
the source revision and `SHA256SUMS` covers every other file except itself.

To rebuild from a clean Windows clone with Git, Node 22, Python 3.12 and the
tools below, use new output directories. The final browser check also needs
Google Chrome and `python -m pip install playwright==1.65.0`.

```powershell
py -3.12 tools/check_course.py --export build/solutions
py -3.12 -m pip wheel . --no-deps -w dist
npm.cmd --prefix editors/vscode ci --ignore-scripts
npm.cmd --prefix editors/vscode run package
npm.cmd --prefix tools/book ci --ignore-scripts
py -3.12 -m pip install ziglang==0.14.1 playwright==1.65.0
$env:SAKUST_ZIG = py -3.12 -c "from pathlib import Path; import ziglang; print(Path(ziglang.__file__).parent / 'zig.exe')"
$env:PYTHON = py -3.12 -c "import sys; print(sys.executable)"
npm.cmd --prefix site/play ci --ignore-scripts --no-audit --no-fund
node site/build.mjs build/academy --play
curl.exe --fail --location --retry 4 --output build/python-3.14.11-embed-amd64.zip https://www.python.org/ftp/python/3.14.11/python-3.14.11-embed-amd64.zip
py -3.12 tools/windows_cli.py dist/sakust-0.3.0-py3-none-any.whl build/python-3.14.11-embed-amd64.zip -o dist/sakust-0.3.0-cli-windows-x64.zip
py -3.12 site/package.py build/academy build/solutions dist/sakust-academy.zip
py -3.12 tools/windows_kit.py build dist/windows-x64 dist/sakust-0.3.0-py3-none-any.whl editors/vscode/sakust-0.3.0.vsix build/solutions --academy build/academy --cli dist/sakust-0.3.0-cli-windows-x64.zip
py -3.12 tools/check_book.py dist/windows-x64
py -3.12 site/check.py dist/windows-x64/academy
py -3.12 site/play/check_editor.py dist/windows-x64/academy
py -3.12 tools/check_play_parity.py dist/windows-x64/academy/play
```

To build just the offline reader and native tools, omit the Zig and site steps
and the `--academy build/academy` option. The portable CLI is also optional.
Omit the embedded Python download, `windows_cli.py` and `--cli` together to skip it.
Keep Playwright for the reader check.
The builder extracts `dist/windows-x64.zip` into a temporary directory,
checks the files byte for byte and runs the twenty-two extracted programs there.
The Windows job also compares the downloaded Actions artifact with its input.

## Build requirements

Use Python 3.11+ (examples use 3.12). `check`, `fmt`, `lsp` and `emit-c` need only the
standard library. For `run`, `test` and native builds, install:

- **Windows x64:** Visual Studio Build Tools with Desktop development with C++,
  MSVC x64 and a Windows SDK. The driver discovers the tools and SDK directly,
  falling back to `vcvars64.bat`. Flags include `/std:c11 /O2 /GL /MT`.
- **Linux:** GCC or Clang with C headers and libm. `CC` names one compiler
  executable (default `cc`); the driver uses `-std=c11 -O2 -lm`.
- **Cross-compilation:** Zig 0.14.1 on `PATH` or `SAKUST_ZIG` set to the Zig
  executable. Use `--target linux-x64`, `linux-arm64` (both static musl),
  or `wasm32-wasi`. `run` and `test` use the host, not an emulator.

`std.sqlite` and `std.http` require a **native** build. On Windows the SDK
provides `winsqlite3` and WinHTTP. On Ubuntu install the development packages
with `sudo apt-get install libsqlite3-dev libcurl4-openssl-dev` to run the
full suite and course. The driver links each library only when imported.
`std.url` also works on the cross targets. `std.server` uses Winsock on Windows
and libc on Linux, including both static Linux targets. It is unavailable on WASI.
`std.task` supports native and both static Linux targets. It requires OS threads.
`std.dir`, `std.env`, `std.fs`, `std.csv_stream`, `std.time` and `std.datetime` build for all targets. For manual MSVC
builds using `std.fs`, link `bcrypt.lib`. On WASI the host must grant access to the directory.
Directory enumeration needs `fd_readdir`; use Wasmtime on Windows, where Node 22.23.4
returns `ENOSYS` for that operation. [WASI example](docs/reference.ru.md#stddir).

## Install the CLI

Run in a clone. Installing the local project gives you the `sakust` command
outside this directory. On Linux substitute `python3` and `.venv/bin/`.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install .
.\.venv\Scripts\sakust.exe --version
```

To build an offline installable wheel with `setuptools>=70.1` already installed:

```powershell
py -3.12 -m pip wheel . --no-build-isolation --no-deps --no-index -w dist
py -3.12 tools/check_wheel.py dist/sakust-0.3.0-py3-none-any.whl
```

`tools/check_wheel.py` checks packaged runtime headers and library modules,
installs into a fresh environment and builds programs outside the repository.
It also packs the inventory service, removes the original project copies and
builds the restored service to query a real SQLite database. With Zig 0.14.1 and Node.js 22 available, add `--with-js` to compile the search library from the installed wheel and check its output.

## Edit Sakust in VS Code

Install the CLI above. Download `sakust-0.3.0.vsix` from
[Releases](https://github.com/hristoforzxc/Sakust/releases) or find it under `install` in the full kit.
In VS Code, choose **Extensions: Install from VSIX**.
To build the [extension](editors/vscode/) locally, use Node.js 22:

```powershell
npm.cmd --prefix editors/vscode ci --ignore-scripts
npm.cmd --prefix editors/vscode run package
code.cmd --install-extension editors/vscode/sakust-0.3.0.vsix
(Resolve-Path .venv/Scripts/sakust.exe).Path
```

Paste the printed path in the **Sakust: Server Path** user setting and reload
the window. On Linux use `npm`, `code` and the absolute path to `.venv/bin/sakust`.
Open `examples/metrics/src/main.sak` and press F12 on `first` in `series.first`
to see the implementation in the local library. F2 renames local variables,
parameters, loop bindings and `match` bindings. The server checks for accidental
name capture. Use Ctrl+Space between `match` arms for the remaining variants.
After `return ::` the editor offers variants of the declared return type.
Hover over `?` for its value type and early return; F12 opens `Err` or `None`.

Type `replace("abc", ` to see which argument comes next. Parameter hints
also work in interpolation fields and in calls to imported generic functions.
Use **Trigger Parameter Hints** to reopen a hint inside a call. If the compiler
finds one close match for a misspelled identifier, use **Quick Fix** (Ctrl+.)
to replace just that name. On Windows you can point **Sakust: Server Path**
at the full path to `cli/sakust.exe` from the unpacked kit.

For another LSP client, run `sakust lsp` over stdin/stdout. The server uses
UTF-16 positions, full document sync and local `file:` URIs. It reports the first
error per open root and indexes successful roots and their imports. See the
[editor lab](course/27-editor.md) for diagnostics, completions and lock files.

## Format a file or package

```sh
sakust fmt --stdout examples/metrics/src/main.sak
sakust fmt examples/metrics
sakust fmt --check examples/metrics
```

`fmt` reads syntax without resolving imports or linking code. A package target
selects its own `.sak` files under `src`, including unimported modules. The check
prints paths that need formatting and exits with 1. A syntax error goes to
stderr; the formatter validates every selected source before writing any changes.
Format Document in VS Code uses the same four-space layout on the unsaved buffer.
When formatting a library used by another package, refresh the consumer's lock
after reviewing the changes: the lock records source bytes.
[Exercises and CI example](course/37-format.md).

## Run

```powershell
py -3.12 -m sakust --version
py -3.12 -m sakust check .\examples\fibonacci.sak
py -3.12 -m sakust build .\examples\fibonacci.sak
.\examples\fibonacci.exe
py -3.12 -m sakust run .\examples\control_flow.sak
py -3.12 -m sakust run .\examples\generics.sak
py -3.12 -m sakust run examples/word_count.sak -- README.md
py -3.12 -m sakust test examples/ledger
Get-Content examples/ledger/events.jsonl | py -3.12 -m sakust run examples/ledger
```

`build` uses the source stem with `.exe` on Windows, no extension on Linux,
`-linux-x64` or `-linux-arm64` for cross-built ELF, and `.wasm` for WASI.
For projects the default is `build/` under the project root.
Provide a different destination with `-o` or `--output`:

```powershell
py -3.12 -m sakust build .\examples\hello.sak -o .\hello.exe
py -3.12 -m sakust emit-c examples/hello.sak -o build/hello.c
py -3.12 -m sakust build examples/metrics --target wasm32-wasi -o build/metrics.wasm
Get-Content examples/metrics/records.jsonl | node --no-warnings tests/wasi.cjs build/metrics.wasm
```

For repeated native builds, choose a **private, trusted** cache directory.
`build` and `run` can reuse each other's executables even when the output path
or program arguments change. Put `--cache-dir` before the source for `run`.

```powershell
$cache = Join-Path $env:LOCALAPPDATA 'Sakust/build-cache'
py -3.12 -m sakust build --cache-dir $cache examples/word_count.sak
py -3.12 -m sakust run --cache-dir $cache examples/word_count.sak -- README.md
```

Every invocation checks the project lock, imports and types, then emits C.
Only an identical translation unit, including the embedded runtime, can reuse
a native build. The key also covers the Sakust version, compiler options,
tool paths, sizes and timestamps, and selected build environment variables.
Cross-compilation and `--link-c` always use the compiler. Without `--cache-dir`
there is no persistent cache. Unreadable or damaged entries trigger a rebuild.

Keep the directory outside shared or downloaded trees. A checksum detects
accidental damage. Anyone with write access could replace a program and its
checksum. Clear the directory to reclaim space or after changing system
headers, libraries or compiler wrappers in place. Entries have no automatic
expiration. Omit `--cache-dir` for clean release builds.

Use `sakust.cmd` when invoking the CLI from another working directory:

```powershell
.\sakust.cmd check .\examples\hello.sak
.\sakust.cmd run .\examples\hello.sak
```

Arguments following `--` on the `run` command are passed to the compiled
program. Built executables also receive ordinary Windows command-line
arguments. `arg_count()` returns their count (excluding the executable path),
and `arg_at(index)` returns one argument as a UTF-8 `String`; indexes are
zero-based and bounds-checked.

The compiler reports syntax and type errors with the source path, line, column,
and a concrete message. Compilation errors return status `1`; invalid CLI
arguments return argparse's status `2`. `run` returns the compiled program's
exit code. `check --json` writes a single document on stdout, with an `ok`
flag and either an empty `diagnostics` list or the first error. Each diagnostic
has `path`, `message`, `start` and `end`. A unique spelling correction also
includes `replacement` for that exact range. Recheck the program after a
replacement because its arguments may still have the wrong types. Runtime
`assert` messages use the entry filename or a logical module path with the
line and column. The local build directory stays out of the executable.
Diagnostic positions are one-based pairs of
line and Unicode code point column, end exclusive; either position can be null
for project or I/O errors. For example: `python -m sakust check examples/ledger --json`.

To run the complete test suite:

```powershell
py -3.12 -m unittest discover -s tests -v
py -3.12 tools/check_course.py
py -3.12 benchmarks/verify.py
```

`build.ps1` runs the Python test suite. Set `SAKUST_ZIG` and install Node 22 and
the Python package `wasmtime==51.0.0`
for the optional cross-target tests. `tools/check_linux.py` runs separate
QEMU guest checks with matching Alpine assets; see the [reference](docs/reference.ru.md).

```powershell
powershell -ExecutionPolicy Bypass -File .\build.ps1
```

## Hello world

```sakust
func main() -> Int {
    let language = "Sakust";
    print("Hello, " + language + "!");
    return 0;
}
```

The compiler supplies a native entry point that calls Sakust's `main`. The
source function takes no arguments and returns either `Int` (used as the
process exit code) or `Unit` (which produces process exit code `0`).

## Projects and tests

```powershell
py -3.12 -m sakust init demo
py -3.12 -m sakust init util --lib
py -3.12 -m sakust run demo
py -3.12 -m sakust check examples/series
py -3.12 -m sakust test examples/series --filter summary --timeout 10
py -3.12 -m sakust test examples/metrics
```

An application starts in `src/main.sak`, a library in `src/lib.sak`. Check,
test, run, build and emit-c accept a file, project directory or `sakust.toml`.
Libraries support check and test directly. The [metrics manifest](examples/metrics/sakust.toml)
links a local [statistics library](examples/series/src/lib.sak) by relative path
and version. Use `import series;` for its library and `import ledger.stock;`
for `src/stock.sak` inside `ledger`. Packages see their direct dependencies only.

Run `python -m sakust lock examples/metrics` after reviewing changes to its
manifest or dependencies. Commit the lock file. It pins the root manifest
and the transitive dependencies' versions, manifests and source bytes, including
line endings. It neither downloads packages nor pins your own application code.

Write `func test_name() { assert(condition, "message"); }` in the entry file
or an imported module of the root package. A standalone file needs no `main`
for `test`. The runner compiles once and runs each matching test in its own
process, without invoking `main`. Tests have no parameters, type parameters
or return value. A failure, a timeout (default 30 seconds per test), or no
matches gives status 1. Dependency tests run in their own package.

`python -m sakust test examples/series --cache-dir DIR --filter summary`
uses the same private native build cache described above. Test executables
live under `DIR/tests`, separate from regular programs. Filters that select
the same tests in the same order can reuse a build. Every invocation runs
the selected tests again in fresh processes with the current `--timeout`.
Test results are never cached. C adapters supplied with `--link-c` always
trigger a fresh native build.

### Fetch an exact package release

With Sakust installed, these commands work outside the checkout. Pick a new
output directory. The default [public catalog](registry/index.json) on GitHub
includes `series`, `metrics`, `ledger`, `ledger_db`, `inventory_api`, `outbox` and `order_release`.

```powershell
python -m sakust search metrics
python -m sakust fetch metrics@0.1.0 -o daily --sha256 5810c8267d16dc15336a2071a2d2b6cd62aa8f29fe373c9801978aa94af9a3ab
python -m sakust test daily/vendor/series
python -m sakust test daily
'{"group":"east","value":7}' | python -m sakust run daily
```

Expect `{"group":"east","count":1,"min":7,"max":7,"mean":7}`. The archive
contains the exact `series` sources used by `metrics`. Only `search` and
`fetch` contact the catalog. For offline use, add `--registry registry` to
those commands from the checkout. `search --json` includes archive sizes and
digests. Supply a SHA-256 from a trusted record to pin the download independently
of the catalog. Review code before running programs or tests.

To share a project, publish into your own directory, then copy the directory
or serve it over HTTPS. A release includes its description and is immutable.
Publishing requires hard links; `publish` never uploads anything.

```powershell
python -m sakust publish daily --registry team --description "Daily readings"
python -m sakust search readings --registry team --json
python -m sakust fetch metrics@0.1.0 --registry team -o received
```

See [chapter 41](course/41-registry.md) for a library consumer, version
changes and recovery. From a checkout, run `python tools/check_registry.py`
to compare the catalog with the examples and verify a 4,096-row report against
Python. Add `--public` to fetch the same releases from GitHub.

### Send a project without its checkout

Copying `examples/inventory_api` alone loses two sibling libraries. Ship the
checked sources and their dependency graph together:

```powershell
python -m sakust pack examples/inventory_api -o build/shop.sakpkg
python -m sakust inspect build/shop.sakpkg
python -m sakust unpack build/shop.sakpkg -o build/shop
python -m sakust test build/shop/vendor/ledger
python -m sakust test build/shop/vendor/ledger_db
python -m sakust test build/shop
python -m sakust build build/shop
```

`pack` defaults to `build/NAME-VERSION.sakpkg` in the project. It checks the
root lock and all `.sak` files under each package's `src`, including unused
modules. `inspect --json` reports the root, versions, dependencies, source
digests and archive SHA-256. Both `inspect` and `unpack` accept `--sha256 HEX`
to compare against a digest supplied by the sender. Use a **new** destination:
`unpack` creates local manifests and locks, checks the result, then renames it
into place. Repacking preserves the archive bytes even at a different path.

The bundle carries Sakust sources. Supply the compiler, input files, database
and any C adapters separately. The [CI artifact](https://github.com/hristoforzxc/Sakust/actions/workflows/check.yml)
includes nine `.sakpkg` examples in `dist/`, the offline `registry/`, the wheel, VSIX and `SHA256SUMS`.
See [chapter 30](course/30-bundles.md) for standalone libraries and a worked
example of checking a delivery before using it.

## Language reference

### Functions

```sakust
func add(left: Int, right: Int) -> Int {
    return left + right;
}

func greet(name: String) {
    print("Hello, ");
    print(name);
}
```

Functions can be recursive and may call any declaration in the same file.
Parameters always have explicit types. A missing return annotation means
`Unit`. `Unit` functions may use `return;` or reach the end of their body. A
function that returns another type cannot reach the end of its body. A literal
`while true` with no reachable `break` targeting that loop satisfies this rule:
execution either returns or keeps iterating. A `break` in an inner loop exits
only that loop. Both arms of `if` count even for constant conditions. `for`
and other `while` conditions may run zero times. `return expression;` and
`return;` both require a semicolon.

### Generic functions

Declare type parameters after the function name. Sakust infers them from the
arguments at each call, including the element types of nested arrays:

```sakust
func first_or<T>(values: Array<T>, fallback: T) -> T {
    if len(values) == 0 {
        return fallback;
    }
    return values[0];
}

func main() {
    let empty: Array<String> = [];
    print(first_or([42, 7], 0));       // 42
    print(first_or(empty, "ready"));   // ready
}
```

Every type parameter must occur in the signature. A function can declare
several, as in `func second<A, B>(a: A, b: B) -> B { return b; }`. Each one
stands for a single non-`Unit` type. For example, `first_or([1], "none")`
fails at `"none"` because the first argument already fixed `T` to `Int`.

The checker validates the body even if the function is never called. It allows
indexing `Array<T>` and returning a `T`, but rejects `x + x` for an unconstrained
`x: T`. Use `T: Number` for all integers and `Float`, `T: Ordered` to also admit
`String` for ordering, or `T: Equatable` for equality on those types, `Bool`
and `Bytes`. Specify the full list for return-only parameters and to give
empty collections a type: `std.queue.empty<String>()`, `first_or<Int>([], 0)`.
The root `main` cannot be generic.

Use `pub` to export a generic function. Calls such as `common.identity(42)`
follow the same import rules as other calls. The compiler generates one native
function per declaration and distinct set of inferred type arguments. Recursive
calls can reuse a specialization; cycles that keep wrapping a type in more
arrays are rejected.

### Modules and visibility

Outside a package, imports are relative to the root source directory.
`std.*` always comes from the compiler's own library. Dotted paths map to directories, so
`import math.stats;` loads `math/stats.sak`. Imported modules are loaded
recursively, and a missing file or cyclic import is reported at the import site.

Functions are private to their module by default. Mark a function `pub` to make
it callable from an importing module. Calls to imported functions use the full
module path:

```sakust
// math.sak
pub func double(value: Int) -> Int {
    return value * 2;
}
```

```sakust
// main.sak
import math;

func main() -> Int {
    print(math.double(21));
    return 0;
}
```

Each module has its own function namespace, so different modules may declare
functions with the same name. The native backend emits distinct C symbols for
those functions.

An imported module can export a function with a built-in name. For example,
if `stats.sak` declares `pub func len(x: Int) -> Int { return x + 1; }`,
`stats.len(2)` returns `3` and `len("abcd")` still counts four bytes. Use the
full name for callbacks too, as in `array_map([2], stats.len)`. Inside `stats`,
`len` still means the built-in. For recursion or reuse within the module,
put the implementation in a helper with a different name. Private functions
and functions in the program entry file cannot redeclare a built-in.

### Variables, scopes, and conversion

- `let value = expression;` declares an immutable local.
- `var count: Int = 0;` declares a mutable local.
- An optional annotation can also be used on `let`.
- Initializers are mandatory. The initializer's type is inferred if no
  annotation is present.
- `name = expression;` reassigns a mutable local of exactly the same type.
- Parameters and locals share their function's outer scope. `{ ... }` creates a
  nested scope; nested scopes may shadow an outer name, but declaring the same
  name twice in one scope is an error.
- Values of different numeric types require an **explicit conversion**. For
  example, `to_int(1.5)` truncates towards zero and checks the signed 64-bit
  range. Use `to_float(1)` for the reverse direction. A fixed-width integer
  widens exactly with `to_int`. Use `to_u8(n)` to check an `Int` and store it
  in one byte or `try_to_u8(n)` to handle an out-of-range value yourself.
  Each of the six widths and signs below has the same pair of conversions.
- Variables and parameters cannot have type `Unit`.

`Array<T>` is a heap-backed, shared collection parameterized by its element
type. `T` can be any supported non-`Unit` value type, including primitive,
struct, and nested array types. Array bindings follow the same `let`/`var` rule
as scalar bindings: `let` prevents rebinding and element mutation, while `var`
permits both. Functions with `Array<String>` or generic `Array<T>` parameters
can mutate the shared collection passed to them.

```sakust
func increment_first(values: Array<Int>) {
    values[0] = values[0] + 1;
}

func main() -> Int {
    var values: Array<Int> = [10, 20];
    push(values, 30);
    increment_first(values);
    print(values[0]);
    print(len(values));
    print(pop(values));
    return 0;
}
```

Array literal elements must all have the same type. An empty literal `[]`
defaults to `Array<Int>` unless the binding supplies an array type, as in
`var names: Array<String> = [];`. Indexes are checked at runtime and produce
exit status `70` with a diagnostic when they are negative or outside the array.
`push` and `pop` mutate the shared array; popping an empty array is also a
runtime error.

`array_filled(n, value)` creates an array of length `n`. Both arguments run
once, from left to right, even when `n` is zero. Each element gets a copy
of the value. Nested arrays and maps still share their backing storage.
For example, `var data: Array<U8> = array_filled(4096, 0);` gives you a
mutable 4 KiB buffer. Use `bytes_from(data)` for an independent snapshot.
When you are done writing, `take_bytes(data)` returns immutable bytes and
empties that same array, including all aliases. You can reuse the array
immediately. The runtime can transfer its storage to the result, or copy a
small payload to avoid retaining a large unused reservation.

Use `copy_into(dest, at, source, start, count)` to replace existing elements
without resizing. It checks both ranges before writing. Offsets and counts are
in elements. Nested arrays and maps retain their shared storage. For example,
`copy_into(data, 1, data, 0, len(data) - 1)` shifts a nonempty array one
place to the right. The first element remains in place.

Use `append_from(dest, source, start, count)` to grow a mutable array by a
checked range of elements. For example, `append_from(a, a, 0, len(a))`
duplicates the current contents, even when the backing storage moves.
Both range operations accept an immutable `Bytes` source for an `Array<U8>`
destination. An empty range may start just past the last element.

For a binary request on a pipe, call `try_read_chunk(n)` with the exact number
of bytes expected. Check `ok` before using `value`, then check its length to
detect a truncated request. Reply with `write_stdout_bytes` and `flush_stdout()`
before waiting for the next request. See the [streaming exercise](course/52-storage.md).

`Map<K,V>` takes `String`, `Bool` or any integer type as its key. A literal such as `{"tea": 2}`
infers both types. Supply a type for `{}`. `m[k]` fails on a missing key;
`has(m,k)` tests for presence and `get_or(m,k,default)` evaluates the default
even on a hit. Replacing an entry keeps its place. Collection bindings are
shallow: another writable alias can change the contents seen through `let`.

### Structs

Structs are value types. Fields have explicit types, and struct literals must
initialize every field exactly once. Structs can contain other non-recursive
struct types and can be passed to or returned from functions:

```sakust
struct Point {
    x: Int;
    y: Int;
}

struct Segment {
    start: Point;
    end: Point;
}

func moved(point: Point) -> Point {
    return Point { x: point.x + 1, y: point.y };
}

func main() -> Int {
    var segment = Segment {
        start: Point { x: 2, y: 3 },
        end: Point { x: 8, y: 9 }
    };
    segment.start.x = 4;
    let shifted = moved(segment.start);
    print(shifted.x);
    return 0;
}
```

Field reads can be chained. A field assignment requires a mutable `var` at the
root of the field path; `let` values and immutable parameters cannot be changed.
Struct literals evaluate their field expressions from left to right. Public
structs declared with `pub struct` are available to modules that import their
module. A unique imported name can be used unqualified; a module-qualified name
such as `geometry.Point` disambiguates same-named types. Private structs remain
local to their declaring module. Recursive by-value layouts are rejected; a
struct may contain `Array<Int>`, whose backing storage remains shared. Generic
structs use explicit arguments: `struct Box<T> { value: T; }` and
`Box<String> { value: "tea" }`. Recursion through a collection handle such
as `Array<Node<T>>` is finite; infinitely expanding type arguments are rejected.

### Enums and exhaustive match

```sakust
import std.option;
import std.result;

enum Reading { Missing; Value(Int); Invalid(String); }

func read(rows: Map<String, String>, key: String) -> Reading {
    match std.option.get(rows, key) {
        None { return Reading::Missing; }
        Some(text) {
            match std.result.integer(text) {
                Ok(n) { return Reading::Value(n); }
                Err(reason) { return Reading::Invalid(reason); }
            }
        }
    }
}

func main() {
    let rows = {"tea": "0", "milk": "?"};
    for key in ["tea", "coffee", "milk"] {
        match read(rows, key) {
            Value(n) { print(n); }
            Missing { print("absent"); }
            Invalid(reason) { print(reason); }
        }
    }
}
```

This prints `0`, `absent` and `invalid decimal Int` on separate lines. A variant
has either no payload or one typed value (use a struct for several fields).
`match` is a statement. It evaluates the subject once, requires one arm per
variant and binds the payload to an immutable name inside that arm only. Adding
a variant makes every incomplete `match` fail at check time. Use `pub enum` to
export a type. Give all type arguments in an explicit constructor. If the
context already supplies the enum type, start the constructor with `::`.

[std.option](sakust/std/option.sak) provides `Option<T>::Some(value)` and
`Option<T>::None`, safe array lookup `at`, map lookup `get` and eager `unwrap_or`.
[std.result](sakust/std/result.sak) provides `Result<T, E>::Ok(value)` and
`Result<T, E>::Err(error)`, checked `integer` and `decimal` conversions and
`collect` for an array of results. It returns the first error in input order or
all values, including an empty array for empty input. Qualify `std.result.Result`
if `std.json.Result` or `std.sqlite.Result` is also in scope. See [the inventory parser](examples/ledger/src/lib.sak)
and [its three callers](course/29-enums.md).

### Passing an error to the caller

```sakust
import std.result;

func percent(text: String) -> Result<String, String> {
    let n = std.result.integer(text)?;
    if n < 0 || n > 100 { return ::Err("outside 0..100"); }
    return ::Ok(str(n) + "%");
}

func main() {
    for input in ["0", "oops", "125"] {
        match percent(input) {
            Ok(label) { print(label); }
            Err(problem) { print(problem); }
        }
    }
}
```

The output is `0%`, `invalid decimal Int`, then `outside 0..100`. The `?`
evaluates its operand once. `Ok(n)` gives the expression an `Int` value.
`Err(reason)` exits `percent` with the same error. The function can change the
success type, but the error types must match. `Option` works the same way with
`Some` and `None`. An early return runs registered `defer` calls in reverse order.
For a standalone binding, use `let x: Option<Int> = ::None;` after importing
`std.option`. `let x = ::None;` lacks an expected type. See
[the exercises](course/32-propagation.md) for nested results and cleanup.

### Types, operators, and output

| Type | Meaning in Sakust |
| --- | --- |
| `Int` | Signed 64-bit integer. |
| `U8`, `U16`, `U32` | Unsigned integers with 8, 16 or 32 bits, respectively. |
| `I8`, `I16`, `I32` | Signed integers with 8, 16 or 32 bits, respectively. |
| `Float` | 64-bit floating-point value, represented as C `double`. |
| `Bool` | `true` or `false`. |
| `String` | Immutable, validated UTF-8, without NUL. |
| `Bytes` | Immutable arbitrary bytes, including zero. |
| `Map<K,V>` | Insertion-ordered, shared key/value collection. |
| `Array<T>` | Heap-backed shared collection whose elements have one statically checked value type. |
| Struct type | Named value with explicitly typed fields. |
| `Unit` | Function with no return value. |

All binary operators associate from left to right. Precedence, highest to
lowest, is postfix `[]`/`.`/`?`, unary `!`/`-`, `*`/`/`/`%`, `+`/`-`, `<`/`<=`/`>`/`>=`, `==`/`!=`,
`&&`, `||`. Parentheses override precedence.

- Integers and `Float` support `+`, `-`, `*` and `/` with two operands of the
  same type. `%` takes two integers of the same type.
- Integer arithmetic checks each result against its type's range. Overflow,
  division by zero and remainder by zero stop the program with a diagnostic
  on standard error and exit status `70`. The minimum signed integer modulo
  `-1` gives `0`. Widen before adding if the sum needs more bits.
- `Float` operations never convert between numeric types: both operands must
  already be `Float`. A decimal point or exponent such as `2.0` or `2e3` makes
  a floating-point literal.
- The driver checks a `main` result against the host C `int` range. Use small
  nonnegative exit codes for portable shell behavior.
- `<`, `<=`, `>` and `>=` compare two numbers or two strings of the same type.
  `==` and `!=` also accept matching `Bool` and `Bytes` operands. Strings compare
  UTF-8 contents exactly, without Unicode normalization.
- `&&` and `||` require two `Bool` operands and use short-circuit evaluation.
  Function arguments and ordinary binary operands evaluate left to right.
  Unary `!` requires `Bool`. Unary `-` requires a number.
- `print(value);` accepts a number, `Bool` or `String` and writes
  its value followed by a newline to standard output. It returns `Unit`, so it
  is a statement rather than a value-producing expression.

An integer literal defaults to `Int`. When its context supplies a fixed-width
integer type, the literal must fit that type. For example, `let x: I8 = -128;`
is valid and `let y: U8 = 256;` fails at compile time. Array indices, lengths
and range bounds use `Int`. See [chapter 52](course/52-storage.md) for the
ranges and a chat example. Fixed-width integers, `byte_array` and `array_filled`
are available on `main` after 0.3.0.

`Float` literals must be finite.
Supported string escapes are `\n`, `\r`, `\t`, `\\`, and `\"`. A `String`
literal containing NUL is rejected. Construct binary data with `bytes_from([0, 255])`.
`+` concatenates strings or byte sequences of the same type.

### Control flow and comments

```sakust
func main() -> Int {
    var count = 0;
    while count < 3 {
        count = count + 1;
    }

    if count == 3 {
        print("finished");
    } else {
        print("unfinished");
    }
    return 0;
}
```

`if` and `while` conditions require `Bool`. Their bodies use braces; `else` is
optional and accepts another `if` or a braced block. Use `//` for a line comment and
`/* ... */` for a block comment. Semicolons are required after declarations,
assignments, expression statements, `defer`, `return`, `break` and `continue`.

`defer f(x);` evaluates the arguments now, left to right, and calls `f` on
exit from the current block. Later registrations run first. A loop body has
its own block per iteration. `return` evaluates its result before cleanup;
`break` and `continue` leave only the scopes inside the nearest loop.
Capturing an array or map keeps a reference to the same storage. Cleanup
discards the call's result. Check a commit explicitly. Runtime errors
terminate the process without unwinding pending calls.

Use a half-open integer range with `for`. The loop variable is an immutable
`Int` visible only inside the loop body. `break` exits the nearest loop and
`continue` starts its next iteration.

```sakust
func main() -> Int {
    var total = 0;
    for index in 0..10 {
        if index == 3 {
            continue;
        }
        if index == 8 {
            break;
        }
        total = total + index;
    }
    print(total);
    return 0;
}
```

`for item in items` visits array elements, map keys or unsigned bytes of a
`String` or `Bytes`. `for key, value in m` visits map pairs. For other collections,
`for i, item in items` adds a zero-based `Int` index. Both names are immutable.
For a string the index is a UTF-8 byte offset. For `words(s)` or `lines(s)` it
counts words or lines. Ranges take one name. The loop evaluates the collection
once and captures its initial length. Updates to unvisited
slots are visible; appends do not extend the loop. A removed slot can cause a
bounds error. Direct loops over `words(s)` and `lines(s)` stream views of `s`.

### Built-in standard library

The compiler provides small, typed native primitives without a foreign
language wrapper:

| Function | Type | Behavior |
| --- | --- | --- |
| `print(value)` | Number, `Bool` or `String` → `Unit` | Writes the value and a newline. |
| `to_int(value)` | Fixed-width integer or `Float` → `Int` | Widens an integer or truncates a floating-point value towards zero. |
| `to_u8(n)`, `to_i8(n)`, `to_u16(n)`, `to_i16(n)`, `to_u32(n)`, `to_i32(n)` | `Int` → corresponding integer | Checks the range. Prefix with `try_` for a result with `ok`, `value` and `error`. |
| `flush_stdout()` | `() → Unit` | Flushes buffered output before waiting for a peer. A flush failure is a runtime error. |
| `len(value)` | `String`, `Bytes`, `Array<T>` or `Map<K,V>` → `Int` | Bytes or element count. |
| `bytes_from(xs)` | `Array<U8>` or `Array<Int>` → `Bytes` | Copies the bytes. Each `Int` must be in 0…255. |
| `copy_into(dest, at, source, start, count)` | `Array<T>, Int, Array<T>, Int, Int → Unit` | Overwrite a checked range of a mutable array. Overlap is safe. A destination of type `Array<U8>` also accepts `Bytes` as the source. |
| `append_from(dest, source, start, count)` | `Array<T>, Array<T>, Int, Int → Unit` | Append a checked range. The two arrays may be the same. An `Array<U8>` destination can also read from `Bytes`. |
| `try_read_chunk(n)` | `Int → BytesResult` | Wait for 1 to 16,777,216 bytes from stdin, EOF or an error. A short final chunk is valid. A successful empty chunk means EOF. |
| `take_bytes(xs)` | mutable `Array<U8>` variable → `Bytes` | Returns its contents and empties the shared array. |
| `byte_array(data)` | `Bytes` → `Array<U8>` | Copies the bytes into a mutable array. |
| `byte_at(value, index)` | `String` or `Bytes`, `Int` → `Int` | Unsigned byte at a checked zero-based index. |
| `arg_count()` | `() → Int` | Returns the count of command-line arguments passed to the program. |
| `arg_at(index)` | `Int → String` | Returns a zero-based command-line argument as UTF-8; an invalid index is a runtime error. |
| `read_text(path)` | `String → String` | Reads a UTF-8 text file from a UTF-8 path; missing files, invalid UTF-8, and NUL bytes are runtime errors. |
| `write_text(path, value)` | `String, String → Unit` | Creates or replaces a UTF-8 text file at a UTF-8 path. |
| `try_read_text(path)` | `String → IoResult` | Returns a typed result with `ok`, `value`, and `error` fields instead of terminating for file I/O and UTF-8 content errors. |
| `try_write_text(path, value)` | `String, String → IoResult` | Returns a typed result; `value` is an empty string and `error` is populated on failure. |
| `abs(value)` | `Int` → `Int` | Checked absolute value. |
| `min(left, right)` | `Int, Int` → `Int` | Returns the smaller integer. |
| `max(left, right)` | `Int, Int` → `Int` | Returns the larger integer. |
| `sqrt(value)` | `Float` → `Float` | Checked non-negative square root. |
| `array_filled(n, value)` | `Int, T` → `Array<T>` | Makes `n` copies. The length must be nonnegative. |
| `push(values, value)` | `Array<T>, T` → `Unit` | Appends a value of the array's element type. |
| `pop(values)` | `Array<T>` → `T` | Removes and returns the last element. |
| `reserve(values, capacity)` | `Array<T>, Int` → `Unit` | Reserves native capacity before repeated appends. |
| `clear(values)` | `Array<T>` → `Unit` | Sets length to zero and retains capacity. |

See [the API reference](docs/reference.ru.md) for `slice`, `copy_text`,
`words`, `lines`, `split`, `join`, `replace`, `str`, `float_text`, the `try_*`
results, line limits, binary streams, conversions and the `std.*` modules.

## Timestamps and deadlines

Store Unix milliseconds with the event. Use a monotonic clock to decide
whether there is time for another attempt. A deadline is local to a run.

```sakust
import std.datetime;
import std.time;

func main() {
    let stamp = std.datetime.format_utc(std.time.unix_ms());
    assert(stamp.ok, stamp.error);
    print(stamp.value);
    let deadline = std.time.after_ms(10);
    std.time.sleep_ms(15);
    print(std.time.remaining_ms(deadline));
}
```

The last line is `0`. `std.datetime.parse_rfc3339` reads years 0001–9999
with an explicit `Z` or signed `HH:MM` offset and up to three fractional digits.
For example, `1970-01-01T00:59:59.999+01:00` represents `-1` millisecond.

## Reusing a file buffer

[Copy a file](examples/copy_file.sak) with a fixed amount of working memory.

```powershell
python -m sakust run examples/copy_file.sak -- examples/metrics/records.jsonl build/records.jsonl
```

Allocate a mutable `Array<U8>` once. Each call to
`std.fs.read_into(reader, buffer, offset, limit)` fills up to `limit` bytes
without resizing the array. Check `ok` first, then `done`. Use only the `count`
bytes from this read, especially on the last block. Pass the same range to
`std.fs.write_from(writer, buffer, offset, count)` before reusing the buffer.
The example closes the reader before publishing so it can copy a file in place.

To retain part of each block, use `append_from` on a second array. The
[buffered example](examples/buffered_views.sak) reserves space for the
selected ranges and turns them into immutable bytes with `take_bytes`.

## Publishing a complete file

```powershell
python -m sakust build examples/jsonl_file.sak -o build/jsonl_file.exe
.\build\jsonl_file.exe examples/metrics/records.jsonl build/values.jsonl /value
Get-Content build/values.jsonl
```

The result contains `13.25`, `-2` and `8.75`, each followed by LF. Unlike
`jsonl_get` on stdout, `jsonl_file` only replaces the destination after every
record succeeds. It reads up to 65,536 bytes per line. The input and output
may name the same file. An empty input publishes an empty file.

```sakust
import std.fs;

func save(path: String, rows: Array<String>) -> String {
    let w = std.fs.stage(path);
    if !w.ok { return w.error; }
    defer std.fs.discard(w.value);
    for row in rows {
        let s = std.fs.text(w.value, row + "\n");
        if !s.ok { return s.error; }
    }
    return std.fs.commit(w.value).error;
}
```

`commit` flushes and closes the sibling temporary file, then requests one
replacement (`rename` or `MoveFileExW`). It consumes the writer on either
outcome. The deferred discard can only remove an uncommitted file. Use a
stable directory and a filesystem supporting same-directory replacement.
This does not preserve destination metadata, coordinate competing writers
or guarantee durability after power loss. [File API](docs/reference.ru.md#stdfs).

## Find a delimiter or replace a byte sequence

```sakust
import std.search;

func main() {
    let packet = bytes_from([65, 0, 66, 0]);
    print(std.search.byte(packet, 0, 2));
    print(std.search.find("чай=12", "="));
}
```

This prints `3` and `6`. Both positions count bytes from zero. A missing match
returns `-1`. For a sequence spanning reads, use `std.search.compile` once and
pass the cursor returned by `feed` into the next call. Each call refills the
output array with absolute starts of matches completed in that block.

```bash
python -m sakust run examples/replace_file.sak -- examples/stock/after.jsonl stock-copy.jsonl tea green 1024
```

This creates or replaces `stock-copy.jsonl` and prints `1`. The command treats
the two text arguments as literal UTF-8 byte sequences. It leaves all other bytes
intact, including NUL and invalid UTF-8. Matches are non-overlapping. The last
argument limits the entire output in bytes. Use the same input and output path
for in-place replacement. A limit or read error leaves the old file intact.
The [publication rules](#publishing-a-complete-file) apply even with zero matches.
Use `std.rewrite.file` with `Bytes` to handle arbitrary binary patterns and
replacements. [API](docs/reference.ru.md#stdsearch) · [Benchmarks](benchmarks/README.md#binary-file-replacement).

## Calculate a fee for each payment

`std.money.Amount` stores signed hundredths in an `Int`. Pick one currency
with two decimal places. `parse`, `add`, `subtract`, `multiply` by a whole
quantity and `basis_points` return `Result<Amount, String>`. `format` always
prints two decimal places. A basis point is 0.01%; `125` means 1.25%.

```sakust
import std.money;
import std.result;

func payout(text: String) -> Result<std.money.Amount, String> {
    let amount = std.money.parse(text)?;
    let fee = std.money.basis_points(amount, 125)?;
    return std.money.subtract(amount, fee);
}

func main() {
    match payout("1.20") {
        Ok(value) { print(std.money.format(value)); }
        Err(reason) { eprint(reason); }
    }
}
```

The fee is exactly 1.5 cents. The nearest even cent is 2, so this prints
`1.18`. For a CSV file, keep each payment or refund on its own record:

```powershell
python -m sakust build examples/settle_csv.sak -o build/settle.exe
@('id,amount','007,0.40','007,0.40','"north,1",2.40','r,-1.20') | .\build\settle.exe - build/paid.csv 125
Get-Content build/paid.csv
```

The JSON summary gives `amount` of `2.00`, `fee` of `0.01` and `net` of `1.99`.
Applying the fee once to the total would charge `0.02`. Each row counts,
even if the ID repeats. Use whole basis points from 0 to 10000. Input amounts
accept an optional sign, digits and an optional dot with one or two digits.
Whitespace, exponents and extra decimal places are errors. The command checks
each running total and limits input and output records to 65,536 bytes each.
It publishes `id,amount,fee,net` after the entire input succeeds. A failed
conversion preserves the old destination. [Worked example](course/42-money.md)
and [comparison with Python Decimal](benchmarks/README.md#payment-fees).

## Reconcile two ordered CSV files

Use the `paid.csv` above as the expected payouts. Both inputs must be sorted
by the UTF-8 bytes of the decoded `id` field. Adjacent payments and split
transfers for the same ID are added on their respective sides.

```powershell
python -m sakust build examples/reconcile_csv.sak -o build/reconcile.exe
@('id,net','007,0.80','"north,1",2.36','r,-1.18') | Set-Content -Encoding ascii build/bank.csv
.\build\reconcile.exe build/paid.csv build/bank.csv build/issues.csv
$LASTEXITCODE
Get-Content build/issues.csv
```

This exits `3` and reports `"north,1",2.37,2.36,different`. A missing transfer
leaves the actual field empty; a real zero is `0.00`. Exit `0` publishes a
header-only report. Exit `1` preserves the previous report after a data or I/O
error. Exit `2` means incorrect usage. Check the exit code before reading a
possibly stale report. The command validates `amount = fee + net` per row and
compares totals by ID. It cannot identify individual transfers within a group.
[Walkthrough](course/43-reconcile.md) · [Measured comparison](benchmarks/README.md#ordered-payout-reconciliation).

## Sort a CSV file stably before reconciliation

If payouts or bank statements arrive out of order, sort them by the decoded
UTF-8 bytes of a column while keeping equal keys in their original sequence:

```powershell
python -m sakust build examples/sort_csv.sak -o build/sort_csv.exe
@('id,net','7,0.01','2,1.97','"007",0.70','007,0.08') | .\build\sort_csv.exe - build/bank.csv id
Get-Content build/bank.csv
```

`sort_csv INPUT|- OUTPUT COLUMN` prints `{"rows":4}` after validating and
publishing the output, supports in-place replacement, preserves multiline quoted
fields and strips a leading UTF-8 BOM. It uses a temporary SQLite `WITHOUT ROWID`
table on native Windows and Linux (`winsqlite3` / `libsqlite3`, SQLite 3.24.0+)
and is rejected on WASI and Zig static cross-builds. Input and re-encoded output
records are limited to 65,536 bytes each. Exit codes: `0` published, `1` data or
I/O error (previous output preserved), `2` usage.
[Walkthrough](course/44-sort-csv.md) · [Measured comparison](benchmarks/README.md#stable-csv-sorting).

## Stream CSV into JSON Lines

```powershell
python -m sakust build examples/csv_to_jsonl.sak -o build/csv_to_jsonl.exe
@('id,note','007,"tea, green"','008,null') | .\build\csv_to_jsonl.exe - build/shop.jsonl
Get-Content build/shop.jsonl
```

```jsonl
{"id":"007","note":"tea, green"}
{"id":"008","note":"null"}
```

`csv_to_jsonl INPUT.csv|- OUTPUT.jsonl` takes a UTF-8 file or stdin. Use
distinct input and output paths with the indicated lowercase suffixes.
Column names must be unique and nonempty. Each data row must have the
header's width. Values stay strings, including empty fields and numbers.
Both the source record and the encoded JSON object have a 65,536-byte limit,
excluding the final line ending. A bad record leaves the old file intact.
A header alone publishes an empty file. The result feeds `jsonl_dir` below.

`std.csv_stream.next` reads one logical record from stdin or a borrowed
`std.fs.Reader`. It preserves CR, LF and CRLF inside quoted fields. The
`csv_totals [FILE|-]` example now keeps one record and one total per distinct
group, with a 16 MiB input limit per record. It prints only after validating
the entire input. [Exercises](course/34-streaming-csv.md) · [Memory check](benchmarks/csv_memory.py).

### Group more names than fit in a map

```powershell
python -m sakust build examples/csv_totals_db.sak -o build/csv_totals_db.exe
@('group,amount','007,4','7,1','007,-2') | .\build\csv_totals_db.exe - build/totals.csv
Get-Content build/totals.csv
```

```csv
group,amount
007,2
7,1
```

`csv_totals_db INPUT.csv|- OUTPUT.csv` uses `std.sqlite.open_temporary()` on
native Windows and Linux with SQLite 3.24.0 or newer. SQLite manages the cache
and any temporary storage. The program reads up to 32 groups per query, in
first appearance order. Each input and output record must fit in 65,536 bytes
before its terminator. Every signed sum must fit in `Int`, including intermediate
values. The program accepts the same path twice for in-place grouping. A successful
run then replaces the original rows with their totals. Use a different output
path to retain the original data. Exit codes: 0 published, 1 data or I/O error,
2 usage. [Worked example with overflow and recovery](course/35-csv-sqlite.md).

For repeated writes, call `std.sqlite.prepare_exec(db, sql)` once. Check
`prepared.ok`, then pass `prepared.value` and a complete array of parameters to
`std.sqlite.execute` for each row. Check every returned `Status`. A call to
`std.sqlite.finalize` releases that statement and invalidates its copies.
Transaction boundaries remain explicit. Use `query` for statements returning
rows. [Batch import and retry](course/36-prepared-sql.md) · [Benchmark](benchmarks/csv_sqlite.py).

## Merge a folder of JSON Lines files

For a scheduled job, run `jsonl_dir --env`. Set `SAKUST_JSONL_INPUT` to the
input directory and `SAKUST_JSONL_OUTPUT` to the destination `.ndjson` path.
An absent or empty `SAKUST_JSONL_POINTER` selects whole documents. Positional
arguments keep their existing behavior and ignore these settings. Configuration
errors for the paths return 2. A missing field in a record returns 1 and leaves
the last published report intact. See [the environment lab](course/38-environment.md).

In your own program, `import std.env;` and call `std.env.get(name)`. Check `ok`
for errors, then `found` to distinguish an absent variable from an empty `value`.
Read settings before starting workers. A WASI host supplies its own environment.

```powershell
python -m sakust build examples/jsonl_dir.sak -o build/jsonl_dir.exe
.\build\jsonl_dir.exe examples/metrics build/values.ndjson /value
Get-Content build/values.ndjson
```

This prints `13.25`, `-2`, `8.75` on separate lines. The command processes
regular `.jsonl` files in one directory, preserving record order within each
file. The suffix is case-sensitive. It skips links and subdirectories. Use
an unchanged input directory: listing names and opening files are separate operations.
`std.dir.list` accepts up to 65,536 children including ignored entries. The
line limit is 65,536 bytes. No matching files is an error; matching empty
files produce an empty report. A bad record leaves the old report intact.
Output must end in `.ndjson` so a rerun excludes its own output. Exit codes:
`0` published, `1` processing failed, `2` incorrect arguments. Keep
`jsonl_file.sak` next to `jsonl_dir.sak` when building from copied sources.
[Exercise with a late error](course/33-directories.md).

## Persisting inventory with SQLite

```powershell
python -m sakust build examples/ledger_db -o build/ledger_db.exe
Get-Content examples/ledger/events.jsonl | .\build\ledger_db.exe build/stock.db
Get-Content examples/ledger/events.jsonl | .\build\ledger_db.exe build/stock.db
```

With a fresh database both runs report `coffee: 3` and `tea: 5` as JSON Lines.
The command reads up to 10,000 input records before taking a writer lock. It
commits the balances and event IDs together, then prints its own snapshot.
Conflicting IDs or invalid balances reject the entire batch. An empty input
prints the saved balances. [Chapter 21](course/21-sqlite.md) shows how to
test rollback and what a lost acknowledgement means.

## Reading JSON over HTTP

Run `python tools/course_api.py` in one terminal. In a second terminal run:

```powershell
python -m sakust run examples/fetch_json.sak -- "http://127.0.0.1:8765/stock?item=%D1%87%D0%B0%D0%B9%20%2B%20%D0%BA%D0%BE%D1%84%D0%B5" /stock
```

Expected output: `5`. The client accepts up to 1 MiB and waits up to 5000 ms
for the transfer. It requires a 2xx response, validates UTF-8 and JSON, and
prints the selected subtree without rounding its numbers. Stop the server
with Ctrl+C. [Chapter 22](course/22-http.md) also covers JSON POST and short reads.

```sakust
import std.http;
import std.url;

func main() -> Int {
    let part = std.url.encode_component("чай + кофе");
    let r = std.http.get(arg_at(0) + "/stock?item=" + part, 4096, 3000);
    if !r.ok { eprint(r.error); return 1; }
    if !std.http.success(r) { eprint("HTTP " + str(r.status)); return 1; }
    write_stdout_bytes(r.body);
    return 0;
}
```

Pass `http://127.0.0.1:8765` as the first program argument. `r.ok` means the
transfer completed, including for 404 or 500. The client does not follow
redirects. On transfer failure it exposes no partial body.

## Serving the same inventory over HTTP

Use the `build/stock.db` from the SQLite example above. Start the server in
one terminal, then run the client in another:

```powershell
python -m sakust run examples/inventory_api -- build/stock.db 8877 1
```

```powershell
python -m sakust run examples/fetch_json.sak -- "http://127.0.0.1:8877/stock?item=tea" /stock
```

The client prints `5` and the server exits after one connection. Omit the last
argument to keep serving, or set the port to `0` and use the printed address.
`POST /events` takes JSON such as `{"id":"s4","item":"tea","delta":-1}`.
Repeating that event returns the current stock without deducting another unit,
even after restart. Reusing `s4` with different data returns `409`.

`inventory_api` runs up to four handlers. Each opens the existing database
after reading the request, checks the application ID, schema version and
columns inside the transaction and closes the connection before sending the
reply. SQLite still admits one writer at a time. [Chapter 24](course/24-server.md)
covers recovery after a lost reply.

## Restarting a checkout after a lost reply

Use fresh files for this example. The checkout can accept events while the
server is offline. Run these commands in PowerShell:

```powershell
python -m sakust build examples/outbox -o build/till.exe
Get-Content examples/ledger/events.jsonl | .\build\till.exe enqueue build/till.db
.\build\till.exe status build/till.db
python -m sakust run examples/inventory_api -- build/shop.db 8877 3
```

Four input lines give three pending events. In another terminal run:

```powershell
.\build\till.exe flush build/till.db http://127.0.0.1:8877 10000 3
.\build\till.exe status build/till.db
.\build\till.exe audit build/till.db build/shop.db
```

`flush` prints one receipt per newly confirmed row. The final status is
`{"pending":0,"confirmed":3,"next":null,"queued_at":null}`. The server
exits after three connections. A second `flush` needs no connection.

`POST /events/receipt` returns the committed `id`, `item` and `delta` with
`committed: true`. A missing response leaves the original event available
for replay. Retries use the same ID and data, up to three attempts per event
within a shared 10,000 ms budget here. A conflict stops the queue at that row.
Keep using the same inventory database: the URL is supplied at each run, and
each store has its own history of accepted IDs. [Chapter 31](course/31-outbox.md)
walks through killing the client after the server commits and reconciling both files.

`audit QUEUE LEDGER` opens both files read-only. In this example the JSON report
has `confirmed.recorded = 3` and `first_issue = null`. It checks queued IDs in
sequence order, 256 per page. Exit `3` means a conflicting event or a locally
confirmed event missing from the ledger. Exit `0` also allows pending entries
that have yet to reach the server. Exit `1` means the check failed without a
report; `2` indicates usage. The [audit](examples/outbox/src/audit.sak) reads
one snapshot per database. For a fixed cutoff, stop writers or use coordinated
backups. It does not change confirmations or check unrelated inventory events.

## Answering another client during an upload

```sakust
import std.server;

func handle(r: std.server.Request) -> std.server.Reply {
    if r.method == "POST" && std.server.path(r) == "/size" {
        return std.server.reply_text(200, str(len(r.body)));
    }
    return std.server.reply_text(404, "not found");
}

func main() -> Int {
    let s = std.server.listen(0);
    if !s.ok { eprint(s.error); return 1; }
    defer std.server.close(s);
    print("http://127.0.0.1:" + str(s.port));
    flush_stdout();
    let report = parallel_serve(s, 2, 65536, 5000, 2, handle);
    if !report.ok { eprint(report.error); return 1; }
    if report.replied != 2 { return 1; }
    return 0;
}
```

The example accepts two connections, with up to two workers, a 64 KiB body
limit and separate 5 s budgets for reading and writing. Use `0` for the
connection count to keep serving. A handler returns a `Reply`; the runtime
sends it and closes the socket. Pass an immutable context before the function
name for a two-argument handler. The call waits for the workers to finish.
`report.ok` tracks pool and listener errors. Check `replied`, `rejected` and
`failed` separately. [Chapter 28](course/28-concurrent-server.md) tests a
slow upload and concurrent sales against the last item in stock.

Both `parallel_serve` and the sequential `std.server.receive` use IPv4 loopback
and one HTTP/1.0 or HTTP/1.1 request per connection. There is no TLS listener,
chunked decoding or keep-alive. With `receive`, answer or discard the pending
request before accepting another. For manual threaded Linux builds use `-pthread`.

## Calling C11 adapters

Declare `extern func peak16(data: Bytes) -> Int;` and implement
`int64_t sakust_ffi_peak16(const uint8_t *data, size_t length)` in a C file.
Build the [raw PCM peak meter](examples/pcm/main.sak) with its [adapter](examples/pcm/peak.c):

```powershell
py -3.12 -m sakust emit-c examples/pcm/main.sak --header -o build/pcm.h
py -3.12 -m sakust test examples/pcm/main.sak --link-c examples/pcm/peak.c
py -3.12 -m sakust build examples/pcm/main.sak --link-c examples/pcm/peak.c -o build/peak.exe
```

`--link-c` is repeatable. With `run`, put it **before** the entry file. The
driver forces the generated prototypes into each translation unit. `Int`,
`Float`, `Bool`, and a `Unit` result map to `int64_t`, `double`, `bool` and
`void`. For fixed-width integers the adapter and the generated library header
both use the corresponding `<stdint.h>` type. For example,
`extern func delta(id: U32) -> I16;` calls `int16_t sakust_ffi_delta(uint32_t)`.
Input-only `String` and `Bytes` expand to a borrowed `const char *`
or `const uint8_t *` followed by a `size_t` byte count. Read only within
that count, keep no pointer after return and do not call back into Sakust.
The C adapter runs with the program's privileges, outside Sakust's runtime
checks. See [the interop lab](course/15-ffi.md) for ownership and tests.

## Sharing integer values with an existing application

The development compiler accepts the same six fixed-width types for exported
arguments, results and the success value of `std.result.Result<T, String>`.

| Sakust | C and C++ | Rust | Python | Java | JS and TypeScript |
|---|---|---|---|---|---|
| `U8`, `I8` | `uint8_t`, `int8_t` | `u8`, `i8` | `int` | `int` | `number` |
| `U16`, `I16` | `uint16_t`, `int16_t` | `u16`, `i16` | `int` | `int` | `number` |
| `U32` | `uint32_t` | `u32` | `int` | `long` | `number` |
| `I32` | `int32_t` | `i32` | `int` | `int` | `number` |
| `Int` | `int64_t` | `i64` | `int` | `long` | `bigint` |

Python, Java and JavaScript bindings reject out-of-range inputs before the
call. JavaScript accepts integer `number` values through `4294967295` for
`U32`. Use `4294967295n` for `Int`. In C and C++, check values before
narrowing them. The callee receives only the converted bits. See the
[library contract](docs/reference.ru.md#нативные-библиотеки) for error codes
and buffer ownership.

## Keep application state between library calls

Build from the development branch. The first command generates a native library,
its C and C++ header and Python, Rust and Java bindings. The second builds the
same exports for JavaScript and TypeScript using Zig 0.14.1.

```sh
python -m sakust lib examples/chat_sync/sync.sak --handle Session --export start --export restore --export apply --export pending --export load --export snapshot --python --rust --java
python -m sakust lib examples/chat_sync/sync.sak --handle Session --export start --export restore --export apply --export pending --export load --export snapshot --js
python examples/chat_sync/direct.py
node examples/chat_sync/direct.mjs
```

Choose one public, concrete root struct with `--handle TYPE`. Export a constructor
returning `TYPE` or `std.result.Result<TYPE, String>`. Pass the state as the first
argument to each operation. Arrays and maps in the state retain their contents
across calls. Struct parameters keep normal Sakust value semantics. File and
SQLite handles expire on return, so the compiler rejects them inside the state.

| Host | Ownership |
|---|---|
| C or C++ | Keep the opaque `uint64_t` in the same loaded library. Call `sakust_sync_handle_free(id)` once. Release output buffers separately. |
| Python | Use `with sync.start(2) as live:` or close the handle explicitly. |
| Rust | Pass `&mut SakustHandle`. Dropping it releases the state. |
| Java | Use a nested try-with-resources block for `Handle`. Closing the owning library also closes its handles. |
| JavaScript or TypeScript | Use `try` and `finally` with `live.close()`. Each instance owns its handles. |

Separate states can run on different native threads. Concurrent access to a busy
id returns `SAKUST_BUSY`. Ordinary `Err` preserves the state, including any writes
made by the function. The chat example implements its own rollback. A trapped
native call retires the affected state. A WebAssembly trap invalidates every
handle in that instance. Save a checkpoint for recovery. [Measure the cost of
state transfers](benchmarks/buffers/README.md#persistent-state-in-a-native-library)
using one C host and identical event streams.

## Compiler layout

- `sakust/lexer.py` tokenizes source, string escapes, ranges, and collection syntax.
- `sakust/parser.py` parses imports, visibility, functions, expressions, loops,
  arrays, structs, enums and `match` into `sakust/ast.py`.
- `sakust/checker.py` resolves module and local names, infers generic type
  arguments, specializes functions, and checks visibility, lexical scopes,
  arrays, struct layouts, built-ins, types, loop control, and returns.
- `sakust/codegen.py` emits C11, including checked arithmetic, arrays, struct
  values, loop lowering, command-line arguments, UTF-8 file I/O, and the
  standard-output runtime.
- `sakust/native.py` invokes MSVC, a host C compiler or Zig.
- `sakust/stdlib.py` lists optional system libraries. The compiler embeds the
  matching `runtime/*.h` implementation for each imported native module.
- `sakust/compiler.py` owns the end-to-end pipeline, including recursive module
  loading; `sakust/cli.py` dispatches commands to it, `project.py` and `testing.py`.
- `sakust/lsp.py` handles editor messages and document versions. `sakust/editor.py`
  uses the compiler's bindings to resolve names, complete expressions and check renames.
- `examples/` contains real Sakust programs; `tests/` checks parsing, typing,
  locations, native compilation, program output, and the CLI.

## Memory model and supported boundaries

The compiler allocates scalar variables as ordinary C automatic locals and
parameters; C handles function call frames. Strings use UTF-8: literals are
static data, and command-line arguments are converted from Windows UTF-16 into
owned UTF-8 buffers that remain valid until `main` returns. File paths use native
UTF-16 on Windows. `String` and `Bytes` store a pointer, length and owner. A
nonempty slice initially shares its backing buffer. Use `copy_text` or
`copy_bytes` when you need an independent copy immediately. Arrays and maps
have stable shared handles.

The mark-and-sweep collector traces typed roots and follows live elements
iteratively, including cycles. The compiler inserts safe points at relevant
function entries and loops. Allocation alone never starts a collection.
In file and reusable standard input programs, a large text or byte buffer
may be retained only by small slices inside arrays or maps. At a safe point
the collector can pack those slices into a smaller buffer and release the
original. A direct reference in a local, argument, task or input window pins
the original. Dense views, a full tracking table or a failed optional allocation
also keep it intact. [Compare saved slices and explicit copies](benchmarks/views/README.md).
The initial trigger is 512 KiB, then twice the live bytes with that floor.
This is a trigger, not a memory cap. See [the memory lab](course/12-memory.md).

`IoResult` is the built-in result type for recoverable text-file operations:

```sakust
func main() -> Int {
    let result = try_read_text("input.txt");
    if result.ok {
        print(result.value);
    } else {
        print(result.error);
    }
    return 0;
}
```

The `ok` field distinguishes success from failure. `value` contains file text
on success, and `error` contains a diagnostic on failure. `IoResult` is
reserved; programs cannot declare another type with that name. The existing
`read_text` and `write_text` functions use the same implementation and turn a
failed result into a runtime diagnostic.

## Select and verify a shipping report

```powershell
New-Item -ItemType Directory -Force -Path build | Out-Null
python -m sakust build examples/select_csv.sak -o build/select_csv.exe
python -m sakust build examples/order_release -o build/order_release.exe
@('id,buyer,sku,qty,note','007,Alice,"tea,green",2,box','7,Bob,coffee,3,') | Set-Content -Encoding ascii build/orders.csv
.\build\select_csv.exe build/orders.csv build/candidate.csv sku id qty note
if ($LASTEXITCODE -ne 0) { throw 'selection failed' }
.\build\order_release.exe build/orders.csv build/candidate.csv build/shipping.csv
if ($LASTEXITCODE -ne 0) { throw 'validation failed' }
Get-Content -Encoding UTF8 build/shipping.csv
```

Selection prints `{"rows":2,"columns":4}`. Release checks the decoded fields in
order, including the spelling of IDs and quantities, then prints `{"rows":2,"units":5}`.
Changing `007` to `7` in the candidate preserves the totals but fails verification.
A failure leaves the previous shipping report in place. Keep input files stable
throughout the run and use a single writer for the destination. The CLI checks
whether source and output arguments are identical strings. It cannot detect
all aliases of a filesystem path. See the [CLI tests](tests/test_order_release.py)
and the [selection benchmark](benchmarks/README.md#csv-column-selection).

On Linux, this example also checks the exit status, empty stdout and unchanged
file after introducing a mismatched ID. Expect `record 2: id mismatch` on stderr.

```sh
(
  set -eu
  mkdir -p build
  d=$(mktemp -d 'build/shipping.XXXXXX')
  python3 -m sakust build examples/select_csv.sak -o "$d/select_csv"
  python3 -m sakust build examples/order_release -o "$d/order_release"
  printf '%s\n' 'id,buyer,sku,qty,note' '007,Alice,"tea,green",2,box' '7,Bob,coffee,3,' > "$d/orders.csv"
  "$d/select_csv" "$d/orders.csv" "$d/candidate.csv" sku id qty note
  "$d/order_release" "$d/orders.csv" "$d/candidate.csv" "$d/shipping.csv"
  cat "$d/shipping.csv"
  cp "$d/shipping.csv" "$d/approved.csv"
  sed 's/,007,/,7,/' "$d/candidate.csv" > "$d/changed.csv"
  code=0
  "$d/order_release" "$d/orders.csv" "$d/changed.csv" "$d/shipping.csv" > "$d/reply" || code=$?
  [ "$code" -eq 1 ] && [ ! -s "$d/reply" ] || exit 1
  cmp "$d/approved.csv" "$d/shipping.csv"
  printf 'Verified %s/shipping.csv\n' "$d"
)
```

## Sequential array processing

```sakust
func positive(x: Int) -> Bool { return x > 0; }
func twice(x: Int) -> Int { return x * 2; }
func add(a: Int, x: Int) -> Int { return a + x; }

func main() {
    let xs = array_filter([5, -2, 1, 5], positive);
    print(array_fold(array_map(xs, twice), 0, add));
}
```

This prints `22`. `array_filter` keeps the elements selected by a `Bool`
predicate. `array_map` returns one value per element. Both create new arrays
in input order, sharing any nested collections. `array_fold(xs, seed, step)`
calls `step(state, element)` from left to right and returns the final state
or the seed for an empty array. All three are eager. Each accepts a named
function, including imported and inferred generic functions, or a single
expression with [inferred parameters and local captures](course/46-lambdas.md).

```sakust
func main() {
    let limit = 200;
    let times = [40, 300, 200, 220];
    let slow = array_filter(times, ms => ms > limit);
    print(array_fold(slow, 0, (sum, ms) => sum + (ms - limit)));
    print(array_any(times, ms => ms > limit));
    print(array_all(times, ms => ms <= limit));
}
```

This prints `120`, `true` and `false`. `array_any` stops at the first match and
returns `false` for an empty array. `array_all` stops at the first failure and
returns `true` for an empty array. All five operations run on the current
thread, including on WASI. The compiler emits a loop and captures values once
at the call or `defer` registration. Collections still share their storage.
Lambdas only appear as the last argument of these five built-ins. Use a named
worker for `parallel_map` and a named function or loop to propagate errors with `?`.

The [latency report](examples/latency_report.sak) limits the intermediate
arrays to 256 records, counts all requests and measures only 2xx responses.

```powershell
python -m sakust build examples/latency_report.sak -o build/latency_report.exe
@('status,ms','200,10','503,2','204,300') | .\build\latency_report.exe -
```

Output: `{"requests":3,"ok":2,"p50_ms":10,"p95_ms":300}`. Each percentile is
the smallest observation covering at least that percentage of successful
requests. Both are `null` if there are no successes. Invalid records abort
the entire report. [Compare with a loop and Python](benchmarks/README.md#http-latency).

## Parallel array processing

```sakust
func square(n: Int) -> Int { return n * n; }

func main() {
    let results = parallel_map([3, -5, 2], 2, square);
    for n in results { print(n); }
}
```

This prints `9`, `25`, `4` in input order. `parallel_map(items, workers, fn)`
waits for all ranges and returns a new array. Pass a named unary function,
including an imported or inferred generic function. Use 1–64 workers. The
caller participates; Windows and Linux use native threads, WASI runs serially.
Use `-pthread` for manual Linux builds of threaded C output.

Each worker has its own heap. Input elements may include immutable text and
bytes but no arrays, maps, file handles, SQLite connections or server handles,
even inside structs or inactive enum variants. Return
new collections or an error value to the caller. The compiler rejects nested
parallel work, access to standard streams, file writes, native `std.fs`, `std.csv_stream`, SQLite or server calls and user
C adapters from workers. Workers can use `std.time` and `std.dir`. Whole-file reads and HTTP requests may overlap. Result
order does not imply request order. [Chapter 23](course/23-parallel.md)
demonstrates error reporting and the limits of this model.

## Background tasks

```sakust
import std.result;
import std.task;

func twice(n: Int) -> Int { return n * 2; }

func compute() -> Result<Int, String> {
    let job = task_start(21, twice)?;
    defer std.task.discard(job);
    print("main");
    return std.task.join(job);
}

func main() {
    match compute() {
        Ok(n) { print(n); }
        Err(reason) { eprint(reason); }
    }
}
```

`task_start(value, f)` returns `Result<Task<T>, String>` for a unary function
returning `T`. A successful launch lets the caller continue before joining.
The example prints `main` then `42`. All copies share a single result. Call
`std.task.join(job)` once to wait and claim it. A deferred `discard` also
covers early returns. At most 64 tasks may remain open, including completed
ones. `ready` checks for a result without consuming it. `cancel` sets a flag;
the worker decides when to check `std.task.cancelled()` and what to return.
`discard` requests cancellation and waits. Normal process exit also signals
and waits for leftover tasks. Blocking I/O can delay exit indefinitely.

Inputs follow the `parallel_map` rules. Task workers can also open their own
`std.fs` readers, call `line`, `read`, `read_into` and `close`, and return new collections.
Handles cannot cross threads. A runtime error terminates the entire process.
See [the contract](docs/reference.ru.md#stdtask) and [the full example](examples/stock_diff.sak):

```bash
python -m sakust run examples/stock_diff.sak -- examples/ledger/expected.jsonl examples/stock/after.jsonl
```

This produces [three changes](examples/stock/changes.jsonl), distinguishing
missing items (`null`) from zero stock. Each file is read one record at a time,
up to 65,536 UTF-8 bytes per line. Memory grows with the distinct item names.
Invalid input produces no report. [Measured results](benchmarks/README.md#stock-snapshots).

## Current limits

The catalog supports exact versions and local publication. It has no account
service, automatic upgrades or version-range solver. Native TCP streams are
available on Windows and Linux. UDP, a GUI toolkit and a direct machine-code
backend are outside the current release.
WASI targets Preview 1 command-line hosts; the runtime does not expose a browser DOM.

## Examples

- `examples/hello.sak` — entry point and string output.
- `examples/fibonacci.sak` — recursion, branches, and an inferred `Int`.
- `examples/control_flow.sak` — functions, mutation, loops, comparisons,
  booleans, and floating-point output.
- `examples/unit_and_strings.sak` — an omitted return annotation and a call to
  a `Unit`-returning function.
- `examples/structs.sak` — nested struct values, field mutation, and a function
  returning a struct.
- `examples/collections.sak` — array indexing and in-place mutation.
- [examples/generics.sak](examples/generics.sak) — reverse an array and read its
  first element with a fallback, for both `Int` and `String`.
- [word_count](examples/word_count.sak) and [csv_totals](examples/csv_totals.sak) — exact token counts and quoted CSV fields.
- [select_csv](examples/select_csv.sak) — `INPUT|- OUTPUT COLUMN [COLUMN ...]`. Stream a projection in the requested order.
- [order_release](examples/order_release/src/main.sak) — `SOURCE CANDIDATE OUTPUT`. Check each decoded order before publishing it.
- [latency_report](examples/latency_report.sak) — `[INPUT|-]`. Read `status,ms` CSV and print JSON counts, p50 and p95.
- [csv_to_jsonl](examples/csv_to_jsonl.sak) — `INPUT.csv|- OUTPUT.jsonl`. Convert a header and records into one JSON object per line.
- [csv_totals_db](examples/csv_totals_db.sak) — `INPUT.csv|- OUTPUT.csv`. Aggregate signed amounts with a private temporary SQLite database.
- [settle_csv](examples/settle_csv.sak) — `INPUT|- OUTPUT BPS`. Calculate each fee, then publish the detailed CSV and print JSON totals.
- [reconcile_csv](examples/reconcile_csv.sak) — `SETTLED BANK REPORT`. Compare net payouts by ID and publish just the discrepancies.
- [sort_csv](examples/sort_csv.sak) — `INPUT|- OUTPUT COLUMN`. Stably sort logical CSV records by one column using temporary SQLite.
- [tail_lines](examples/tail_lines.sak) — maintain a sliding window from stdin.
- [replace_file](examples/replace_file.sak) — `INPUT OUTPUT OLD NEW MAX_BYTES`. Stream a literal replacement and print the count after publication.
- [profile_patch](examples/profile_patch.sak) — read one JSON object from stdin and decide whether to keep, clear or set a profile name.
- [report_path](examples/report_path.sak) — `posix|windows SOURCE.csv`. Plan a sibling report path without touching the filesystem.
- [audit_summary](examples/audit_summary.sak) — read an outbox audit from stdin, validate the counts and identify the first incident.
- [json_get](examples/json_get.sak) — select a subtree with a JSON Pointer.
- [jsonl_get](examples/jsonl_get.sak) — select one value per JSON Lines record in parallel, preserving the valid prefix. Try `Get-Content examples/metrics/records.jsonl | python -m sakust run examples/jsonl_get.sak -- 3 /value`.
- [jsonl_file](examples/jsonl_file.sak) — `INPUT OUTPUT [POINTER]`. Stream a complete JSON Lines snapshot to a file or compact it in place.
- [jsonl_dir](examples/jsonl_dir.sak) — `DIRECTORY OUTPUT.ndjson [POINTER]`. Publish one report from all regular `.jsonl` files in a stable folder.
- [fetch_json](examples/fetch_json.sak) — select a JSON subtree from a bounded HTTP(S) response.
- [serve_file](examples/serve_file.sak) — serve one selected file at `/file` until the first successful GET.
- [json_api](examples/json_api.sak) — `json_api [PORT [CONNECTIONS [WORKERS]]]`. POST a UTF-8 document to `/select?path=/items/0` or check `GET /health`. An empty `path=` selects the entire document.
- [inventory_api](examples/inventory_api/src/main.sak) — apply stock changes over HTTP using the [same transactions](examples/ledger_db/src/lib.sak) as the CLI.
- [outbox](examples/outbox/src/main.sak) — queue sales in [SQLite](examples/outbox/src/store.sak), resume after losing a receipt and [check the ledger](examples/outbox/src/audit.sak).
- [wav_info](examples/wav_info.sak) — inspect 8/16-bit mono/stereo PCM in a RIFF file.
- [metrics](examples/metrics/src/main.sak) — group JSON Lines with a [local library](examples/series/src/lib.sak).
- [ledger](examples/ledger/src/main.sak) — replay inventory events with deduplication, a size budget and sorted JSON Lines output. Pass `[--output REPORT] [MAX_EVENTS]` to publish to a file or limit distinct events.
- [ledger_db](examples/ledger_db/src/main.sak) — keep event IDs and balances across runs in a local SQLite file.
