"""Publish the checked tag build, or resume the same Actions run after an interruption."""

import json
import os
from pathlib import Path
import subprocess
import sys

from tools import release as r


def api(path, *args):
    return subprocess.check_output(['gh', 'api', path, *args])


def listing(path):
    return [item for page in json.loads(api(path, '--paginate', '--slurp')) for item in page]


def publish(folder, repo, tag, sha, run_id):
    if tag != 'v' + r.__version__ or repo != 'hristoforzxc/Sakust':
        raise ValueError('Unexpected release target')
    files = {p.name: p for p in folder.iterdir()}
    if files.keys() != {r.KIT, r.CLI, r.WHEEL, r.VSIX, r.COURSE, r.SOURCE, *r.BENCHMARKS, 'SHA256SUMS'}:
        raise ValueError('Unexpected local release files')
    base = f'repos/{repo}/releases'
    title = 'Sakust ' + r.__version__
    notes = (r.ROOT / f'docs/release-{r.__version__}.ru.md').read_text(encoding='utf-8').rstrip()
    body = f'{notes}\n\n<!-- Sakust run {run_id} commit {sha} -->'

    def check_tag():
        obj = json.loads(api(f'repos/{repo}/commits/refs%2Ftags%2F{tag}'))
        if obj['sha'] != sha:
            raise ValueError('Remote tag does not point to the tested commit')

    def check_owner(rel):
        if (rel['tag_name'] != tag or rel['author']['login'] != 'github-actions[bot]' or
                rel['name'] != title or rel['prerelease'] or rel['body'].replace('\r\n', '\n').rstrip() != body):
            raise ValueError('Release does not belong to this build')

    check_tag()
    matches = [item for item in listing(base) if item['tag_name'] == tag]
    if len(matches) > 1:
        raise ValueError('Multiple releases for ' + tag)
    rel = matches[0] if matches else json.loads(api(
        base, '--method', 'POST', '-f', 'tag_name=' + tag, '-f', 'target_commitish=' + sha,
        '-f', 'name=' + title, '-f', 'body=' + body, '-F', 'draft=true'))
    check_owner(rel)
    endpoint = f"{base}/{rel['id']}"
    assets = endpoint + '/assets'

    def check_draft():
        current = json.loads(api(endpoint))
        check_owner(current)
        if not current['draft']:
            raise ValueError('Draft changed during verification')

    def verify(asset):
        name = asset['name']
        if (asset['state'] != 'uploaded' or api(f"{base}/assets/{asset['id']}", '-H',
                'Accept: application/octet-stream') != files[name].read_bytes()):
            raise ValueError('Release asset differs: ' + name)

    def starter(asset):
        return (asset['state'] == 'starter' and asset['size'] == 0 and
                asset['uploader']['login'] == 'github-actions[bot]')

    verified, empty = {}, {}
    for asset in listing(assets):
        name = asset['name']
        if name not in files or name in verified or name in empty:
            raise ValueError('Unexpected release asset: ' + name)
        # GitHub may leave an empty starter after an upstream upload failure.
        if rel['draft'] and starter(asset):
            empty[name] = asset['id']
        else:
            verify(asset)
            verified[name] = asset['id']
    if not rel['draft']:
        if verified.keys() != files.keys():
            raise ValueError('Incomplete published release')
        return rel['html_url']
    for name in sorted(files.keys() - verified.keys()):
        check_draft()
        if name in empty:
            stale = f'{base}/assets/{empty[name]}'
            if not starter(json.loads(api(stale))):
                raise ValueError('Incomplete upload changed during verification')
            api(stale, '--method', 'DELETE')
        path = files[name]
        uploaded = json.loads(api(f'https://uploads.github.com/{assets}?name={name}', '--method', 'POST',
                                  '--input', str(path), '-H', 'Content-Type: application/octet-stream',
                                  '-H', f'Content-Length: {path.stat().st_size}'))
        if uploaded['name'] != name:
            raise ValueError('Unexpected upload name')
        verify(uploaded)
        verified[name] = uploaded['id']
    check_tag()
    check_draft()
    current = listing(assets)
    if len(current) != len(files) or any(a['state'] != 'uploaded' for a in current) or (
            {a['name']: a['id'] for a in current} != verified):
        raise ValueError('Release assets changed during verification')
    result = json.loads(api(endpoint, '--method', 'PATCH', '-F', 'draft=false'))
    if result['draft']:
        raise ValueError('Release is still a draft')
    return result['html_url']


if __name__ == '__main__':
    print(publish(Path(sys.argv[1]), os.environ['GITHUB_REPOSITORY'], os.environ['GITHUB_REF_NAME'],
                  os.environ['GITHUB_SHA'], os.environ['GITHUB_RUN_ID']))
