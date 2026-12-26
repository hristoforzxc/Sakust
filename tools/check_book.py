"""Exercise the extracted, offline reader with the system Chrome and Playwright."""

import argparse
from pathlib import Path
import re
from urllib.parse import unquote

from playwright.sync_api import expect, sync_playwright


def check_files(page, root):
    links = page.locator('a[href]').evaluate_all('(links) => links.map(a => a.getAttribute("href"))')
    ids = page.locator('[id]').evaluate_all('(nodes) => nodes.map(n => n.id)')
    assert len(ids) == len(set(ids)), 'duplicate HTML id'
    for link in links:
        if link.startswith('#'):
            assert unquote(link[1:]) in ids, link
        elif not link.startswith(('https://', 'http://')):
            path, _, fragment = link.partition('#')
            target = (root / unquote(path)).resolve()
            assert target.is_relative_to(root) and target.exists(), link
            if fragment:
                assert f'id="{unquote(fragment)}"' in target.read_text('utf-8'), link

    articles = page.locator('article').evaluate_all('''nodes => nodes.map(a => ({
        doc: a.querySelector('.meta a').getAttribute('href'),
        blocks: [...a.querySelectorAll('figure')].map(f => [
            f.querySelector('pre code').textContent,
            f.querySelector('a[download]')?.getAttribute('href')
        ])
    }))''')
    fence = re.compile(r'^```\S*\n(.*?)^```[ \t]*$', re.M | re.S)
    solutions = set()
    files = {'src/course/README.md', 'src/README.md', 'src/benchmarks/README.md',
             'src/docs/reference.ru.md', 'src/docs/comparison.ru.md'}
    files.update(p.relative_to(root).as_posix() for p in (root / 'src/course').glob('[0-9]*.md'))
    assert len(files) == len(articles) and files == {a['doc'] for a in articles}
    for item in articles:
        source = (root / item['doc']).read_text('utf-8')
        assert fence.findall(source) == [code for code, _ in item['blocks']], item['doc']
        for code, href in item['blocks']:
            if href:
                assert (root / href).read_bytes() == code.encode(), href
                solutions.add(href)
    assert solutions == {p.relative_to(root).as_posix() for p in (root / 'solutions').glob('*.sak')}
    broken_imgs = page.locator('img').evaluate_all('(imgs) => imgs.filter(i => !i.complete || i.naturalWidth === 0).map(i => i.getAttribute("src"))')
    assert not broken_imgs, f'broken images: {broken_imgs}'
    print('PASS reader:', len(files), 'pages,', len(links), 'links,', sum(len(a['blocks']) for a in articles),
          'verbatim blocks,', len(solutions), 'solutions')


