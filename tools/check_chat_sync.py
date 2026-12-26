"""Check delivery, interrupted imports and byte-identical downloads in a real browser."""

import argparse
from pathlib import Path
import shutil
import struct
from tempfile import TemporaryDirectory

from playwright.sync_api import expect, sync_playwright
from check_javascript import ROOT, origin
from examples.chat_sync.standalone import render
from sakust.library import build_library


EXAMPLE = ROOT / 'examples/chat_sync'


def check(browser, url, shots=None):
    ctx = browser.new_context(viewport={'width': 1280, 'height': 900}, locale='ru-RU')
    page = ctx.new_page()
    errors, requests = [], []
    page.set_default_timeout(12000)
    page.on('pageerror', lambda exc: errors.append(str(exc)))
    page.on('console', lambda msg: errors.append((msg.location, msg.text)) if msg.type == 'error' else None)
    page.on('requestfailed', lambda req: errors.append(req.url))
    ctx.on('request', lambda req: requests.append(req.url))
    if url.startswith('file:'):
        ctx.set_offline(True)
    page.goto(url)
    get = page.locator
    status = get('#status')

    def expect_counts(*counts):
        expect(get('#total')).to_have_text(str(sum(counts)))
        expect(get('#chats b')).to_have_text(list(map(str, counts)))

    def fit(width):
        page.set_viewport_size({'width': width, 'height': 900})
        assert page.evaluate('document.documentElement.scrollWidth === innerWidth'), width

    def upload(which, data):
        get('#' + which).set_input_files({'name': 'чаты <b>1.bin',
                                         'mimeType': 'application/octet-stream', 'buffer': data})

    def download(want):
        with page.expect_download() as saved:
            get('#save').click()
        assert saved.value.suggested_filename == 'sakust-chats.bin'
        assert saved.value.path().read_bytes() == struct.pack('<6I', *want)

    expect(status).to_have_text('Принято 6 событий', timeout=20000)
    expect_counts(2, 1, 0)
    for width in (1280, 375, 320, 820):
        fit(width)
        if shots and width in (1280, 375):
            page.screenshot(path=shots / f'sync-{width}.png', full_page=True)
    get('#receive').press('Enter')
    expect_counts(3, 1, 0)
    get('#repeat').click()
    expect(status).to_have_text('Повтор №3 пропущен')
    expect_counts(3, 1, 0)
    get('#gap').click()
    expect(status).to_have_text('Пропущено событие №5')
    expect_counts(3, 1, 0)
    get('summary').click()
    download([3, 3, 1, 1, 3, 0])
    get('#repair').click()
    expect(status).to_have_text('Порядок восстановлен')
    expect_counts(6, 1, 0)
    get('#chats button').nth(1).click()
    get('#read').click()
    expect_counts(6, 0, 0)
    expect(get('#read')).to_be_disabled()
    get('#repeat').click()
    expect_counts(6, 0, 0)
    download([6, 6, 2, 0, 3, 0])
    get('#reset').click()
    expect_counts(2, 1, 0)
    upload('snapshot', bytes(23))
    expect(status).to_have_text('Снимок не загружен')
    upload('snapshot', struct.pack('<6I', 1, 1, 0, 1, 0, 0))
    expect(get('#reason')).to_contain_text('превышает')
    expect_counts(2, 1, 0)
    high = 2**32 - 1
    upload('snapshot', struct.pack('<6I', *([high] * 6)))
    expect(status).to_have_text('Снимок открыт')
    expect_counts(high, high, high)
    expect(get('#reason b')).to_have_count(0)
    expect(get('#receive')).to_be_disabled()
    expect(get('#gap')).to_be_disabled()
    for width in (320, 375, 865, 1280):
        fit(width)
    download([high] * 6)
    # Check that a failure in the last block cannot publish earlier changes.
    event = struct.Struct('<IIII').pack
    data = b''.join(event(2, n, 0, 40) for n in range(1, 65537))
    page.evaluate('''() => {
        window.reads = [];
        const read = Blob.prototype.arrayBuffer;
        Blob.prototype.arrayBuffer = function() {
            window.reads.push(this.size);
            return read.call(this);
        };
    }''')
    upload('events', data + event(2, 65538, 1, 0))
    expect(get('#reason')).to_contain_text('1048576')
    expect(get('#reason')).to_contain_text('№65537')
    expect_counts(high, high, high)
    assert page.evaluate('window.reads') == [1048576, 16]
    upload('events', data + b'x')
    expect(get('#reason')).to_contain_text('короче 16')
    expect_counts(high, high, high)
    upload('events', data + event(2, 65537, 0, 47) + event(1, 1, 0, 10))
    expect(status).to_contain_text('65538')
    expect_counts(0, 1, 65537)
    expect(get('#repeat')).to_be_disabled()
    download([0, 0, 1, 1, 65537, 65537])
    page.evaluate('''() => {
        const read = Blob.prototype.arrayBuffer;
        Blob.prototype.arrayBuffer = function() {
            Blob.prototype.arrayBuffer = read;
            return new Promise(resolve => { window.resume = () => resolve(read.call(this)); });
        };
    }''')
    upload('events', data)
    expect(get('progress')).to_be_visible()
    expect(get('#reset')).to_be_disabled()
    get('#stop').click()
    expect(status).to_have_text('Чтение остановлено')
    expect_counts(0, 1, 65537)
    upload('events', event(1, 1, 0, 10))
    expect_counts(0, 1, 0)
    page.evaluate('window.resume()')
    download([0, 0, 1, 1, 0, 0])
    upload('events', b'')
    expect_counts(0, 0, 0)
    expect(get('progress')).to_be_hidden()
    get('#receive').click()
    expect_counts(1, 0, 0)
    ctx.close()
    assert not errors, errors
    assert all(u.startswith(('blob:', url)) for u in requests), requests
    print('PASS', browser.version, url.split(':')[0], 'replay, gaps, recovery, downloads, bounded imports, cancellation, layout',
          flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--browser', nargs='+', choices=['chrome', 'chromium', 'firefox', 'webkit'], default=['chrome'])
    parser.add_argument('--screenshots', type=Path)
    parser.add_argument('--html', type=Path, help='also check this packaged offline copy')
    opts = parser.parse_args()
    if opts.screenshots:
        opts.screenshots.mkdir(exist_ok=True, parents=True)
    with TemporaryDirectory(prefix='sakust-sync-') as folder, sync_playwright() as api:
        root = Path(folder)
        for name in ('index.html', 'app.mjs', 'records.mjs', 'sync.css'):
            shutil.copyfile(EXAMPLE / name, root / name)
        build_library(EXAMPLE / 'sync.sak', ('apply_batch', 'unread'), root / 'build/sync.wasm', js=True)
        html = root / 'standalone.html'
        if opts.html:
            shutil.copyfile(opts.html, html)
        else:
            html.write_text(render(), encoding='utf-8')
        with origin(root) as url:
            for name in opts.browser:
                browser = api.chromium.launch(channel='chrome') if name == 'chrome' else getattr(api, name).launch()
                try:
                    check(browser, url)
                    check(browser, html.as_uri(), opts.screenshots if name == opts.browser[0] else None)
                finally:
                    browser.close()


if __name__ == '__main__':
    main()
