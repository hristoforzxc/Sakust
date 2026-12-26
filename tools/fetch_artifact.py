"""Download exactly one Actions upload from this run via the GitHub CLI."""

from hashlib import file_digest
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import sleep
from zipfile import ZipFile


def api(path, stream=None):
    result = subprocess.run(['gh', 'api', path], stdout=subprocess.PIPE if stream is None else stream,
                            timeout=180, check=True)
    if stream is None:
        return json.loads(result.stdout)


def fetch(dest, repo, run_id, artifact_id, digest):
    digest = digest.removeprefix('sha256:')
    if not re.fullmatch('[0-9a-f]{64}', digest) or artifact_id <= 0 or run_id <= 0:
        raise ValueError('Missing upload ID, workflow run ID or digest')
    if dest.exists() or dest.is_symlink():
        raise FileExistsError(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    endpoint = f'repos/{repo}/actions/artifacts/{artifact_id}'
    with TemporaryDirectory(dir=dest.parent) as temp:
        path = Path(temp) / 'download.zip'
        # A freshly uploaded artifact may not be visible right away. Never
        # substitute another run or a similarly named upload when retrying.
        for delay in (0, 2, 4, 8, 16, 30, 60):
            if delay:
                print(f'Retrying upload {artifact_id} in {delay}s', flush=True)
                sleep(delay)
            try:
                metadata = api(endpoint)
                if (metadata['id'] != artifact_id or metadata['workflow_run']['id'] != run_id
                        or metadata['expired'] or metadata['digest'] != 'sha256:' + digest):
                    raise ValueError('Unexpected Actions artifact or upload digest')
                with path.open('wb') as stream:
                    api(endpoint + '/zip', stream)
            except (subprocess.SubprocessError, json.JSONDecodeError) as exc:
                failure = exc
                continue
            if path.stat().st_size != metadata['size_in_bytes']:
                failure = ValueError('Incomplete artifact download')
                continue
            with path.open('rb') as stream:
                if file_digest(stream, 'sha256').hexdigest() != digest:
                    raise ValueError('Downloaded bytes differ from the uploaded archive')
            break
        else:
            raise RuntimeError(f'Could not retrieve upload {artifact_id}') from failure
        staged = Path(temp) / 'content'
        with ZipFile(path) as archive:
            names = set()
            for item in archive.infolist():
                name = item.filename.removesuffix('/')
                if ('\\' in name or ':' in name or set(name.split('/')) & {'', '.', '..'}
                        or name in names):
                    raise ValueError('Unexpected archive entry: ' + name)
                names.add(name)
            archive.extractall(staged)
        staged.rename(dest)
    print(f'PASS run {run_id}, artifact {artifact_id}, SHA-256 {digest}')


if __name__ == '__main__':
    fetch(Path(sys.argv[1]), os.environ['GITHUB_REPOSITORY'], int(os.environ['GITHUB_RUN_ID']),
          int(os.environ['UPLOAD_ID']), os.environ['UPLOAD_DIGEST'])
