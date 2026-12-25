"""Find self-contained lessons and prepare their real inputs for the editor."""

import csv
import io
import json
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / 'tools')]
from check_course import BLOCK, chapters, cli, examples
from check_practice import EXERCISES
from frontend import unsupported
from sakust.compiler import compile_source_file
from sakust.source import CompileError


def inputs(page, options, temp):
    """Reproduce the single-file part of a lesson, including its stdin producer."""
    stdin = options.get('stdin', '')
    args = options.get('args', [])
    if 'http' in options:
        # This example parses a URL. It makes no network connection.
        args = ['http://127.0.0.1:8000', *args]
    if 'inspection' in options:
        name = options['inspection']
        archive = temp / (name + '.sakpkg')
        cli('pack', ROOT / 'examples' / name, '-o', archive)
        stdin = cli('inspect', archive, '--sha256', options['expected_digest'], '--json').decode()
    if 'catalog' in options:
        stdin = cli('search', options['catalog'], '--registry', ROOT / 'registry', '--json').decode()
    if 'settlement' in options:
        stdin, = [b[2] for b in BLOCK.finditer(page.read_text(encoding='utf-8')) if b[1] == 'json']
    if 'sort_csv' in options:
        bank = options['files'][1].decode()
        count = sum(1 for _ in csv.reader(io.StringIO(bank, newline=''))) - 1
        stdin = json.dumps({'rows': count}, separators=(',', ':')) + '\n'
    if 'latency' in options:
        stdin = options['summary'].decode()
    return {'input': stdin, 'args': args}


def playable():
    result = {}
    with tempfile.TemporaryDirectory(prefix='sakust-lessons-') as directory:
        temp = Path(directory)
        path = temp / 'main.sak'
        for page in chapters():
            for name, code, _, options in examples(page):
                path.write_bytes(code.encode())
                try:
                    compilation = compile_source_file(path)
                except CompileError:
                    if 'library' in options:
                        continue  # Lessons that require a separate local package.
                    raise
                if unsupported(compilation):
                    continue
                entry = inputs(page, options, temp)
                if len(code.encode()) > 65536 or len(entry['input'].encode()) > 8192:
                    raise ValueError(f'{name} exceeds the editor limits')
                result[name + '.sak'] = entry
    return result


def exercises():
    # Pass the original bytes (including CRLF inside CSV) directly to WASI.
    # Do not route them through a textarea, which normalizes line endings.
    return {name: {'title': task.title, 'rule': task.rule, 'inputs': [case.data for case in task.cases]}
            for name, task in EXERCISES.items()}


if __name__ == '__main__':
    print(json.dumps({'playable': playable(), 'exercises': exercises()}, separators=(',', ':')))
