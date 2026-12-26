from hashlib import sha256
from io import BytesIO
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from tools import fetch_artifact as artifact


class FetchArtifactTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dest = Path(temp.name) / 'result'
        self.archive('src/.gitignore')

    def archive(self, name):
        data = BytesIO()
        with ZipFile(data, 'w') as z:
            z.writestr(name, b'payload')
        self.raw = data.getvalue()
        self.digest = sha256(self.raw).hexdigest()
        self.item = dict(id=13, workflow_run=dict(id=17), digest='sha256:' + self.digest,
                         size_in_bytes=len(self.raw), expired=False)

    def fetch(self, replies):
        def get(url, stream=None):
            self.assertEqual(url, 'repos/org/name/actions/artifacts/13' + ('/zip' if stream else ''))
            next_item = replies.pop(0)
            if isinstance(next_item, Exception):
                raise next_item
            if stream is None:
                return next_item
            stream.write(next_item)

        with patch.object(artifact, 'api', get), patch.object(artifact, 'sleep') as sleep:
            artifact.fetch(self.dest, 'org/name', 17, 13, self.digest)
        self.assertEqual(replies, [])
        return sleep.call_count

    def test_retry_metadata_download_and_incomplete_transfers(self):
        unavailable = subprocess.CalledProcessError(1, 'gh')
        count = self.fetch([unavailable, self.item, unavailable, self.item, self.raw[:-1], self.item, self.raw])
        self.assertEqual(count, 3)
        self.assertEqual((self.dest / 'src/.gitignore').read_bytes(), b'payload')
        with self.assertRaises(FileExistsError):
            self.fetch([])

    def test_wrong_artifact_never_reaches_the_destination(self):
        for change in [dict(id=12), dict(workflow_run=dict(id=16)), dict(expired=True), dict(digest='other')]:
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, 'artifact'):
                self.fetch([{**self.item, **change}])
            self.assertFalse(self.dest.exists())
        with self.assertRaisesRegex(ValueError, 'bytes'):
            self.fetch([self.item, b'x' * len(self.raw)])
        self.assertFalse(self.dest.exists())

    def test_retries_terminate_without_a_partial_output(self):
        with self.assertRaisesRegex(RuntimeError, 'retrieve'):
            self.fetch([subprocess.TimeoutExpired('gh', 180)] * 7)
        self.assertEqual(list(self.dest.parent.iterdir()), [])

    def test_only_relative_zip_members(self):
        for bad in ('../stale', '/absolute', 'a/../alias', 'C:/folder', 'a//b'):
            self.archive(bad)
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, 'archive entry'):
                self.fetch([self.item, self.raw])
            self.assertEqual(list(self.dest.parent.iterdir()), [])
