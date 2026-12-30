# Stable byte filters

The [Sakust program](../../examples/byte_filter.sak) uses ordinary array operations over 64 KiB blocks. It writes the selected bytes in their original order. ASCII predicates apply to each byte independently.

| Mode | Output for input bytes of `Hi 42!` followed by NUL |
| --- | --- |
| printable | `Hi 42!` |
| nonzero | `Hi 42!` |
| digits | Two bytes with numeric values 4 and 2 |
| letters | `hi` |

The compiler can combine a filter and a conversion on an unshared block. The [driver](../filter_bytes.py) checks the generated operations and compares the complete binary output with Python for every run. It also exercises every eight-lane selection mask in each group of a 32-byte vector, short inputs and block boundaries. The input file must keep its digest.

```sh
python benchmarks/filter_bytes.py --output filter.json
python benchmarks/filter_bytes.py --verify filter.json
python benchmarks/rattle/report.py filter.json
```

Run from the repository root on x86-64 Windows or Linux. The default input is 16 MiB plus 29 bytes. The timer includes process startup, warm file reads, processing, binary output to a temporary file and exit. Output volume varies by mode. The scalar Sakust build disables vector compaction. For Rust and C++, `+avx2` enables compiler code generation and `AVX2` uses explicit intrinsics on supported hosts. Use `--baseline PATH` with a checkout of `8a85139` to compile the same example with the previous compiler. Linux options are shown in the [workflow](../../.github/workflows/rattle-program.yml).
