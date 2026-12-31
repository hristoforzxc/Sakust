# Ordered session snapshots

A service receives a stream of eight-byte events and keeps at most 16,384 connections live. [Sakust](../../examples/presence.sak), [Rust](scan.rs) and [C++17](scan.cpp) read 64 KiB blocks. The result includes the order of active IDs, so a total alone cannot pass the check.

Each input record consists of two little-endian unsigned 32-bit integers. The first is the ID. The second adds 1 through 1,048,576 bytes to its counter. A zero removes the ID if present. The pair `(0, 4294967295)` clears the table. Updating a key leaves its position unchanged. Reconnecting appends it at the end. A partial record, invalid count or excess connection fails without a snapshot.

The output starts with four little-endian 32-bit counts for events, successful removals, resets and live rows. Each following row has a 32-bit ID and a 64-bit total in little-endian order. The Python reference uses an insertion-ordered dictionary and compares every byte.

```python
from pathlib import Path
import struct
import subprocess
import sys
import tempfile

with tempfile.TemporaryDirectory() as tmp:
    path = Path(tmp) / 'events.bin'
    events = [(42, 8), (7, 20), (42, 0), (42, 9), (7, 3)]
    path.write_bytes(b''.join(struct.pack('<II', *e) for e in events))
    cmd = [sys.executable, '-m', 'sakust', 'run', 'examples/presence.sak', '--', path]
    result = subprocess.check_output(cmd)
    assert struct.unpack('<IIII', result[:16]) == (5, 1, 0, 2)
    assert list(struct.iter_unpack('<IQ', result[16:])) == [(7, 23), (42, 9)]
```

## Reproduce

```sh
python benchmarks/presence.py --output presence.json
python benchmarks/presence.py --verify presence.json
python benchmarks/rattle/report.py presence.json
```

The default is 1,048,579 events. Use `--rows 4194304` for the largest input. The rolling and scattered cases remove the oldest active ID with different distributions of key bits. Reconnect adds repeated removals and resets. Updates mostly increments existing counters. See [the generator](../presence.py) for the exact streams.

Wall time includes process startup, reading a warm file, updating the table, serializing the snapshot and exit. Compare process memory within the same report. The Sakust allocation counters come from two separate instrumented runs. They measure the managed heap and exclude operating system caches and stack space. The [workflow](../../.github/workflows/rattle-program.yml) also builds Clang, static Linux and Rattle variants.
