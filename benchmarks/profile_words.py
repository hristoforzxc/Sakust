"""Time the phases of the actual word_count example in a temporary MSVC build."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

from word_count import PROJECT_ROOT, SAKUST, _stats, corpora, reference

sys.path.insert(0, str(PROJECT_ROOT))
from sakust.compiler import compile_source_file
from sakust.native import compile_c_file


def instrument(source):
    # Keep the compiler and shipped executable free of timers and counters.
    start = 'static int64_t sk_fn_4_main(const sk_root *sk_parent) {'
    prefix, sep, body = source.partition(start)
    body = sep + body
    counts = re.search(r'(sk_tmp_\d+) = sk_fn_11_frequencies\(', body)
    if not counts:
        raise ValueError('missing frequency map in main')
    markers = {
        start: '''
    sk_map *counts;
    LARGE_INTEGER hz, start, loaded, counted, done;
    QueryPerformanceFrequency(&hz);
    QueryPerformanceCounter(&start);''',
        ' = sk_try_read_text(': '    QueryPerformanceCounter(&loaded);',
        ' = sk_fn_11_frequencies(': f'    QueryPerformanceCounter(&counted); counts = {counts[1]};',
    }
    end = '    return INT64_C(0);'
    lines = []
    for line in body.splitlines():
        if line == end:
            lines.append('''    if (fflush(stdout)) return 1;
    QueryPerformanceCounter(&done);
    double ms = 1000.0 / (double)hz.QuadPart;
    fprintf(stderr, "%.6f %.6f %.6f\\n", ms * (loaded.QuadPart - start.QuadPart),
            ms * (counted.QuadPart - loaded.QuadPart), ms * (done.QuadPart - counted.QuadPart));
    // Replay isolated operations only AFTER timing the unmodified algorithm.
    // Precompute word views so lookups and stores exclude tokenization.
    sk_string text = sk_v_input.sk_f_value, word;
    size_t cursor = 0, n = 0, unique = counts->keys->length;
    LARGE_INTEGER t[7];
    QueryPerformanceCounter(&t[0]);
    while (sk_next_word(text, &cursor, &word)) ++n;
    QueryPerformanceCounter(&t[1]);
    sk_array *tokens = sk_words(text);
    if (tokens->length != n) return 3;
    sk_string *keys = (sk_string *)tokens->data;
    int64_t *values = calloc(n, sizeof(*values));
    sk_string *rows = calloc(unique, sizeof(*rows));
    if (!values || !rows) return 4;
    QueryPerformanceCounter(&t[2]);
    for (size_t i = 0; i < n; ++i) {
        if (!sk_map_lookup(counts, &keys[i], &values[i], sizeof(int64_t))) return 5;
    }
    QueryPerformanceCounter(&t[3]);
    for (size_t i = 0; i < n; ++i) sk_map_set(counts, &keys[i], &values[i], sizeof(int64_t));
    QueryPerformanceCounter(&t[4]);
    for (size_t i = 0; i < unique; ++i) rows[i] = sk_str_int(((int64_t *)counts->values->data)[i]);
    QueryPerformanceCounter(&t[5]);
    for (size_t i = 0; i < unique; ++i) {
        sk_string key = ((sk_string *)counts->keys->data)[i];
        rows[i] = sk_concat(sk_concat(key, SK_LITERAL("\\t")), rows[i]);
    }
    QueryPerformanceCounter(&t[6]);
    for (size_t i = 0; i < unique; ++i) sk_print_string(rows[i]);
    if (fflush(stdout)) return 6;
    QueryPerformanceCounter(&done);
    for (int i = 0; i < 6; ++i) {
        if (i != 1) fprintf(stderr, "%.6f ", ms * (t[i+1].QuadPart - t[i].QuadPart));
    }
    fprintf(stderr, "%.6f\\n", ms * (done.QuadPart - t[6].QuadPart));''')
        lines.append(line)
        for marker, code in markers.items():
            if marker in line:
                lines.append(code)
    if any(body.count(marker) != 1 for marker in (*markers, end)):
        raise ValueError('word_count code generation changed: check phase boundaries')
    return prefix + '\n'.join(lines) + '\n'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if os.name != 'nt':
        parser.error('this diagnostic uses Windows QueryPerformanceCounter')
    source = compile_source_file(SAKUST).emit_c()
    report = {'emitted_c_sha256': hashlib.sha256(source.encode()).hexdigest(),
              'runs': 8, 'warmups': 2, 'workloads': {}}
    with tempfile.TemporaryDirectory(prefix='sakust-profile-') as temp:
        c, exe, path = (Path(temp) / name for name in ('main.c', 'main.exe', 'input.txt'))
        c.write_text(instrument(source), encoding='ascii')
        compile_c_file(c, exe)
        for label, data in corpora():
            path.write_bytes(data)
            expected = reference(data)
            phases = {'read_validate': [], 'count': [], 'output_flush': []}
            probes = {k: [] for k in ('tokenize', 'lookup_hits', 'store_hits', 'str_int',
                                      'two_concats', 'print_rows')}
            for n in range(-report['warmups'], report['runs']):
                run = subprocess.run([exe, path], capture_output=True, check=True, timeout=60)
                if run.stdout != expected * 2:
                    raise ValueError(f'incorrect output on {label}')
                for samples, ms in zip((*phases.values(), *probes.values()), run.stderr.split(), strict=True):
                    if n >= 0:
                        samples.append(float(ms))
            report['workloads'][label] = {'input_sha256': hashlib.sha256(data).hexdigest(),
                                          'output_sha256': hashlib.sha256(expected).hexdigest()}
            for name, group in [('phases', phases), ('replay', probes)]:
                result = {key: _stats(times) for key, times in group.items()}
                report['workloads'][label][name] = result
                print(label, name, {key: stats['median_ms'] for key, stats in result.items()})
    args.output.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
