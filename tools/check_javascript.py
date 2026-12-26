"""Exercise generated JS bindings from an isolated loopback origin in a real browser."""

import argparse
from contextlib import contextmanager
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
from threading import Thread

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'tests')]
from sakust.library import build_library
from test_javascript import EXPORTS, SOURCE


class Modules(SimpleHTTPRequestHandler):
    extensions_map = {**SimpleHTTPRequestHandler.extensions_map, '.mjs': 'text/javascript', '.wasm': 'application/wasm'}

    def log_request(self, code='-', size='-'):
        if code not in (200, 304):
            super().log_request(code, size)


@contextmanager
def origin(root):
    with ThreadingHTTPServer(('127.0.0.1', 0), partial(Modules, directory=str(root))) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f'http://127.0.0.1:{server.server_port}/'
        finally:
            server.shutdown()
            thread.join()


def exercise(browser, url):
    page = browser.new_page()
    errors = []
    page.on('pageerror', lambda e: errors.append(str(e)))
    page.on('requestfailed', lambda r: errors.append(r.url))
    page.goto(url)
    got = page.evaluate('''async () => {
        const {exercise} = await import('./js_bridge.mjs');
        const data = await (await fetch('./messages.wasm')).arrayBuffer();
        return await exercise(data);
    }''')
    if got != 'PASS' or errors:
        raise AssertionError((got, errors))
    page.close()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--browser', nargs='+', choices=['chrome', 'chromium', 'firefox', 'webkit'], default=['chrome'])
    args = p.parse_args()
    with TemporaryDirectory(prefix='sakust-browser-') as folder, sync_playwright() as api:
        root = Path(folder)
        build_library(SOURCE, EXPORTS, root / 'messages.wasm', js=True)
        shutil.copyfile(ROOT / 'tests/js_bridge.mjs', root / 'js_bridge.mjs')
        (root / 'index.html').write_text('<!doctype html><meta charset="utf-8"><link rel="icon" href="data:,">', 'ascii')
        with origin(root) as url:
            for name in args.browser:
                browser = api.chromium.launch(channel='chrome') if name == 'chrome' else getattr(api, name).launch()
                try:
                    exercise(browser, url)
                    print(f'PASS {name} {browser.version}, JS exports, memory growth, errors and recovery', flush=True)
                finally:
                    browser.close()


if __name__ == '__main__':
    main()
