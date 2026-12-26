"""Recompute statistics and check the provenance of the published sample sets."""

import argparse
from hashlib import sha256
import math
from pathlib import Path
from statistics import median, pstdev
import sys
import tempfile

from run_benchmarks import PROJECT_ROOT, WORKLOADS
from word_count import SAKUST, SOURCES, corpora, reference
import jsonl_bench
import csv_sqlite
import stock_diff
import rewrite_file
import rewrite_ab
import settle
import reconcile
import sort_csv
import latency
import select_csv
from provenance import ARCHIVE, Signatures, archived as load


HERE = Path(__file__).resolve().parent
DATE = '2026-12-23'
LANGUAGES = {'Sakust', 'Python', 'C', 'C++', 'C#', 'Go', 'Java', 'Rust', 'JavaScript', 'TypeScript'}


def require(condition, detail):
    if not condition:
        raise ValueError(detail)


def stats(data, runs, label):
    samples = data['samples_ms']
    require(len(samples) == runs and all(math.isfinite(t) and t > 0 for t in samples), label)
    # Both the saved samples and the summaries are rounded to 0.001 ms.
    for key, operation in [('min_ms', min), ('max_ms', max), ('median_ms', median), ('stdev_ms', pstdev)]:
        require(abs(data[key] - operation(samples)) <= 0.001001, (label, key))


def hashes(paths):
    return {p.name: sha256(p.read_bytes()).hexdigest() for p in paths}


def words():
    inputs = {}
    for name, data in corpora():
        output = reference(data)
        inputs[name] = dict(bytes=len(data), unique=output.count(b'\n'),
                            input_sha256=sha256(data).hexdigest(), output_sha256=sha256(output).hexdigest())
    for stage in ('before', 'after', 'gc', 'fusion-ab', 'final', 'release'):
        doc = load(f'words-{stage}-{DATE}.json')
        ab = stage == 'fusion-ab'
        require((doc['runs'], doc['warmups']) == ((24, 4) if ab else (8, 2)), stage)
        if stage == 'release':
            require(doc['sources'] == hashes([SAKUST, *(p for p in SOURCES.iterdir() if p.is_file())]), 'word sources')
        require(doc['workloads'].keys() == inputs.keys(), stage)
        for name, expected in inputs.items():
            row = doc['workloads'][name]
            require(all(row[k] == v for k, v in expected.items()), (stage, name, 'corpus'))
            times = row['runtime']
            require(set(times) == ({'before', 'fused'} if ab else LANGUAGES), (stage, name))
            for lang, values in times.items():
                stats(values, doc['runs'], (stage, name, lang))
            if stage == 'release':
                order = sorted(times, key=lambda k: times[k]['median_ms'])
                print(f"{name}: {times['Sakust']['median_ms']:.3f} ms, rank {order.index('Sakust') + 1}/{len(order)}")


def compute_series(filename, version, runs, builds):
    report = load(filename)
    require(report['schema'] == 2 and report['environment']['sakust'] == 'sakust ' + version, filename)
    settings = report['settings']
    require((settings['runs'], settings['build_runs'], settings['warmups']) == (runs, builds, 2), settings)
    for task, row in zip(WORKLOADS, report['workloads'], strict=True):
        require((task.name, task.expected_output) == (row['name'], row['expected_output']), task.name)
        require(row['source_sha256'] == hashes([task.sakust_source, task.rust_source, task.python_source]), task.name)
        names = [r['implementation'] for r in row['results']]
        require(names == ['Sakust', 'Python', 'Rust release', 'Rust checked'], names)
        for result in row['results']:
            label = task.name, result['implementation']
            stats(result['runtime'], runs, label)
            if label[1] == 'Python':
                require(result['build'] is None and result['executable_bytes'] is None, label)
            else:
                stats(result['build'], builds, label)
                require(result['executable_bytes'] > 0, label)
    print(f'PASS Sakust {version}: 5 compute tasks, 4 implementations, {runs} executions and {builds} native builds each')


