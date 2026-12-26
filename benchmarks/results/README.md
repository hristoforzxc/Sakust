# Message workloads on Windows and Linux

The [manifest](runs.json) binds the exact JSON files to their SHA-256 digests, Git commits, Actions runs and platform jobs. Each report includes the generated input and expected output hashes, program builds, launch order, individual measurements and summary statistics. The times include the process launch and I/O. Validation takes place outside the timer.

| Measured revision | Actions | Linux | Windows |
|---|---|---|---|
| [84bafb7](https://github.com/hristoforzxc/Sakust/commit/84bafb7fda8aa25afb9970147c0e8794ff318c72) | [51902324671](https://github.com/hristoforzxc/Sakust/actions/runs/51902324671) | [History](84bafb7/history-linux.json) · [Events](84bafb7/events-linux.json) · [JSON Lines](84bafb7/jsonl-linux.json) | [History](84bafb7/history-windows.json) · [Events](84bafb7/events-windows.json) · [JSON Lines](84bafb7/jsonl-windows.json) |
| [dbef7d0](https://github.com/hristoforzxc/Sakust/commit/dbef7d0110811c5d5b3ca617ab8a254ed5904655) | [51897978055](https://github.com/hristoforzxc/Sakust/actions/runs/51897978055) | [History](dbef7d0/history-linux.json) · [Events](dbef7d0/events-linux.json) · [JSON Lines](dbef7d0/jsonl-linux.json) | [History](dbef7d0/history-windows.json) · [Events](dbef7d0/events-windows.json) · [JSON Lines](dbef7d0/jsonl-windows.json) |

Run `python benchmarks/check_results.py` from the repository root to check the digests, schedule, output hashes and summary statistics. From a trusted Git clone containing both commits, add `--replay` to extract the measured sources to temporary directories and run their original verifiers. These regenerate the inputs, expected outputs and emitted C. Neither command needs the benchmark binaries or a network connection. To collect fresh timings, see [the benchmark instructions](../README.md).

Compare programs within the same report. The Actions hosts vary between jobs. On Linux the peak is the process high-water RSS, on Windows it is the peak working set. A static executable and a dynamically linked one have different startup and accounting costs. The static Linux rows make this comparison explicit. See the [Russian analysis](../../docs/comparison.ru.md#поиск-и-обработка-сообщений).
