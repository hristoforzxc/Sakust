"""Build the Sakust -> C11 worker from the checkout and a pinned Pyodide install."""

import argparse
import hashlib
import json
from pathlib import Path
import tempfile

from clang import _pack

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
VERSION = '314.0.8'
SHA256 = {
    'package.json': 'cf0265c994f7de049944185538891e5d5c362ebef249e08b145ce64c3a562dd6',
    'pyodide.mjs': '1bb8cc14f9405aaa7cd4e00c12edd0a8539de9cc026618d6ee5a9663f367dc70',
    'pyodide-lock.json': '5dc2fc119108bc148c7457dc86e7675b5c87e1cafd420b9c34c1eaef7b36c010',
    'pyodide.asm.mjs': '22514b8be6980e28a02c8b1d6387ce8dfe666fc4edf8d547cff5dce29ff4d972',
    'pyodide.asm.wasm': 'e14d49ceca9b4a0e274ea918f3a898de2d3880b6e5573a6cfe1a2267ecc70329',
    'python_stdlib.zip': '2bd3394a145bfbbe5bbc9d9d6ab9136abbb986c6fef6c142b3a2962227aa5c28',
}
FACTORY = """;
    globalThis.makeSakustFrontendWorker = function () {
        // Chromium rejects module workers at blob:null URLs on file: pages.
        // Use a tiny data: bootstrap there. Runtime assets travel in a message.
        const local = location.protocol === 'file:';
        const url = local ? 'data:text/javascript;charset=utf-8,' + encodeURIComponent(source)
            : URL.createObjectURL(new Blob([source], {type: 'text/javascript'}));
        let worker;
        try {
            worker = new Worker(url, {name: 'Sakust compiler', type: 'module'});
            if (!local) {
                worker.releaseURL = () => URL.revokeObjectURL(url);
                worker.addEventListener('message', worker.releaseURL, {once: true});
            }
            worker.postMessage(packed);
            return worker;
        } catch (error) {
            worker?.terminate();
            if (!local) URL.revokeObjectURL(url);
            throw error;
        }
    };
})();
"""


def verified(package: Path, name: str) -> bytes:
    raw = (package / name).read_bytes()
    if hashlib.sha256(raw).hexdigest() != SHA256[name]:
        raise ValueError(f'Unexpected SHA-256 for {name}. Reinstall pyodide {VERSION}.')
    return raw


def sources() -> dict[str, str]:
    package = ROOT / 'sakust'
    files = {path.relative_to(ROOT).as_posix(): path.read_text(encoding='utf-8')
             for pattern in ('*.py', 'std/*.sak', 'runtime/*.h') for path in sorted(package.glob(pattern))}
    files['frontend.py'] = (HERE / 'frontend.py').read_text(encoding='utf-8')
    files['check_practice.py'] = (ROOT / 'tools/check_practice.py').read_text(encoding='utf-8')
    required = {'sakust/' + name + '.py' for name in (
        '__init__', 'compiler', 'integers', 'lexer', 'parser', 'checker', 'codegen', 'editor', 'formatter',
        'format_cli', 'signature_help')}
    required.update({'sakust/std/json.sak', 'sakust/runtime/io.h'})
    if required - files.keys():
        raise ValueError(f'Missing compiler files: {sorted(required - files.keys())}')
    return files


def build(package: Path, target: Path) -> None:
    info = json.loads(verified(package, 'package.json'))
    if (info.get('name'), info.get('version')) != ('pyodide', VERSION):
        raise ValueError(f'Expected pyodide {VERSION} in {package}')
    assets = {name: _pack(verified(package, name)) for name in SHA256 if name != 'package.json'}
    files = sources()
    assets['sources'] = _pack(json.dumps(files, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode())
    adapter = (HERE / 'frontend-worker.js').read_text(encoding='utf-8')
    worker = 'self.onmessage = event => {\nconst packed = event.data;\n' + adapter + '\n};\n'
    payload = ('// Pyodide ' + VERSION + ' · see frontend-NOTICES.txt\n(() => {\n    const packed = '
               + json.dumps(assets, separators=(',', ':')) + ';\n    const source = '
               + json.dumps(worker, ensure_ascii=False) + FACTORY).encode()
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as directory:
        path = Path(directory) / 'frontend.js'
        path.write_bytes(payload)
        path.replace(target)
    print(f'Sakust frontend: {len(files)} sources, {len(payload)} bytes, sha256 {hashlib.sha256(payload).hexdigest()}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('destination', type=Path)
    parser.add_argument('--pyodide', type=Path, default=HERE / 'node_modules' / 'pyodide')
    args = parser.parse_args()
    build(args.pyodide, args.destination)
