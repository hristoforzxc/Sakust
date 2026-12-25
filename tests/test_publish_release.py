import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from tools import publish_release as p, release as r


class PublishTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.repo, self.sha, self.tag = 'hristoforzxc/Sakust', 'a' * 40, 'v' + r.__version__
        self.args = self.folder, self.repo, self.tag, self.sha, '42'
        for name in (r.KIT, r.CLI, r.WHEEL, r.VSIX, r.COURSE, r.SOURCE, *r.BENCHMARKS, 'SHA256SUMS'):
            (self.folder / name).write_bytes(name.encode())
        self.releases, self.assets, self.writes = [], {}, []
        self.limit = None
        self.enterContext(patch.object(p, 'api', self.api))

    def api(self, path, *args):
        base = f'repos/{self.repo}/releases'
        method = args[args.index('--method') + 1] if '--method' in args else 'GET'
        if method != 'GET':
            self.writes.append(method)
        if path == f'repos/{self.repo}/commits/refs%2Ftags%2F{self.tag}':
            return json.dumps({'sha': self.sha})
        if path == base and method == 'POST':
            fields = dict(a.split('=', 1) for a in args if '=' in a)
            self.assertEqual(fields['draft'], 'true')
            self.releases.append(dict(fields, id=1, draft=True, prerelease=False, html_url='url',
                                      author={'login': 'github-actions[bot]'}))
            return json.dumps(self.releases[0])
        if path in (base, base + '/1/assets'):
            self.assertEqual(args, ('--paginate', '--slurp'))
            rows = self.releases if path == base else list(self.assets.values())
            return json.dumps([[], rows])
        if path == base + '/1':
            if method == 'PATCH':
                self.assertIn('draft=false', args)
                self.assertEqual(len(self.assets), 9)
                self.releases[0]['draft'] = False
            return json.dumps(self.releases[0])
        if path.startswith('https://uploads.github.com/' + base + '/1/assets?name='):
            name = path.split('=')[-1]
            self.assertEqual(Path(args[args.index('--input') + 1]).read_bytes(), name.encode())
            self.assertNotIn(name, [a['name'] for a in self.assets.values()])
            if len(self.assets) == self.limit:
                raise ConnectionError('upload interrupted')
            key = max(self.assets, default=0) + 1
            self.assets[key] = dict(id=key, name=name, state='uploaded', size=len(name),
                                    uploader={'login': 'github-actions[bot]'})
            return json.dumps(self.assets[key])
        self.assertTrue(path.startswith(base + '/assets/'))
        key = int(path.split('/')[-1])
        if method == 'DELETE':
            self.assertEqual(self.assets.pop(key)['state'], 'starter')
            return b''
        if not args:
            return json.dumps(self.assets[key])
        self.assertIn('Accept: application/octet-stream', args)
        return self.assets[key]['name'].encode()

    def test_interrupted_draft_then_published_retry(self):
        self.limit = 3
        with self.assertRaises(ConnectionError):
            p.publish(*self.args)
        self.assertTrue(self.releases[0]['draft'])
        self.assertEqual(len(self.assets), 3)
        self.assets[3].update(state='starter', size=0)
        self.limit = None
        self.writes.clear()
        self.assertEqual(p.publish(*self.args), 'url')
        self.assertEqual(self.writes.count('POST'), 7)
        self.assertEqual(self.writes.count('DELETE'), 1)
        self.writes.clear()
        self.assertEqual(p.publish(*self.args), 'url')
        self.assertEqual(self.writes, [])

    def test_complete_draft_and_conflicts(self):
        self.assertEqual(p.publish(*self.args), 'url')
        self.writes.clear()
        first = self.folder / self.assets[1]['name']
        first.write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'differs'):
            p.publish(*self.args)
        first.write_bytes(first.name.encode())
        release = self.releases[0]
        release['draft'] = True
        with self.assertRaisesRegex(ValueError, 'belong'):
            p.publish(*self.args[:-1], '43')
        self.assets[10] = dict(name='unexpected')
        with self.assertRaisesRegex(ValueError, 'Unexpected'):
            p.publish(*self.args)
        del self.assets[10]
        self.releases.append(release)
        with self.assertRaisesRegex(ValueError, 'Multiple'):
            p.publish(*self.args)
        self.releases.pop()
        self.assertEqual(self.writes, [])
        self.assertEqual(p.publish(*self.args), 'url')
        self.assertEqual(self.writes, ['PATCH'])
