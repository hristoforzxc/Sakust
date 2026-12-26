"""Create an offline file with the same module and UI used over HTTP."""

import argparse
from base64 import b64encode
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from sakust.library import build_library


def replace_once(text, before, after):
    if text.count(before) != 1:
        raise ValueError('Unexpected sync template: ' + before)
    return text.replace(before, after)


def render():
    def read(name):
        return (HERE / name).read_text('utf-8')

    with TemporaryDirectory(prefix='sakust-sync-') as folder:
        wasm, js, _ = build_library(HERE / 'sync.sak', ('apply_batch', 'unread'), Path(folder) / 'sync.wasm', js=True)
        binary = b64encode(wasm.read_bytes()).decode('ascii')
        module, separator, _ = js.read_text('utf-8').partition('export { createSakust, SakustError };')
        if not separator:
            raise ValueError('Unexpected JS runtime format')
    loader = "const loadSakust = () => createSakust(Uint8Array.from(atob('" + binary + "'), c => c.charCodeAt(0)));"
    app = replace_once(read('app.mjs'), "import { loadSakust, SakustError } from './build/sync.mjs';", module + loader)
    app = replace_once(app, "import { encodeEvents } from './records.mjs';", read('records.mjs'))
    html = replace_once(read('index.html'), '<link rel="stylesheet" href="sync.css">',
                        '<style>\n' + read('sync.css') + '</style>')
    return replace_once(html, '<script type="module" src="app.mjs"></script>',
                        '<script type="module">\n' + app + '</script>')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path, nargs='?', default=HERE / 'build/sync.html')
    dest = parser.parse_args().output
    if dest.suffix != '.html' or dest.resolve() == HERE / 'index.html' or dest.is_symlink():
        parser.error('Choose a separate .html output file')
    page = render()
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(page, encoding='utf-8', newline='\n')
    print('Built', dest, dest.stat().st_size, 'bytes')
