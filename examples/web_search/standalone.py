"""Bundle the working demo, JS wrapper and WASM into a single offline HTML file."""

import argparse
from base64 import b64encode
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from sakust.library import build_library


def replace_once(source, before, after):
    if source.count(before) != 1:
        raise ValueError('Unrecognized demo template: ' + before)
    return source.replace(before, after)


def render():
    def read(name):
        return (HERE / name).read_text('utf-8')

    with TemporaryDirectory(prefix='sakust-web-') as temp:
        wasm, js, _ = build_library(HERE / 'search.sak', ('search', 'search_block'), Path(temp) / 'search.wasm', js=True)
        binary = b64encode(wasm.read_bytes()).decode('ascii')
        # Module workers from file:// have an opaque origin in Chromium.
        # Embed the generated runtime in a classic worker and omit the URL loader.
        module, separator, _ = js.read_text('utf-8').partition('export { createSakust, SakustError };')
        if not separator:
            raise ValueError('Unexpected JS runtime format')
    worker = replace_once(read('worker.mjs'), "import { loadSakust } from './build/search.mjs';", module)
    stream = replace_once(read('stream.mjs'), 'export class TranscriptSearch', 'class TranscriptSearch')
    worker = replace_once(worker, "import { TranscriptSearch } from './stream.mjs';", stream)
    worker = replace_once(worker, 'const openLibrary = loadSakust;',
                          "const openLibrary = async () => createSakust(Uint8Array.from(atob('" + binary +
                          "'), c => c.charCodeAt(0)));")
    # A blob URL keeps the worker on the page's origin, including on file://.
    # The worker contains both the compiled module and all of its bindings.
    source = json.dumps(worker, ensure_ascii=False).replace('<', r'\u003c')
    app = replace_once(read('app.mjs'), "const worker = new Worker('./worker.mjs', { type: 'module' });",
                       "const url = URL.createObjectURL(new Blob([" + source + "], { type: 'text/javascript' }));\n"
                       "const worker = new Worker(url);\n"
                       "worker.addEventListener('message', () => URL.revokeObjectURL(url), { once: true });")
    html = replace_once(read('index.html'), '<link rel="stylesheet" href="search.css">',
                        '<style>\n' + read('search.css') + '</style>')
    return replace_once(html, '<script type="module" src="app.mjs"></script>',
                        '<script type="module">\n' + app + '</script>')


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('output', type=Path, nargs='?', default=HERE / 'build/search.html')
    dest = p.parse_args().output
    if dest.suffix != '.html' or dest.resolve() == HERE / 'index.html' or dest.is_symlink():
        p.error('Choose a separate .html output file')
    page = render()
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(page, encoding='utf-8', newline='\n')
    print('Built', dest, dest.stat().st_size, 'bytes')
