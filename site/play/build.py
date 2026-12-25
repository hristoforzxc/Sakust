"""Assemble the two offline compilers. No downloads at build or run time."""

import argparse
from pathlib import Path
import shutil

import build_frontend
import clang

HERE = Path(__file__).resolve().parent


def build(target: Path):
    out = target.resolve()
    if out == HERE or out.is_relative_to(HERE):
        raise SystemExit('Choose an output directory outside site/play')
    packages = HERE / 'node_modules'
    if not all((packages / pkg / 'package.json').is_file() for pkg in ('pyodide', '@yowasp/clang')):
        raise SystemExit('Run npm --prefix site/play ci --ignore-scripts --no-audit --no-fund')
    build_frontend.build(packages / 'pyodide', out / 'frontend.js')
    clang.build(packages / '@yowasp/clang', out / 'clang.js')
    for name in ['clang-NOTICES.txt', 'frontend-NOTICES.txt']:
        shutil.copyfile(HERE / name, out / name)
    print('Sakust Clang:', (out / 'clang.js').stat().st_size, 'bytes')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('destination', type=Path)
    build(parser.parse_args().destination)