def check_reader(page, root):
    errors = []
    page.on('pageerror', lambda exc: errors.append(str(exc)))
    page.on('request', lambda req: errors.append(req.url) if not req.url.startswith('file:') else None)
    page.on('console', lambda msg: errors.append(msg.text) if msg.type == 'error' else None)
    page.set_default_timeout(7000)
    page.goto((root / 'index.html').as_uri())
    check_files(page, root)
    expect(page.locator('article:visible')).to_have_id('intro')
    academy = page.locator('nav a[href="academy/index.html"]')
    if (root / 'academy').exists():
        expect(academy).to_have_count(1)
        for name in ('index.html', 'practice.html', 'lab.html', 'play.html'):
            if (root / 'academy' / name).is_file():
                expect(page.locator(f'#intro a[href="academy/{name}"]')).to_have_count(1)
        practice = page.context.new_page()
        try:
            practice.goto((root / 'academy/index.html').as_uri())
            expect(practice.locator('h1')).to_contain_text('Sakust')
            practice.locator('main a[href="lab.html"]').first.click()
            expect(practice.locator('#lab-input')).to_be_visible()
            practice.locator('.lab-console button[type=submit]').press('Enter')
            expect(practice.locator('#lab-output')).to_contain_text('720')
        finally:
            practice.close()
        print('PASS offline academy and cart command in the Windows kit')
    else:
        expect(academy).to_have_count(0)
    page.keyboard.press('Tab')
    expect(page.locator('.skip')).to_be_focused()
    page.keyboard.press('Enter')
    expect(page.locator('main')).to_be_focused()
    page.locator('nav [href="#ch33"]').click()
    expect(page.locator('article:visible')).to_have_id('ch33')
    page.locator('#ch33 [rel=prev]').click()
    expect(page.locator('article:visible')).to_have_id('ch32')
    page.locator('#ch32 [rel=next]').click()
    expect(page.locator('article:visible')).to_have_id('ch33')
    with page.expect_download() as event:
        page.locator('#ch33 a[download]').first.click()
    download = event.value
    assert download.path().read_bytes() == (root / 'solutions' / download.suggested_filename).read_bytes()
    copy = page.locator('#ch33 figcaption button').first
    copy.click()
    expect(copy).to_have_text(re.compile('Скопировано|Выделено'))
    page.locator('#ch33 [href="#reference--stddir"]').click()
    expect(page.locator('#reference--stddir')).to_be_focused()
    assert page.locator('#reference--stddir').bounding_box()['y'] >= page.locator('header').bounding_box()['height']
    page.go_back()
    expect(page.locator('article:visible')).to_have_id('ch33')
    page.locator('#ch33 [rel=next]').click()
    expect(page.locator('article:visible')).to_have_id('ch34')
    page.locator('#ch34 [rel=next]').click()
    expect(page.locator('article:visible')).to_have_id('ch35')
    page.locator('#ch35 [rel=next]').click()
    expect(page.locator('article:visible')).to_have_id('ch36')
    page.locator('#ch36 [rel=next]').click()
    expect(page.locator('article:visible')).to_have_id('ch37')
    page.locator('#ch37 [rel=next]').click()
    expect(page.locator('article:visible')).to_have_id('ch38')
    page.locator('#ch38 [rel=next]').click()
    expect(page.locator('article:visible')).to_have_id('ch39')
    page.locator('#ch39 [rel=next]').click()
    expect(page.locator('article:visible')).to_have_id('ch40')
    with page.expect_download() as event:
        page.locator('#ch40 a[download]').first.click()
    latest = event.value
    assert latest.suggested_filename == '40-search-1.sak'
    assert latest.path().read_bytes() == (root / 'solutions' / latest.suggested_filename).read_bytes()
    page.locator('#ch40 [rel=next]').click()
    expect(page.locator('article:visible')).to_have_id('ch41')
    with page.expect_download() as event:
        page.locator('#ch41 a[download]').nth(1).click()
    client = event.value
    assert client.suggested_filename == '41-registry-2.sak'
    assert client.path().read_bytes() == (root / 'solutions' / client.suggested_filename).read_bytes()
    page.locator('#ch41 [rel=next]').click()
    expect(page.locator('article:visible')).to_have_id('ch42')
    with page.expect_download() as event:
        page.locator('#ch42 a[download]').last.click()
    totals = event.value
    assert totals.suggested_filename == '42-money-3.sak'
    assert totals.path().read_bytes() == (root / 'solutions' / totals.suggested_filename).read_bytes()
    page.locator('#ch42 [rel=next]').click()
    expect(page.locator('article:visible')).to_have_id('ch43')
    with page.expect_download() as event:
        page.locator('#ch43 a[download]').last.click()
    issues = event.value
    assert issues.suggested_filename == '43-reconcile-2.sak'
    assert issues.path().read_bytes() == (root / 'solutions' / issues.suggested_filename).read_bytes()
    page.locator('#ch43 [rel=next]').click()
    expect(page.locator('article:visible')).to_have_id('ch44')
    with page.expect_download() as event:
        page.locator('#ch44 a[download]').last.click()
    summary = event.value
    assert summary.suggested_filename == '44-sort-csv-2.sak'
    assert summary.path().read_bytes() == (root / 'solutions' / summary.suggested_filename).read_bytes()
    page.locator('#ch44 [rel=next]').click()
    expect(page.locator('article:visible')).to_have_id('ch45')
    with page.expect_download() as event:
        page.locator('#ch45 a[download]').last.click()
    latency = event.value
    assert latency.suggested_filename == '45-arrays-3.sak'
    assert latency.path().read_bytes() == (root / 'solutions' / latency.suggested_filename).read_bytes()

    for chapter, filename in [(46, '46-lambdas-3.sak'), (47, '47-selection-2.sak'), (48, '48-release-2.sak'),
                              (49, '49-interpolation-3.sak'), (50, '50-json-fields-5.sak'),
                              (51, '51-json-patch-3.sak'), (52, '52-storage-3.sak')]:
        page.locator(f'#ch{chapter - 1} [rel=next]').click()
        expect(page.locator('article:visible')).to_have_id(f'ch{chapter}')
        with page.expect_download() as event:
            page.locator(f'#ch{chapter} a[download]').last.click()
        lesson = event.value
        assert lesson.suggested_filename == filename
        assert lesson.path().read_bytes() == (root / 'solutions' / filename).read_bytes()

    search = page.locator('#query')
    for width in [1366, 320]:
        page.set_viewport_size({'width': width, 'height': 740})
        search.fill('запрос-без-совпадений-425')
        expect(page.locator('#count')).to_contain_text('Совпадений нет')
        search.fill('FD_READDIR')
        expect(page.locator('#hits mark').first).to_have_text('fd_readdir', ignore_case=True)
        search.press('Enter')
        expect(page.locator('article:visible')).to_have_id('reference')
        expect(page.locator('#reference--stddir')).to_be_focused()
        search.fill('магазина прислали')
        page.locator('#hits a[href^="#ch33--"]').first.click()
        expect(page.locator('article:visible')).to_have_id('ch33')
        page.keyboard.press('Escape')
        if width == 320:
            page.locator('#menu').click()
            expect(page.locator('main')).to_have_attribute('inert', '')
            page.locator('nav [href="#ch01"]').click()
            expect(page.locator('article:visible')).to_have_id('ch01')
            expect(page.locator('aside')).to_be_hidden()
            search.fill('std.dir')
            page.locator('#menu').click()
            expect(page.locator('nav')).to_be_visible()
            page.keyboard.press('Escape')
        overflow = page.evaluate('''() => {
            const bad = [];
            for (const a of document.querySelectorAll('article')) {
                const wasHidden = a.hidden;
                a.hidden = false;
                if (a.scrollWidth > a.clientWidth + 1 || document.body.scrollWidth > innerWidth) bad.push(a.id);
                a.hidden = wasHidden;
            }
            return bad;
        }''')
        assert not overflow, (width, overflow)
    assert not errors, errors
    print('PASS offline Chrome: keyboard, history, anchors, search, copy, download, 1366px and 320px')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('kit', type=Path)
    with sync_playwright() as api:
        browser = api.chromium.launch(channel='chrome', headless=True)
        try:
            context = browser.new_context(offline=True)
            try:
                check_reader(context.new_page(), parser.parse_args().kit.resolve())
            finally:
                context.close()
        finally:
            browser.close()
