# Byte queries over log blocks

The [Sakust example](../../examples/byte_query.sak) computes one integer per 64 KiB input block. The output line contains the block count, sum of results and sum weighted by the one-based block number. These checks distinguish a match in the last short block from one in the first.

| Mode | Value for each block |
| --- | --- |
| separators | Count of tabs, CR, LF, commas, colons, semicolons and vertical bars |
| unreserved | Count of ASCII letters, digits and the four bytes `-._~` |
| any | 1 if the block contains a zero byte, otherwise 0 |
| all | 1 if all bytes are tabs, CR, LF or printable ASCII, otherwise 0 |

The input mixes valid blocks with early, middle and last-byte exceptions. For `any` and `all` the first decisive byte can end a query early. Throughput uses the file size, including unread suffixes of blocks already fetched. The [driver](../query_bytes.py) validates the output against an independent Python implementation. It also checks empty input, every byte value and changes at vector and file block boundaries.

```sh
python benchmarks/query_bytes.py --output query.json
python benchmarks/query_bytes.py --verify query.json
python benchmarks/rattle/report.py query.json
```

The default input is 16 MiB plus 29 bytes. Run from the repository root on x86-64 Windows or Linux. Wall time covers the entire process on a warm file. Short runs can be dominated by startup and input. The scalar Sakust build disables vector reductions. Rust and C++ entries suffixed `+avx2` allow compiler vectorization. The `AVX2` entries use explicit intrinsics. To measure the earlier compiler on the same program, add `--baseline PATH` with a checkout of `8a85139`. See the [workflow](../../.github/workflows/rattle-program.yml) for Linux builds including Rattle.
