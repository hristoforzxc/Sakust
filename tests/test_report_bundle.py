"""A public run must reconstruct every original report, including line endings."""

from base64 import b64decode
from hashlib import sha256
import importlib.util
import json
import lzma
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch


spec = importlib.util.spec_from_file_location('report', Path(__file__).resolve().parents[1] / 'benchmarks/rattle/report.py')
report = importlib.util.module_from_spec(spec)
spec.loader.exec_module(report)


class ReportBundleTests(unittest.TestCase):
    def test_byte_exact_recovery_and_platform_checks(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for host, system in [('linux', 'linux'), ('windows', 'win32')]:
                expected = {}
                for i, suite in enumerate(report.SUITES):
                    schema = {'history': 2, 'jsonl': 'jsonl/2'}.get(suite, suite + '/1')
                    if suite in ('sync', 'storage', 'session', 'host'):
                        schema = 'buffers/1'
                    data = dict(schema=schema, system=system, suite=suite, cpu='пример №' + str(i))
                    raw = (json.dumps(data, ensure_ascii=False) + ('\r\n' if i % 2 else '\n')).encode()
                    path = folder / f'{suite}-{host}.json'
                    path.write_bytes(raw)
                    expected[path.name] = raw
                blob = report.bundle(folder, host)
                with patch.object(report, 'CHUNK', 24):
                    lines = []
                    for section in range(report.STEPS):
                        group = list(report.notices(blob, section))
                        self.assertLessEqual(len(group), 10)
                        lines.extend(group)
                    self.assertGreater(len(lines), 10)
                    annotations = [dict(message=line.split('::', 2)[-1]) for line in lines]
                    mixed = [{'message': 'unrelated notice'}, *reversed(annotations)]
                    self.assertEqual(report.recover(mixed, host), expected)
                    with self.assertRaises(ValueError):
                        report.recover(mixed, 'linux' if host == 'windows' else 'windows')
                    for changed in (annotations[1:], annotations[:2] + annotations[3:],
                                    annotations + [annotations[1]], annotations + [annotations[0]],
                                    [dict(message='reports.json sha256=' + '0' * 64), *annotations[1:]]):
                        with self.assertRaises(ValueError):
                            report.recover(changed, host)
                    dest = folder / 'restored'
                    report.unpack(mixed, host, dest)
                    report.unpack(mixed, host, dest)
                    for name, content in expected.items():
                        self.assertEqual((dest / name).read_bytes(), content)
                    (dest / path.name).write_bytes(b'changed')
                    with self.assertRaises(ValueError):
                        report.unpack(mixed, host, dest)
                    self.assertEqual((dest / path.name).read_bytes(), b'changed')
                signature = lines.pop(0).split('sha256=')[1]
                payload = ''
                for item in lines:
                    start, chunk = item.split(' xz/base64 ')[1].split()
                    self.assertEqual(int(start), len(payload))
                    payload += chunk
                decoded = lzma.decompress(b64decode(payload, validate=True))
                self.assertEqual(sha256(decoded).hexdigest(), signature)
                self.assertEqual({name: value.encode() for name, value in json.loads(decoded).items()}, expected)
                path.write_text(json.dumps(dict(data, system='other')), 'utf-8')
                with self.assertRaises(ValueError):
                    report.bundle(folder, host)
                path.write_text(json.dumps(dict(data, schema='history/1' if suite == 'history' else 2)), 'utf-8')
                with self.assertRaises(ValueError):
                    report.bundle(folder, host)
                path.unlink()
                with self.assertRaises(FileNotFoundError):
                    report.bundle(folder, host)

    def test_columns_restore_mixed_layouts_and_reject_truncation(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            expected = {}
            for i, suite in enumerate(report.SUITES):
                schema = {'history': 2, 'jsonl': 'jsonl/2'}.get(suite, suite + '/1')
                if suite in ('sync', 'storage', 'session', 'host'):
                    schema = 'buffers/1'
                samples = [dict(wall_ns=j + i, rss=None, output_sha256='f' * 64) for j in range(50)]
                results = {'Sakust': dict(samples=samples), 'Rust': dict(samples=[dict(cpu=7, rss=3)])}
                data = dict(schema=schema, system='linux', suite=suite, cpu='пример',
                            cases={'input': dict(results=results)})
                raw = (json.dumps(data, ensure_ascii=False, indent=2) + '\n').encode()
                if i == 0:
                    raw = raw.replace(b'\n', b'\r\n')
                name = f'{suite}-linux.json'
                (folder / name).write_bytes(raw)
                expected[name] = raw
            blob = report.bundle(folder, 'linux')
            packed = report._pack(blob)
            self.assertTrue(packed.startswith(report.COLUMNS))
            self.assertEqual(report._unpack(packed), blob)
            annotations = [dict(message=line.split('::', 2)[-1]) for i in range(report.STEPS)
                           for line in report.notices(blob, i)]
            self.assertEqual(report.recover(annotations, 'linux'), expected)
            for edit in ('short', 'extra', 'order', 'empty', 'wrong_count'):
                files, columns = json.loads(packed[len(report.COLUMNS):])
                layout = files['filter-linux.json']['cases']['input']['results']['Sakust']['samples']
                if edit == 'short':
                    columns['wall_ns'].pop()
                elif edit == 'extra':
                    columns['rss'].append(1)
                elif edit == 'order':
                    layout[1].append(layout[1][0])
                elif edit == 'empty':
                    layout[1] = []
                else:
                    layout[0] = -1
                with self.subTest(edit=edit), self.assertRaises(ValueError):
                    report._unpack(report.COLUMNS + json.dumps([files, columns]).encode())

    def test_counter_planes_keep_integer_precision_and_column_types(self):
        columns = dict(zeros=[0] * 400, cpu_ns=[i * 15625000 for i in range(400)],
                       wide=[0, 1, 255, (1 << 64) - 1] * 100, signed=[-1, 0, 1] * 101,
                       flags=[True, False] * 200, optional=[None, 1] * 200,
                       arbitrary=[1 << 70] * 400, short=[10, 20])
        files = {'test': 'utf8\nТест\r\n'}
        blob = report._planes(files, columns)
        self.assertEqual(report._read_planes(blob), (files, columns))
        head, body = blob[len(report.PLANES):].split(b'\n', 1)
        _, rest, layout = json.loads(head)
        self.assertEqual(set(rest), {'signed', 'flags', 'optional', 'arbitrary', 'short'})
        self.assertEqual(layout['cpu_ns'], [400, 2, 15625000])
        self.assertEqual(layout['wide'], [400, 8, 1])
        for bad in (blob[:-1], blob + b'\x00', report.PLANES + head):
            with self.assertRaises(ValueError):
                report._unpack(bad)
        for value in ([0, 1, 1], [400, 1, False], [400, 9, 1], [400, 1, 1 << 64], [10**9, 8, 2]):
            layout['zeros'] = value
            changed = json.dumps([files, rest, layout]).encode()
            with self.assertRaises(ValueError):
                report._unpack(report.PLANES + changed + b'\n' + body)

    def test_megabyte_bundle_round_trip(self):
        samples = [dict(wall_ns=i * 1001, cpu_ns=0, slot=i % 9, rss=None,
                        timings_sha256=sha256(str(i).encode()).hexdigest()) for i in range(6000)]
        data = dict(cases={'loop': dict(results={'A': dict(samples=samples)})})
        files = {'a.json': report._pretty(data), 'b.json': '{"cases":{}}\r\n'}
        raw = json.dumps(files, separators=(',', ':')).encode()
        packed = report._pack(raw)
        self.assertTrue(packed.startswith(report.PLANES))
        self.assertEqual(report._unpack(lzma.decompress(lzma.compress(packed))), raw)

    def test_network_and_binary_streams_have_distinct_report_labels(self):
        self.assertEqual(report.SUITES[-5:], ('roundtrip', 'filter', 'query', 'presence', 'subscribers'))
        for name, detail in [('filter', 'every output byte'), ('query', 'weighted sum'),
                             ('presence', 'every ID, total and position')]:
            data = dict(schema=f'{name}/1', cases={}, builds={}, cpu='test', platform='linux', runs=20)
            self.assertEqual(report.label(data), name)
            output = '\n'.join(report.rows(data))
            self.assertIn('64 KiB', output)
            self.assertIn(detail, output)
            self.assertIn('Peak heap bytes', output)

    def test_linux_replay_requires_both_complete_partitions(self):
        def parts(name, suites):
            files = {}
            for suite in suites:
                schema = {'history': 2, 'jsonl': 'jsonl/2'}.get(suite, suite + '/1')
                if suite in ('sync', 'storage', 'session', 'host'):
                    schema = 'buffers/1'
                data = dict(schema=schema, system='linux', suite=suite, cpu='test')
                files[suite + '-linux.json'] = json.dumps(data)
            raw = json.dumps(files).encode()
            return [dict(message=line.split('::', 2)[-1]) for i in range(report.STEPS)
                    for line in report.notices(raw, i, name)]

        offline = parts('offline.json', report.OFFLINE)
        tcp = parts('tcp.json', report.TCP)
        self.assertEqual(report.TCP, ('roundtrip', 'subscribers'))
        result = report.recover(reversed(offline + tcp), 'linux')
        self.assertEqual(list(result), [name + '-linux.json' for name in report.SUITES])
        for bad in (offline, tcp, offline + tcp[1:], offline + tcp + tcp, tcp + offline[:-1],
                    offline + tcp + parts('reports.json', report.SUITES)):
            with self.assertRaises(ValueError):
                report.recover(bad, 'linux')
        with self.assertRaises(ValueError):
            report.recover(offline + tcp, 'windows')

    def test_subscriber_rows_identify_wave_width_and_phase(self):
        metrics = dict(median_ms=4.1, p50_us=10, p95_us=17, p99_us=22)
        result = dict(summary=dict(median_ms=7, p95_ms=10, median_cpu_ms=4, median_peak_rss_bytes=4096),
                      latency=dict(single=metrics, wave=metrics))
        case = dict(input=dict(peers=512, width=32), results={'Sakust': result})
        data = dict(schema='subscribers/1', cases={'room': case}, builds={}, cpu='test', platform='linux', runs=16)
        self.assertEqual(report.label(data), 'subscribers')
        output = '\n'.join(report.rows(data))
        for width, phase in [(1, 'single'), (32, 'wave')]:
            self.assertIn(f'| room | Sakust | 512 | {width} | {phase} | 4.1 | 10 | 17 | 22 |', output)

    def test_last_annotation_slot_is_usable_but_no_step_emits_more_than_ten(self):
        limit = report.STEPS * report.PER_STEP - 1
        with (patch.object(report, 'CHUNK', 4), patch.object(report.lzma, 'compress', side_effect=lambda raw, **opts: raw)):
            raw = b'a' * (limit * 3)
            groups = [list(report.notices(raw, i)) for i in range(report.STEPS)]
            self.assertEqual([len(group) for group in groups], [10] * report.STEPS)
            offsets = [int(line.split(' xz/base64 ')[1].split()[0]) for group in groups for line in group
                       if ' xz/base64 ' in line]
            self.assertEqual(offsets, list(range(0, 4 * limit, 4)))
            with self.assertRaises(ValueError):
                list(report.notices(raw + b'x', 0))

    def test_excess_or_invalid_section_never_silently_drops_samples(self):
        with patch.object(report, 'CHUNK', 1):
            with self.assertRaises(ValueError):
                list(report.notices(b'abc', 0))
        for index in (-1, report.STEPS):
            with self.assertRaises(ValueError):
                list(report.notices(b'abc', index))
