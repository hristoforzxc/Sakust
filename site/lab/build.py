"""Build the offline lab into OUTPUT/lab. Called by site/build.mjs."""

import argparse
import base64
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from sakust.compiler import compile_source_file


PROGRAMS = ('cart', 'words', 'records', 'threshold', 'release')


def compile_wasi(zig: str, name: str, tmp: Path) -> str:
    program = compile_source_file(HERE / f'{name}.sak')
    source = tmp / f'{name}.c'
    binary = tmp / f'{name}.wasm'
    source.write_text(program.emit_c(), encoding='ascii', newline='\n')
    # Keep the browser payload small, remove build paths and cap each guest at 32 MiB.
    subprocess.run([zig, 'cc', '-target', 'wasm32-wasi', '-std=c11', '-Oz', '-g0',
                    '-Wno-parentheses-equality', '-Wl,--strip-all', '-Wl,--max-memory=33554432',
                    source.name, '-lm', '-o', binary.name], cwd=tmp, check=True)
    return base64.b64encode(binary.read_bytes()).decode('ascii')


def build(destination: Path) -> None:
    out = (destination / 'lab').resolve()
    if out == HERE or out.is_relative_to(HERE):
        raise SystemExit('Choose a separate output directory for the generated lab')
    zig = shutil.which(os.environ.get('SAKUST_ZIG', 'zig'))
    if not zig:
        raise SystemExit('The Sakust lab needs Zig 0.14.1 on PATH or in SAKUST_ZIG')
    zig = str(Path(zig).resolve())
    version = subprocess.run([zig, 'version'], capture_output=True, text=True, check=True).stdout.strip()
    if version != '0.14.1':
        raise SystemExit(f'The Sakust lab requires Zig 0.14.1, found {version}')
    with tempfile.TemporaryDirectory(prefix='sakust-lab-') as tmp:
        programs = {name: compile_wasi(zig, name, Path(tmp)) for name in PROGRAMS}
    # A classic script with a Blob worker also runs from a local file:// archive.
    worker = (HERE / 'worker.js').read_text(encoding='utf-8')
    ui = '\n'.join((HERE / name).read_text(encoding='utf-8') for name in ('feedback.js', 'ui.js'))
    bundle = ("(() => {\n'use strict';\n"
              f'const programs = {json.dumps(programs)};\n'
              f'const workerSource = {json.dumps(worker)};\n'
              + ui + '\n})();\n')
    out.mkdir(parents=True, exist_ok=True)
    for filename in ['fragment.html', 'lab.css', *(f'{name}.sak' for name in PROGRAMS)]:
        shutil.copyfile(HERE / filename, out / filename)
    script = out / 'lab.js'
    script.write_text(bundle, encoding='utf-8', newline='\n')
    print(f'Sakust lab: {len(programs)} WASI commands, {script.stat().st_size} bytes of JavaScript')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    build(parser.parse_args().output)
