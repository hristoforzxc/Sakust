"""Preserve the browser check's exit code and publish its last diagnostic as a check annotation."""

import os
from pathlib import Path
import subprocess
import sys


def main(command):
    # Keep the normal log intact. Only these repo-owned checks run with test data.
    result = subprocess.run([sys.executable, '-u', *command], stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, encoding='utf-8', errors='replace',
                            env=dict(os.environ, PYTHONIOENCODING='utf-8'))
    print(result.stdout, end='')
    if result.returncode and os.environ.get('GITHUB_ACTIONS') == 'true':
        detail = result.stdout[-2400:].strip() or f'Exit code {result.returncode}'
        message = detail.replace('%', '%25').replace('\r', '%0D').replace('\n', '%0A')
        print(f'\n::error title={Path(command[0]).name}::{message}')
    return result.returncode


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