def compute():
    from word_count_three import verify as verify_words
    compute_series(f'sakust-0.2.0-release-{DATE}.json', '0.2.0', 8, 2)
    compute_series('sakust-0.3.0-benchmarks.json', '0.3.0', 11, 3)
    report = load('sakust-0.3.0-words.json')
    require(report['environment']['sakust'] == 'sakust 0.3.0', 'word-count release')
    require((report['runs'], report['warmups']) == (12, 3), 'word-count settings')
    verify_words(report, signatures=signatures)
    for stage in ('before', 'after'):
        doc = load(f'text-scan-{stage}.json')
        for n, row in zip([65536, 131072, 262144], doc['results'], strict=True):
            require(n == row['bytes'] and row['total'] == sum(b'0123456789abcdef') * (n // 16), n)
            stats(row, doc['runs'], (stage, n))
    print('PASS 2 text scan series')


def emitted_hash(program):
    sys.path.insert(0, str(PROJECT_ROOT))
    from sakust.compiler import compile_source_file
    return sha256(compile_source_file(program).emit_c().encode()).hexdigest()


def json_lines():
    inputs = {name: dict(bytes=len(data), rows=data.count(b'\n'), input_sha256=sha256(data).hexdigest(),
                         output_sha256=sha256(output).hexdigest())
              for name, data, output in jsonl_bench.corpora()}
    for stage, expected in (
        ('before', '23a21a5c6be19768eaf195a63504713c7b584dfca19055c7b2bd08f30cc57509'),  # 184804e
        ('release', '621e04367be1d5a38731b1224401e3c6533d32b136f0ce0199a742ad93999992'),  # 239be73
        ('fs', 'dd8a4b1db539b0266e74c154d3062c1861f85ee55f3e68f042a0f454fa05ee32'),  # c9e51f5
        ('threads', signatures.measured('jsonl', emitted_hash(jsonl_bench.PROGRAM))),
    ):
        doc = load(f'jsonl-{stage}-{DATE}.json')
        require(doc['sources'] == hashes(jsonl_bench.SOURCES), (stage, 'JSON Lines sources'))
        require(doc['emitted_c_sha256'] == expected, f'{stage}: jsonl_get C changed')
        require((doc['runs'], doc['warmups']) == (12, 2), stage)
        require(doc['workloads'].keys() == inputs.keys(), stage)
        for name, corpus in inputs.items():
            row = doc['workloads'][name]
            require(all(row[k] == v for k, v in corpus.items()), (stage, name, 'JSON Lines corpus'))
            times = row['runtime']
            require(set(times) == set(jsonl_bench.NAMES), (stage, name, 'implementations'))
            for lang, values in times.items():
                stats(values, doc['runs'], (stage, name, lang))
            one, four = (times[f'Sakust {n}']['median_ms'] for n in (1, 4))
            print(f'JSON Lines {stage} {name}: {one:.3f} / {four:.3f} ms, {one / four:.2f}x')


def csv_reports():
    # The file registry became thread-local when std.task gained readers.
    # Preserve the measured C digests from d26d4ee alongside the new series.
    original = {'exec': '336bd55f6899a0fb34f77466ab56d5bfa8370b3a8e48a15a961b4fd1d2471d84',
                'prepared': '5001d2272a09867bc89f84438e289f0ab31351487537537ffce0bfba2d8ff3c2'}
    with tempfile.TemporaryDirectory() as d:
        generated = {k: sha256(csv_sqlite.benchmark_c(p).encode()).hexdigest()
                     for k, p in csv_sqlite.variants(Path(d)).items()}
    csv_series('sqlite', original)
    # cddea86 still emitted all of std.utf8, before starts_with was added.
    csv_series('sqlite-task', {
        'exec': '59ccc33151aeb825dae2311abafa533f890bc31250be2cd0921cd6ffe2a0cb2f',
        'prepared': '900d6dd43e10241cbc118771a333b00ecfd60a8017990eb1fea042684004096e',
    })
    csv_series('sqlite-utf8', signatures.measured('csv', generated), date='2026-12-25')


def csv_series(stage, generated, date=DATE):
    doc = load(f'csv-{stage}-{date}.json')
    require((doc['runs'], doc['warmups'], doc['rows']) == (9, 2, 65536), 'CSV run settings')
    require(doc['sources'] == hashes(csv_sqlite.SOURCES), 'CSV benchmark sources')
    require(generated == doc['emitted_c_sha256'], 'CSV compiled variants')
    require(set(doc['workloads']) == {'repeated', 'distinct'}, 'CSV workloads')
    for label, groups, data, want in csv_sqlite.corpora():
        row = doc['workloads'][label]
        for name in generated:
            require(doc['prepare_calls'][name][label] == csv_sqlite.expected_calls(name, groups), (label, name))
        require(data.count(b'\n') == 65537 and want.count(b'\n') == groups + 1, label)
        require(all(row[k] == v for k, v in csv_sqlite.corpus_info(groups, data, want).items()), (label, 'CSV data'))
        times = row['runtime']
        require(set(times) == set(csv_sqlite.NAMES), (label, 'CSV implementations'))
        for name, values in times.items():
            stats(values, doc['runs'], (label, name))
        single, prepared, python = (times[k]['median_ms'] for k in csv_sqlite.NAMES)
        print(f'CSV {stage} {label}: exec {single:.3f}, prepared {prepared:.3f}, Python {python:.3f} ms, {single/prepared:.2f}x')


def stock_reports():
    doc = load(f'stock-diff-{DATE}.json')
    require((doc['runs'], doc['warmups']) == (9, 2), 'stock run settings')
    require(doc['sources'] == hashes(stock_diff.SOURCES), 'stock sources')
    with tempfile.TemporaryDirectory() as d:
        generated = {k: sha256(stock_diff.benchmark_c(p).encode()).hexdigest()
                     for k, p in stock_diff.variants(Path(d)).items()}
    require(signatures.measured('stock', generated) == doc['emitted_c_sha256'], 'stock compiled variants')
    require(set(doc['workloads']) == {'tiny', 'daily'}, 'stock workloads')
    for label, old, new, want in stock_diff.corpora():
        row = doc['workloads'][label]
        require(row['data'] == stock_diff.inputs(old, new, want), (label, 'stock data'))
        n = {'tiny': 16, 'daily': 32768}[label]
        require([data.count(b'\n') for data in (old, new, want)] == [n, n, n * 3 // 16], label)
        times = row['runtime']
        require(set(times) == set(stock_diff.NAMES), (label, 'stock implementations'))
        for name, values in times.items():
            stats(values, doc['runs'], (label, name))
        serial, task, python = (times[k]['median_ms'] for k in stock_diff.NAMES)
        print(f'Stock {label}: serial {serial:.3f}, task {task:.3f}, Python {python:.3f} ms, {serial/task:.2f}x')


def rewrites():
    # 05c0719 predates the native byte search. Preserve its recorded hashes.
    doc = load(f'rewrite-file-{DATE}.json')
    require((doc['runs'], doc['warmups']) == (10, 2), 'rewrite settings')
    initial = hashes(rewrite_file.SOURCES)
    initial['search.sak'] = '3e31b69aae055868ae00127b75194f38d178fe3514ed28cda40c17c8ef05c9a8'
    require(doc['sources'] == initial, 'rewrite sources')
    require(doc['emitted_c_sha256'] == 'e2ba630a2ad3003c46a8df55b29582b01e3a504bd33b86201a536eb5e3caff90',
            'original rewrite C')
    rewrite_series(doc, ('sakust', 'python'))

    ab = load(f'rewrite-skip-{DATE}.json')
    require((ab['runs'], ab['warmups']) == (12, 3), 'rewrite comparison settings')
    sources = hashes(rewrite_ab.SOURCES)
    for name in ('search.sak', 'search.h'):
        sources[name] = signatures.measured(name, sources[name])
    require(ab['sources'] == sources, 'rewrite comparison sources')
    generated = {k: sha256(rewrite_file.benchmark_c(p).encode()).hexdigest()
                 for k, p in rewrite_ab.variants().items()}
    require(signatures.measured('rewrite', generated) == ab['emitted_c_sha256'], 'rewrite C')
    require(generated['scalar'] != generated['skip'], 'rewrite variants')
    rewrite_series(ab, rewrite_ab.NAMES)


def rewrite_series(doc, names):
    require(set(doc['workloads']) == {'sparse-32', 'sparse-256', 'dense'}, 'rewrite data sets')
    for label, data, old, new, n, want in rewrite_file.corpora():
        row = doc['workloads'][label]
        require(row['data'] == rewrite_file.describe(data, old, new, n, want), (label, 'rewrite data'))
        require(all(0 < row[k] <= 2**21 for k in ('peak_bytes', 'rejected_peak_bytes')), label)
        times = row['runtime']
        require(set(times) == set(names), (label, 'rewrite implementations'))
        for name, values in times.items():
            stats(values, doc['runs'], (label, name))
        summary = ', '.join(f"{name} {times[name]['median_ms']:.3f} ms" for name in names)
        print(f"Rewrite {label}: {n} replacements, {summary}, heap peak {row['peak_bytes']}")


def settlements():
    doc = load('settle-2026-12-24.json')
    require((doc['runs'], doc['warmups'], doc['rate_bps']) == (10, 2, 125), 'settlement settings')
    require(doc['sources'] == hashes(settle.SOURCES), 'settlement sources')
    c = settle.benchmark_c(settle.compile_source_file(settle.APP))
    require(signatures.measured('settle', sha256(c.encode()).hexdigest()) == doc['emitted_c_sha256'], 'settlement C')
    require(set(doc['workloads']) == {'512', '65536'}, 'settlement data sets')
    for label, data, output, summary in settle.corpora():
        row = doc['workloads'][label]
        require(row['data'] == settle.describe(data, output, summary), (label, 'settlement data'))
        require(output.count(b'\n') == data.count(b'\n') == int(label) + 1, label)
        require(all(0 < row[k] <= 2**21 for k in ('peak_bytes', 'rejected_peak_bytes')), label)
        times = row['runtime']
        require(set(times) == {'sakust', 'python'}, (label, 'settlement implementations'))
        for name, values in times.items():
            stats(values, doc['runs'], (label, name))
        print(f"Settlement {label}: Sakust {times['sakust']['median_ms']:.3f}, "
              f"Python {times['python']['median_ms']:.3f} ms, heap peak {row['peak_bytes']}")


def reconciliations():
    doc = load('reconcile-2026-12-24.json')
    require((doc['runs'], doc['warmups']) == (10, 2), 'reconciliation settings')
    require(doc['sources'] == hashes(reconcile.SOURCES), 'reconciliation sources')
    c = reconcile.benchmark_c(reconcile.compile_source_file(reconcile.APP))
    require(signatures.measured('reconcile', sha256(c.encode()).hexdigest()) == doc['emitted_c_sha256'], 'reconciliation C')
    require(set(doc['workloads']) == {'512', '65536', 'one'}, 'reconciliation data sets')
    for label, left, right, output, counts in reconcile.corpora():
        row = doc['workloads'][label]
        require(row['data'] == reconcile.describe(left, right, output, counts), (label, 'reconciliation data'))
        require(row['data']['report']['rows'] == sum(counts.values()) - counts['matched'], label)
        require(all(0 < row[k] <= 2**21 for k in ('peak_bytes', 'rejected_peak_bytes')), label)
        times = row['runtime']
        require(set(times) == {'sakust', 'python'}, (label, 'reconciliation implementations'))
        for name, values in times.items():
            stats(values, doc['runs'], (label, name))
        print(f"Reconcile {label}: Sakust {times['sakust']['median_ms']:.3f}, "
              f"Python {times['python']['median_ms']:.3f} ms, heap peak {row['peak_bytes']}")


def csv_order():
    doc = load('sort-csv-2026-12-24.json')
    require((doc['runs'], doc['warmups']) == (9, 2), 'sort settings')
    require(doc['sources'] == hashes(sort_csv.SOURCES), 'sort sources')
    c = sort_csv.benchmark_c(sort_csv.compile_source_file(sort_csv.APP))
    require(signatures.measured('sort', sha256(c.encode()).hexdigest()) == doc['emitted_c_sha256'], 'sort C')
    require(set(doc['workloads']) == {'repeated', 'distinct'}, 'sort workloads')
    for label, groups, n, data, output in sort_csv.corpora():
        row = doc['workloads'][label]
        require(row['data'] == sort_csv.describe(groups, n, data, output), (label, 'sort data'))
        require(all(0 < row[k] <= 2**21 for k in ('peak_bytes', 'rejected_peak_bytes')), label)
        times = row['runtime']
        require(set(times) == set(sort_csv.NAMES), (label, 'sort implementations'))
        for name, values in times.items():
            stats(values, doc['runs'], (label, name))
        print('Sort', label, {k: v['median_ms'] for k, v in times.items()}, 'peak', row['peak_bytes'])


def latency_reports():
    doc = load('latency-2026-12-26.json')
    require((doc['runs'], doc['warmups']) == (9, 2), 'latency settings')
    require(doc['sources'] == hashes(latency.SOURCES), 'latency sources')
    with tempfile.TemporaryDirectory() as tmp:
        generated = {name: sha256(latency.benchmark_c(program).encode()).hexdigest()
                     for name, program in latency.variants(Path(tmp)).items()}
    require(doc['emitted_c_sha256'] == signatures.measured('latency', generated), 'latency C')
    require(set(doc['workloads']) == {'257', '262147'}, 'latency data sets')
    for label, data, answer in latency.corpora():
        row = doc['workloads'][label]
        require(row['data'] == latency.describe(data, answer), (label, 'latency input and ranks'))
        for field in ('peak_bytes', 'rejected_peak_bytes'):
            require(set(row[field]) == set(generated) and all(0 < n <= 2**21 for n in row[field].values()), field)
        require(set(row['runtime']) == set(latency.NAMES), 'latency implementations')
        for name, values in row['runtime'].items():
            stats(values, doc['runs'], (label, name))
        print('Latency', label, {k: v['median_ms'] for k, v in row['runtime'].items()}, 'peak', row['peak_bytes'])


def csv_projections():
    doc = load('select-csv-2026-12-26.json')
    require((doc['runs'], doc['warmups']) == (9, 2), 'select CSV settings')
    require(doc['sources'] == hashes(select_csv.SOURCES), 'select CSV sources')
    with tempfile.TemporaryDirectory() as tmp:
        generated = {name: sha256(select_csv.benchmark_c(program).encode()).hexdigest()
                     for name, program in select_csv.variants(Path(tmp)).items()}
    require(doc['emitted_c_sha256'] == signatures.measured('select', generated), 'select CSV C')
    require(generated['lambda'] != generated['loop'], 'select CSV variants')
    workloads = doc['workloads']
    require(set(workloads) == {'257x3', '65536x3', '65536x8'}, 'select CSV data sets')
    for label, n, columns, data, want in select_csv.corpora():
        row = workloads[label]
        require(row['data'] == select_csv.describe(n, columns, data, want), (label, 'select CSV bytes and summary'))
        for field in ('heap', 'rejected_heap'):
            require(set(row[field]) == set(generated), (label, field))
            for name, usage in row[field].items():
                peak, live = usage['peak_bytes'], usage['live_bytes']
                require(type(peak) is int and 0 < peak <= 2**21 and type(live) is int and live == 0,
                        (label, name, field))
        require(set(row['runtime']) == set(select_csv.NAMES), 'select CSV implementations')
        for name, values in row['runtime'].items():
            stats(values, doc['runs'], (label, name))
        print('Select CSV', label, {k: v['median_ms'] for k, v in row['runtime'].items()},
              'peak', {k: v['peak_bytes'] for k, v in row['heap'].items()})


def memory():
    meter = (PROJECT_ROOT / 'tests/heap_meter.h').read_text(encoding='ascii')
    for stage, expected in (
        ('release', 'f55b7732f657297afba21e8057a8834f762db558e7e21ff774f979d344043810'),  # 10664b0
        ('parallel', '87bc93369285d42c1f42838064c5fe9e51189e294b33e54eae28424299b7d4af'),  # 184804e
        ('lines', '6105a0908c1c22c9609ed6dff74635c37cb2024b73a81a9f1e250944629d02af'),  # 239be73
        ('fs', signatures.measured('tail', emitted_hash(PROJECT_ROOT / 'examples/tail_lines.sak'))),
    ):
        doc = load(f'stream-{stage}-{DATE}.json')
        require(doc['meter_sha256'] == sha256(meter.encode()).hexdigest(), 'meter changed')
        require(doc['emitted_c_sha256'] == expected, f'{stage}: tail C changed')
        require(doc['window'] == 3, 'tail window')
        for n, row in zip((10000, 100000, 500000), doc['workloads'], strict=True):
            require(row['discarded'] == n and row['input_bytes'] == n * 9 + 13, n)
            require(row['final_bytes'] == [0] * 5, n)
            require(len(row['peak_bytes']) == 5 and all(0 < x < 2**21 for x in row['peak_bytes']), n)
    print('PASS compiler output and heap meter hashes, 60 memory samples')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--record-current', action='store_true',
                        help='refresh checksums/compiler.json after reviewing a compiler change')
    args = parser.parse_args()
    signatures = Signatures(capture=args.record_current)
    for name in ARCHIVE['reports']:
        load(name)
    print(f"PASS {len(ARCHIVE['reports'])} archived reports from {ARCHIVE['revision']}")
    words()
    compute()
    json_lines()
    csv_reports()
    stock_reports()
    rewrites()
    settlements()
    reconciliations()
    csv_order()
    latency_reports()
    csv_projections()
    memory()
    signatures.finish()
    print('Recorded current signatures' if args.record_current else 'PASS current compiler signatures')
