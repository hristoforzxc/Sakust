"""Verify the search demo as modules over HTTP and as one entirely offline file."""

import argparse
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory

from playwright.sync_api import expect, sync_playwright
from check_javascript import ROOT, origin
from sakust.library import build_library

EXAMPLE = ROOT / 'examples/web_search'
sys.path.insert(0, str(EXAMPLE))
from standalone import render


def check(browser, url, shots=None):
    ctx = browser.new_context(viewport={'width': 1340, 'height': 945}, locale='ru-RU')
    page = ctx.new_page()
    page.set_default_timeout(10000)
    errors, requests = [], []
    page.on('pageerror', lambda exc: errors.append(str(exc)))
    page.on('console', lambda msg: errors.append((msg.location, msg.text)) if msg.type == 'error' else None)
    page.on('requestfailed', lambda r: errors.append(r.url))
    ctx.on('request', lambda req: requests.append(req.url))
    if url.startswith('file:'):
        ctx.set_offline(True)
    page.goto(url)
    get = page.locator
    summary = get('#summary')
    expect(summary).to_have_text('Найдено 3 из 7', timeout=20000)
    expect(get('li mark')).to_have_text(['чай'] * 3)
    expect(get('li span')).to_have_text(['07', '04', '01'])
    expect(get('#time')).to_contain_text('мс')
    for w in (1340, 375, 320, 768):
        page.set_viewport_size({'width': w, 'height': 945})
        assert page.evaluate('document.documentElement.scrollWidth === innerWidth'), w
        if shots and w in (1340, 375):
            page.screenshot(path=shots / f'web-search-{w}.png', full_page=True)
    get('#query').fill('')
    get('#run').click()
    expect(summary).to_contain_text('Введи текст')
    get('#messages').fill('🍵 1\nкофе\n🍵 2 <b>текст</b>\n')
    get('#query').fill('🍵')
    get('#query').press('Enter')
    expect(summary).to_have_text('Найдено 2 из 3')
    expect(get('li b')).to_have_count(0)
    expect(get('li div').first).to_have_text('🍵 2 <b>текст</b>')
    get('#query').fill('кофе')

    def upload(data):
        get('#file').set_input_files({'name': 'Архив 💬.txt', 'mimeType': 'text/plain', 'buffer': data})

    upload(b'\xff')
    expect(summary).to_contain_text('UTF-8')
    upload(b'a' * 65537)
    expect(summary).to_contain_text('65 536')
    upload(('\ufeff' + ''.join(f'кофе {n}\r\n' for n in range(1, 10001))).encode())
    expect(summary).to_have_text('Найдено 10000 из 10000')
    expect(get('#messages')).to_be_hidden()
    expect(get('#filename')).to_have_text('Архив 💬.txt')
    expect(get('li')).to_have_count(20)
    expect(get('li div').first).to_have_text('кофе 10000')
    expect(get('li div').last).to_have_text('кофе 9981')
    get('#query').fill('Кофе')
    get('#run').click()
    expect(summary).to_have_text('Найдено 0 из 10000')
    expect(get('li')).to_have_count(0)
    # Start an emoji one byte before the first boundary and finish without LF.
    # Record exactly how much was read. A single full-file read must fail here.
    page.evaluate('''() => {
        window.reads = [];
        const read = Blob.prototype.arrayBuffer;
        Blob.prototype.arrayBuffer = function() {
            window.reads.push(this.size);
            return read.call(this);
        };
    }''')
    get('#query').fill('🍵')
    block = 1024 * 1024
    row = b'a' * 63 + b'\n'
    large = row * 16383 + b'x' * 63 + '🍵\r\n'.encode() + row * (16384 * 8) + '🍵 конец'.encode()
    upload(large)
    expect(summary).to_have_text('Найдено 2 из 147457', timeout=25000)
    expect(get('li span')).to_have_text(['147457', '16384'])
    expect(get('li div').first).to_have_text('🍵 конец')
    expect(get('#progress')).to_be_hidden()
    sizes = page.evaluate('window.reads')
    assert sizes == [block] * 9 + [len(large) - 9 * block], sizes
    # Stop while a read is pending and resume with a different input. A late
    # response must never change the new search results or start another read.
    page.evaluate('''() => {
        const read = Blob.prototype.arrayBuffer;
        Blob.prototype.arrayBuffer = function() {
            Blob.prototype.arrayBuffer = read;
            return new Promise(resolve => { window.resumeRead = () => resolve(read.call(this)); });
        };
    }''')
    get('#run').click()
    expect(get('#progress')).to_be_visible()
    expect(get('#run')).to_have_text('Стоп')
    get('#run').click()
    expect(summary).to_have_text('Поиск остановлен')
    expect(get('#progress')).to_be_hidden()
    get('#reset').click()
    expect(summary).to_have_text('Найдено 3 из 7')
    page.evaluate('window.resumeRead()')
    upload(b'')
    expect(summary).to_have_text('Найдено 0 из 0')
    upload(row * 16384 + b'\xff')
    expect(summary).to_contain_text('UTF-8')
    expect(get('li')).to_have_count(0)
    get('#reset').click()
    expect(summary).to_have_text('Найдено 3 из 7')
    expect(get('#messages')).to_be_visible()
    ctx.close()
    assert not errors, errors
    assert all(u.startswith(('blob:', url)) for u in requests), requests
    print('PASS', browser.version, url.split(':')[0], 'offline' if url.startswith('file:') else 'modules',
          'UTF-8, 9 MiB file, bounded reads, cancellation, recovery and mobile layout', flush=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--browser', nargs='+', choices=['chrome', 'chromium', 'firefox', 'webkit'], default=['chrome'])
    p.add_argument('--screenshots', type=Path)
    p.add_argument('--html', type=Path, help='exercise a packaged offline copy')
    args = p.parse_args()
    if args.screenshots:
        args.screenshots.mkdir(exist_ok=True, parents=True)
    with TemporaryDirectory(prefix='sakust-demo-') as folder, sync_playwright() as api:
        root = Path(folder)
        for filename in ('index.html', 'app.mjs', 'worker.mjs', 'stream.mjs', 'search.css'):
            shutil.copyfile(EXAMPLE / filename, root / filename)
        build_library(EXAMPLE / 'search.sak', ('search', 'search_block'), root / 'build/search.wasm', js=True)
        html = root / 'standalone.html'
        if args.html:
            shutil.copyfile(args.html, html)
        else:
            html.write_text(render(), 'utf-8')
        with origin(root) as url:
            for name in args.browser:
                browser = api.chromium.launch(channel='chrome') if name == 'chrome' else getattr(api, name).launch()
                try:
                    check(browser, url)
                    check(browser, html.as_uri(), args.screenshots if name == args.browser[0] else None)
                finally:
                    browser.close()


if __name__ == '__main__':
    main()
