"""Build the standalone Clang worker from an installed, pinned YoWASP package."""

import base64
import gzip
import hashlib
import io
import json
from pathlib import Path
import tempfile

VERSION = '22.0.0-git20695-13'
# npm verifies the tarball at install time. Recheck each file before embedding it.
SHA256 = {
    'package.json': '03b2362318a41e994c4ef2c3d6459e4e728a24d2e7514b3256058e2477d5e5f3',
    'gen/bundle.js': 'd0af4569bff0c5b50fa51916ebec3d8ec1f7e8721adadbcbb43207434e4305eb',
    'gen/llvm.core.wasm': '543493113384141ee3a5a0007ed1064b9bce7e2db9636d0286c601d7d2c6af60',
    'gen/llvm.core2.wasm': '960c326eb9b5db7aedbc169540421587a2d3f3ff987e93d6ad5b4da43430ffd4',
    'gen/llvm.core3.wasm': '63680c043192abac4700bbda6a78e4c19b139fa086b1e872d1c6915d37a428a8',
    'gen/llvm.core4.wasm': 'f544dc9cc46f88a0f22d1b839a4fb0853dce2d6e231d880bd19754c59a5a234d',
    'gen/llvm-resources.tar': '3687836b08a7412da059c8ca041610a62fd74ec7b7e04f789f95a7f7ac2a4915',
}
BANNER = (f'// YoWASP Clang {VERSION}. Modified for Sakust: local gzip assets, '
          'resource base URL and classic worker.\n')
EXPORTS = 'export {\n  Exit,\n  commands,\n  runClang,\n  runLLVM,\n  version\n};'
FACTORY = '''    globalThis.makeSakustClangWorker = function () {
        const url = URL.createObjectURL(new Blob([source], {type: 'text/javascript'}));
        try {
            const worker = new Worker(url, {name: 'Sakust Clang'});
            worker.releaseURL = () => URL.revokeObjectURL(url);
            worker.addEventListener('message', worker.releaseURL, {once: true});
            return worker;
        } catch (error) {
            URL.revokeObjectURL(url);
            throw error;
        }
    };
})();
'''


def _verified(package: Path, name: str) -> bytes:
    path = package / name
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != SHA256[name]:
        raise ValueError(f'Unexpected SHA-256 for {path}. Reinstall @yowasp/clang {VERSION}.')
    return raw


def _bundle(package: Path) -> str:
    metadata = json.loads(_verified(package, 'package.json'))
    if (metadata.get('name'), metadata.get('version')) != ('@yowasp/clang', VERSION):
        raise ValueError(f'Expected @yowasp/clang {VERSION} in {package}')
    script = _verified(package, 'gen/bundle.js').decode('utf-8').rstrip()
    if (script.count('fetch2 = globalThis.fetch;') != 1 or script.count('import.meta.url') != 6
            or not script.endswith(EXPORTS)):
        raise ValueError('Unexpected YoWASP module layout')
    # Blob module workers fail on file:// in Chromium. The adapter and loader
    # live in the same classic worker, so no module exports or network are needed.
    script = script.removesuffix(EXPORTS).replace('fetch2 = globalThis.fetch;',
                                                  'fetch2 = sakustReadEmbedded;')
    script = script.replace('import.meta.url', '"https://compiler.invalid/"')
    return "'use strict';\n" + BANNER + script


def _pack(raw: bytes) -> str:
    # GzipFile fixes the OS byte to 255 across Python 3.11+ platforms and
    # omits both the file name and wall-clock timestamp from the archive.
    output = io.BytesIO()
    with gzip.GzipFile(filename='', fileobj=output, mode='wb', compresslevel=7, mtime=0) as stream:
        stream.write(raw)
    return base64.b64encode(output.getvalue()).decode('ascii')


def build(package_path: Path, dest_js: Path) -> None:
    """Write clang.js atomically, using only local inputs. See clang-NOTICES.txt."""
    package = Path(package_path)
    target = Path(dest_js)
    script = _bundle(package)
    adapter = Path(__file__).with_name('clang-worker.js').read_text(encoding='utf-8')
    target.parent.mkdir(parents=True, exist_ok=True)
    # Stream assets individually to avoid retaining two copies of the whole
    # script and all 104 MB of uncompressed compiler resources simultaneously.
    temporary = tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', newline='\n',
                                            dir=target.parent, delete=False)
    path = Path(temporary.name)
    try:
        with temporary as out:
            out.write(BANNER + '(() => {\n    const source = ')
            out.write(json.dumps(script + '\nconst sakustPacked = {')[:-1])
            separator = ''
            for key in SHA256:
                if key.endswith(('.wasm', '.tar')):
                    # Only the fixed resource names and base64 enter this literal.
                    prefix = separator + json.dumps(Path(key).name) + ':"'
                    out.write(json.dumps(prefix)[1:-1])
                    out.write(_pack(_verified(package, key)))
                    out.write('\\"')
                    separator = ','
            out.write(json.dumps('};\n' + adapter, ensure_ascii=False)[1:] + ';\n')
            out.write(FACTORY)
        path.replace(target)
    finally:
        path.unlink(missing_ok=True)
