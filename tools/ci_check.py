"""Preserve check exit codes and show the failing test in the workflow summary."""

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
        label = command[1] if command[0] == '-m' else Path(command[0]).name
        if label == 'unittest':
            # Include the test name even when the assertion prints a very long diff.
            parts = result.stdout.split('\n' + '=' * 70 + '\n')[1:]
            failures = [s[:3200] for s in parts if s.startswith(('ERROR:', 'FAIL:'))]
        else:
            failures = []
        for detail in failures[:8] or [result.stdout[-3200:].strip() or f'Exit code {result.returncode}']:
            message = detail.replace('%', '%25').replace('\r', '%0D').replace('\n', '%0A')
            print(f'\n::error title={label}::{message}')
    return result.returncode


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
