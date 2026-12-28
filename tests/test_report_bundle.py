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

    def test_excess_or_invalid_section_never_silently_drops_samples(self):
        with patch.object(report, 'CHUNK', 1):
            with self.assertRaises(ValueError):
                list(report.notices(b'abc', 0))
        for index in (-1, report.STEPS):
            with self.assertRaises(ValueError):
                list(report.notices(b'abc', index))
