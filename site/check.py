"""Check the generated course under a Pages-style URL prefix and over file://."""

import argparse
import base64
import gzip
import json
from contextlib import contextmanager
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import re
from threading import Thread
from urllib.parse import unquote, urlsplit

from playwright.sync_api import expect, sync_playwright

from diagnostics import EXERCISES, build_exercises


ROOT = Path(__file__).resolve().parents[1]
PREFIX = '/Sakust/'
FENCE = re.compile(r'^```\S*\n(.*?)^```[ \t]*$', re.S | re.M)


@contextmanager
def serve(root):
    class Handler(SimpleHTTPRequestHandler):
        def translate_path(self, path):
            url = unquote(urlsplit(path).path)
            if url.startswith(PREFIX):
                target = (root / url[len(PREFIX):]).resolve()
                if target.is_relative_to(root):
                    return str(target)
            return str(root / 'not-found')

        def log_message(self, *_):
            pass

    with ThreadingHTTPServer(('127.0.0.1', 0), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f'http://127.0.0.1:{server.server_port}{PREFIX}'
        finally:
            server.shutdown()
            thread.join()


def fit(page, width, height=874):
    page.set_viewport_size({'width': width, 'height': height})
    actual = page.evaluate('document.documentElement.scrollWidth')
    assert actual == width, (page.url, width, actual)


def content(page, root, url, chapters, lab):
    docs = {path.with_suffix('.html').name: path for path in chapters}
    docs.update({
        'course.html': ROOT / 'course/README.md', 'reference.html': ROOT / 'docs/reference.ru.md',
        'compiler.html': ROOT / 'README.md', 'comparison.html': ROOT / 'docs/comparison.ru.md',
        'benchmarks.html': ROOT / 'benchmarks/README.md', 'coding.html': ROOT / 'site/lab/README.md',
        'checkout.html': ROOT / 'site/projects/checkout.md', 'release.html': ROOT / 'site/projects/release.md',
    })
    pages = {*docs, 'index.html', 'practice.html'}
    if lab:
        pages.add('lab.html')
    if (root / 'play.html').is_file():
        pages.add('play.html')
    assert pages == {f.name for f in root.glob('*.html')}, 'Missing or stale HTML'
    ids, links, solutions = {}, [], set()
    total = 0
    for name in sorted(pages):
        page.goto(url + name)
        state = page.evaluate('''() => ({
            ids: [...document.querySelectorAll('[id]')].map(el => el.id),
            links: [...document.querySelectorAll('[href],[src]')].map(el => el.getAttribute('href') ?? el.getAttribute('src')),
            code: [...document.querySelectorAll('article figure')].map(el => [
                el.querySelector('pre code').textContent, el.querySelector('a[download]')?.getAttribute('href')]),
            images: [...document.images].every(img => img.complete && img.naturalWidth > 0),
            main: document.querySelectorAll('main').length, title: document.title,
            labels: [...document.querySelectorAll('button, a')].every(el => el.textContent.trim() || el.getAttribute('aria-label')),
        })''')
        ids[name] = set(state['ids'])
        assert state['images'] and len(ids[name]) == len(state['ids']), name
        assert state['main'] == 1 and state['title'] and state['labels'], name
        links.extend((name, href) for href in state['links'])
        if name in docs:
            expected = FENCE.findall(docs[name].read_text('utf-8'))
            assert expected == [code for code, _ in state['code']], f'Changed code blocks in {name}'
            total += len(expected)
            for code, href in state['code']:
                if href:
                    assert (root / href).read_bytes() == code.encode(), (name, href)
                    solutions.add(href)
        fit(page, 320)
        fit(page, 1366)
    for name, href in links:
        parsed = urlsplit(href)
        if parsed.scheme in {'https', 'http'}:
            continue
        target = unquote(parsed.path) or name
        assert not parsed.scheme and (root / target).resolve().is_relative_to(root), (name, href)
        assert (root / target).is_file(), (name, href)
        if parsed.fragment:
            assert unquote(parsed.fragment) in ids[target], (name, href)
    assert solutions == {p.relative_to(root).as_posix() for p in (root / 'solutions').glob('*.sak')}
    print(f'PASS {len(pages)} pages, {len(links)} links, {total} verbatim blocks, {len(solutions)} downloads')


def comparison(page, url):
    """Compare every rendered series to the archived reports, including offline."""
    page.goto(url + 'comparison.html')
    chart = page.locator('#measure')
    expect(chart).to_be_visible()
    revision = re.search(r'\[Сборка ([0-9a-f]{7})\]', (ROOT / 'docs/comparison.ru.md').read_text('utf-8'))[1]
    folder = ROOT / 'benchmarks/results' / revision
    expected, expected_pairs = {}, {}
    embedded = json.loads(page.locator('#measure-downloads').text_content())
    assert set(embedded) == {p.name for p in folder.glob('*.json')}
    for path in folder.glob('*.json'):
        assert gzip.decompress(base64.b64decode(embedded[path.name], validate=True)) == path.read_bytes()
        suite, os = path.stem.split('-')
        report = json.loads(path.read_bytes())
        for key, case in report['cases'].items():
            entries = case['results']
            first, *others = entries
            for other in others:
                expected_pairs[f'{suite}/{key}/{os}/{other}'] = first
            # Read the archived objects independently of the site's packed chart rows.
            fields = {1: 'summary.median_ms', 2: 'summary.p95_ms', 3: 'summary.median_peak_rss_bytes',
                      4: 'heap.peak_bytes', 5: 'heap.requested_bytes', 6: 'heap.calls',
                      7: 'summary.median_cpu_ms', 8: 'summary.median_peak_commit_bytes'}
            if suite == 'roundtrip':
                fields.update({9: 'latency.active_ms', 10: 'latency.p50_us',
                               11: 'latency.p95_us', 12: 'latency.p99_us'})
            if suite == 'subscribers':
                for start, phase in ((13, 'single'), (17, 'wave')):
                    for offset, point in enumerate(('median_ms', 'p50_us', 'p95_us', 'p99_us')):
                        fields[start + offset] = f'latency.{phase}.{point}'
            for number, key_path in fields.items():
                values = []
                for name, result in entries.items():
                    if key_path.startswith('heap.') and 'heap' not in result:
                        continue
                    value = result
                    for part in key_path.split('.'):
                        value = value[part]
                    values.append((name, value))
                values = [v for v in values if v[1] is not None]
                if values:
                    expected[f'{suite}/{key}/{os}/{number}'] = [list(v) for v in sorted(values, key=lambda v: v[1])]
    actual = chart.evaluate('''root => {
        const [suite, task, os, metric] = root.querySelectorAll('select');
        const result = {};
        function choose(select, value) {
            select.value = value;
            select.dispatchEvent(new Event('change', {bubbles: true}));
        }
        for (const family of suite.options) {
          choose(suite, family.value);
          for (const host of os.options) {
            choose(os, host.value);
            for (const item of task.options) {
              choose(task, item.value);
              if (metric.selectedOptions[0].disabled) throw Error('Inactive metric');
              for (const option of metric.options) {
                if (+option.value > 8 && option.hidden !== option.disabled) throw Error('Wrong metric visibility');
                if (option.disabled) continue;
                choose(metric, option.value);
                const id = [suite.value, task.value, os.value, metric.value].join('/');
                if (id in result) throw Error('Repeated view ' + id);
                const rows = [...root.querySelectorAll('li')];
                const max = Number(rows.at(-1).dataset.value) || 1;
                const best = Number(rows[0].dataset.value);
                const link = new URL(root.querySelector('#measure-link').href);
                const params = ['suite', 'input', 'os', 'metric'].map(k => link.searchParams.get(k));
                if (params.join('/') !== id || link.hash !== '#measure') throw Error('Wrong chart link ' + id);
                const report = root.querySelector('#measure-file');
                const file = 'reports/' + suite.value + '-' + os.value + '.json';
                if (report.getAttribute('href') !== file || !report.hasAttribute('download')) throw Error('Wrong report ' + id);
                result[id] = rows.map(row => {
                    const value = Number(row.dataset.value);
                    if (row.classList.contains('minimum') !== (value === best)) throw Error('Incorrect minimum ' + id);
                    const percent = parseFloat(row.querySelector('.measure-track span').style.width);
                    if (Math.abs(percent - 100 * value / max) > .001) throw Error('Wrong scale ' + id);
                    const units = {3: 'КиБ', 4: 'Б', 5: 'Б', 6: 'шт.', 8: 'КиБ'};
                    const suffix = [10, 11, 12, 14, 15, 16, 18, 19, 20].includes(+metric.value) ?
                        'мкс' : units[metric.value] || 'мс';
                    const shown = row.lastElementChild.textContent;
                    if (!row.firstElementChild.textContent || !shown.endsWith(' ' + suffix)) throw Error('Wrong units ' + id);
                    const raw = Number(shown.slice(0, -suffix.length).split(/\\s/).join('').replace(',', '.'));
                    const wanted = suffix === 'КиБ' ? value / 1024 : value;
                    if (!Number.isFinite(raw) || Math.abs(raw - wanted) > .00051) throw Error('Wrong displayed amount ' + id);
                    return [row.dataset.program, value];
                });
              }
            }
          }
        }
        return result;
    }''')
    assert actual == expected and len(expected) > 100, sorted(set(actual) ^ set(expected))
    # The optional comparison keeps its pair in the shared URL. Derive all
    # common values from the reports, including zero counts and absent peaks.
    page.goto(url + 'comparison.html?suite=history&input=short&os=linux&metric=1&a=Sakust&b=Rust+memchr#measure')
    pair = page.locator('#measure-pair')
    expect(pair).to_have_attribute('open', '')
    expect(page.locator('#measure-first')).to_have_value('Sakust')
    expect(page.locator('#measure-second')).to_have_value('Rust memchr')
    pairs = chart.evaluate(r'''root => {
        const [family, task, os, metric, a, b] = root.querySelectorAll('select');
        function choose(select, name) {
            select.value = name;
            select.dispatchEvent(new Event('change', {bubbles: true}));
        }
        const values = {};
        for (const suite of family.options) {
            choose(family, suite.value);
            for (const host of os.options) {
                choose(os, host.value);
                for (const item of task.options) {
                    choose(task, item.value);
                    const names = Array.from(a.options, o => o.value);
                    if (names.length < 2) throw Error('No pair');
                    choose(a, names[0]);
                    for (const name of names.slice(1)) {
                        choose(b, name);
                        const id = [family.value, task.value, os.value].join('/');
                        const params = new URL(root.querySelector('#measure-link').href).searchParams;
                        if (params.get('a') !== names[0] || params.get('b') !== name || a.value !== names[0]) throw Error(id);
                        const fields = {};
                        for (const row of root.querySelectorAll('#measure-values tr')) {
                            const [, left, right, change] = row.cells;
                            const x = +left.dataset.value, y = +right.dataset.value;
                            fields[row.dataset.metric] = [x, y];
                            if (change.dataset.change !== (x < y ? 'lower' : x > y ? 'higher' : 'same')) throw Error(id);
                            if (!y) {
                                if (change.textContent !== '—') throw Error('Zero denominator ' + id);
                            } else {
                                const percent = (x - y) * 100 / y;
                                const raw = change.textContent.replace(/[\s%]/g, '').replace(',', '.').replace('−', '-');
                                if (raw.includes('<')) {
                                    if (Math.abs(percent) >= .005 || (percent < 0) !== raw.startsWith('-')) throw Error(raw);
                                } else if (!Number.isFinite(+raw) || Math.abs(+raw - percent) > .00501) throw Error(raw);
                            }
                        }
                        values[id + '/' + name] = [names[0], fields];
                    }
                }
            }
        }
        return values;
    }''')
    assert {key: row[0] for key, row in pairs.items()} == expected_pairs
    for entry, (a, fields) in pairs.items():
        key, b = entry.rsplit('/', 1)
        common = {}
        for metric in range(1, 21):
            values = dict(expected.get(f'{key}/{metric}', []))
            if a in values and b in values:
                common[str(metric)] = [values[a], values[b]]
        assert fields == common and '1' in fields, entry
    a, b = (page.locator('#measure-' + side) for side in ('first', 'second'))
    left, right = a.input_value(), b.input_value()
    a.select_option(right)
    expect(b).to_have_value(left)
    page.locator('#measure-link').click()
    expect(page.locator('#measure-first')).to_have_value(right)
    expect(page.locator('#measure-second')).to_have_value(left)
    expect(pair).to_have_attribute('open', '')
    for width in (320, 768, 1366):
        fit(page, width)
        assert pair.evaluate('el => el.scrollWidth <= el.clientWidth + 1')
    pair.locator('summary').click()
    expect(page.locator('#measure-link')).not_to_have_attribute('href', re.compile(r'.*&a='))
    print(f'PASS {len(pairs)} program pairs, common metrics, relative differences and shared URLs')
    if 'subscribers-linux.json' in embedded:
        page.goto(url + 'comparison.html?suite=subscribers&input=hall&os=linux&metric=20&a=Sakust+musl&b=Rattle#measure')
        expect(page.locator('#measure-case')).to_have_value('hall')
        expect(page.locator('#measure-info')).to_contain_text('768 по 32')
        expect(page.locator('#measure-note')).to_contain_text('с проверкой всех ответов')
        expect(page.locator('#measure-first')).to_have_value('Sakust musl')
        expect(page.locator('#measure-second')).to_have_value('Rattle')
        expect(chart.locator('li')).to_have_count(8)
        expect(chart.locator('tr[data-metric="20"] th')).to_contain_text('p99, мкс')
        for width in (320, 375, 768, 1366):
            fit(page, width)
            assert chart.evaluate('el => el.scrollWidth <= el.clientWidth + 1')
            assert pair.evaluate('el => el.scrollWidth <= el.clientWidth + 1')
        page.select_option('#measure-os', 'windows')
        expect(page.locator('#measure-case')).to_have_value('room')
        expect(page.locator('#measure-case option[value="hall"]')).to_have_count(0)
        expect(page.locator('#measure-first')).to_have_value('Sakust')
        expect(page.locator('#measure-second')).to_have_value('Rust release')
        expect(page.locator('#measure-metric')).to_have_value('20')
        expect(page.locator('#measure-note')).to_contain_text('WSAPoll')
        expect(page.locator('#measure-link')).to_have_attribute('href', re.compile('.*input=room&os=windows.*'))
        page.goto(url + 'comparison.html?suite=subscribers&input=hall&os=windows&metric=14#measure')
        expect(page.locator('#measure-case')).to_have_value('room')
        expect(page.locator('#measure-metric')).to_have_value('14')
        expect(page.locator('#measure-note')).to_contain_text('одного запроса с проверкой')
        page.select_option('#measure-suite', 'roundtrip')
        expect(page.locator('#measure-metric')).to_have_value('1')
        page.select_option('#measure-case', 'backpressure')
        page.select_option('#measure-metric', '12')
        expect(page.locator('#measure-info')).to_contain_text('75 мс')
        expect(page.locator('#measure-note')).to_contain_text('до проверки ответа')
        page.select_option('#measure-metric', '9')
        expect(page.locator('#measure-note')).to_contain_text('Клиент с паузой исключён')
        page.select_option('#measure-suite', 'presence')
        expect(page.locator('#measure-info')).to_contain_text('Активных сессий')
        expect(page.locator('#measure-metric')).to_have_value('1')
        expect(page.locator('#measure-metric option[hidden]')).to_have_count(12)
        for family in ('filter', 'query'):
            page.select_option('#measure-suite', family)
            expect(page.locator('#measure-info')).to_contain_text('Байт')
            expect(page.locator('#measure-note')).to_contain_text('64 КиБ')
    if 'telegram-windows.json' in embedded:
        page.goto(url + 'comparison.html?suite=telegram&input=long-replay&os=windows&metric=3&a=Sakust&b=Rust+slice#measure')
        expect(page.locator('#measure-suite')).to_have_value('telegram')
        expect(page.locator('#measure-case')).to_have_value('long-replay')
        expect(page.locator('#measure-info')).to_contain_text('Сообщений')
        expect(page.locator('#measure-info')).to_contain_text('Размер JSON')
        expect(page.locator('#measure-info')).to_contain_text('SQLite')
        expect(page.locator('#measure-note')).to_contain_text('Синтетический экспорт')
        expect(page.locator('#measure-second')).to_have_value('Rust slice')
        expect(chart.locator('li')).to_have_count(3)
        page.select_option('#measure-metric', '4')
        expect(chart.locator('li')).to_have_count(1)
        expect(page.locator('#measure-note')).to_contain_text('Внутренние выделения SQLite')
        page.select_option('#measure-suite', 'views')
        page.select_option('#measure-case', 'dense')
        expect(page.locator('#measure-info')).to_contain_text('Сохранено')
        expect(page.locator('#measure-note')).to_contain_text('Sakust keep')
        page.select_option('#measure-suite', 'compose')
        page.select_option('#measure-case', 'frames')
        page.select_option('#measure-os', 'linux')
        page.select_option('#measure-metric', '1')
        expect(page.locator('#measure-note')).to_contain_text('Sakust incremental')
        expect(page.locator('#measure-info')).to_contain_text('Записей')
        expect(chart.locator('li[data-program="Rattle"]')).to_have_count(1)
        expect(page.locator('#measure-file')).to_have_attribute('href', 'reports/compose-linux.json')
        for width in (320, 768):
            fit(page, width)
            assert chart.evaluate('el => el.scrollWidth <= el.clientWidth + 1')
    page.goto(url + 'comparison.html?suite=inbox&input=replay&os=windows&metric=7#measure')
    expect(page.locator('#measure-suite')).to_have_value('inbox')
    expect(page.locator('#measure-case')).to_have_value('replay')
    expect(page.locator('#measure-info')).to_contain_text('Сообщений')
    expect(page.locator('#measure-info')).to_contain_text('SQLite')
    expect(page.locator('#measure-metric')).to_have_value('7')
    expect(page.locator('#measure-note')).to_contain_text('процессоре')
    expect(chart.locator('li')).to_have_count(4)
    rust = chart.locator('li[data-program="Rust release"]')
    expect(rust).to_have_count(1)
    page.select_option('#measure-metric', '6')
    expect(rust).to_have_count(0)
    expect(chart.locator('li')).to_have_count(3)
    expect(page.locator('#measure-note')).to_contain_text('Внутренние выделения SQLite')
    page.select_option('#measure-metric', '8')
    expect(rust).to_have_count(1)
    expect(page.locator('#measure-note')).to_contain_text('commit')
    page.select_option('#measure-os', 'linux')
    expect(page.locator('#measure-metric')).to_have_value('1')
    expect(page.locator('#measure-file')).to_have_attribute('href', 'reports/inbox-linux.json')
    for width in (320, 768):
        fit(page, width)
        assert chart.evaluate('el => el.scrollWidth <= el.clientWidth + 1')
    page.goto(url + 'comparison.html?suite=transform&input=negative&os=linux&metric=1#measure')
    expect(page.locator('#measure-suite')).to_have_value('transform')
    expect(page.locator('#measure-case')).to_have_value('negative')
    expect(page.locator('#measure-info')).to_contain_text('Байт')
    rattle = chart.locator('li[data-program="Rattle"]')
    expect(rattle).to_have_count(1)
    page.select_option('#measure-metric', '4')
    expect(rattle).to_have_count(0)
    expect(page.locator('#measure-note')).to_contain_text('только у Sakust')
    page.select_option('#measure-os', 'windows')
    peak = dict(expected['transform/negative/windows/4'])['Sakust']
    expect(chart.locator('li[data-program="Sakust"]')).to_have_attribute('data-value', str(peak))
    page.select_option('#measure-metric', '2')
    expect(rattle).to_have_count(0)
    expect(page.locator('#measure-file')).to_have_attribute('href', 'reports/transform-windows.json')
    page.select_option('#measure-os', 'linux')
    expect(rattle).to_have_count(1)
    expect(page.locator('#measure-metric')).to_have_value('2')
    page.goto(url + 'comparison.html?suite=telemetry&input=high&os=linux&metric=6#measure')
    expect(page.locator('#measure-suite')).to_have_value('telemetry')
    expect(page.locator('#measure-case')).to_have_value('high')
    expect(page.locator('#measure-metric')).to_have_value('6')
    expect(page.locator('#measure-info')).to_contain_text('Байт')
    expect(page.locator('#measure-note')).to_contain_text('только у Sakust')
    expect(chart.locator('li[data-program="Rattle"]')).to_have_count(0)
    expect(chart.locator('li[data-program="Sakust"]')).to_have_count(1)
    page.select_option('#measure-metric', '1')
    expect(chart.locator('li[data-program="Rattle"]')).to_have_count(1)
    for path in sorted(folder.glob('*.json')):
        family, host = path.stem.split('-')
        page.select_option('#measure-suite', family)
        page.select_option('#measure-os', host)
        # Chromium can drop the eleventh download in one second. Pace this
        # batch of separate user gestures, including when the page is local.
        page.wait_for_timeout(125)
        with page.expect_download(timeout=20000) as download:
            page.locator('#measure-file').click()
        assert download.value.suggested_filename == path.name
        assert download.value.path().read_bytes() == path.read_bytes(), path.name
        download.value.delete()
    page.select_option('#measure-suite', 'host')
    page.select_option('#measure-case', 'large')
    page.select_option('#measure-os', 'windows')
    page.select_option('#measure-metric', '5')
    assert page.locator('#measure-json').get_attribute('href').endswith('/' + revision + '/host-windows.json')
    handle = chart.locator('li[data-program="handle"]')
    expect(handle).to_contain_text('Дескриптор')
    value = dict(expected['host/large/windows/5'])['handle']
    assert ''.join(handle.locator('span').last.inner_text().split()) == f'{value}Б'
    page.locator('#measure-link').click()
    expect(page.locator('#measure-suite')).to_have_value('host')
    expect(page.locator('#measure-case')).to_have_value('large')
    expect(page.locator('#measure-os')).to_have_value('windows')
    expect(page.locator('#measure-metric')).to_have_value('5')
    assert handle.get_attribute('data-value') == str(value)
    page.goto(url + 'comparison.html?suite=unknown&os=unsupported&metric=5&input=bulk#measure')
    expect(page.locator('#measure-suite')).to_have_value('events')
    expect(page.locator('#measure-os')).to_have_value('linux')
    expect(page.locator('#measure-case')).to_have_value('notifications')
    expect(page.locator('#measure-metric')).to_have_value('1')
    page.goto(url + 'comparison.html?suite=events&input=many+chats&os=windows&metric=2#measure')
    expect(page.locator('#measure-case')).to_have_value('many chats')
    expect(page.locator('#measure-metric')).to_have_value('2')
    page.select_option('#measure-suite', 'host')
    page.select_option('#measure-metric', '5')
    page.select_option('#measure-suite', 'events')
    page.select_option('#measure-case', 'reconnect')
    expect(page.locator('#measure-metric')).to_have_value('1')
    expect(chart.locator('li[data-program="Rattle"]')).to_have_count(0)
    page.select_option('#measure-os', 'linux')
    expect(chart.locator('li[data-program="Rattle"]')).to_have_count(1)
    for width in (320, 768, 1366):
        fit(page, width)
        assert chart.evaluate('el => el.scrollWidth <= el.clientWidth + 1')
    print(f'PASS {len(actual)} chart views, metric changes, offline reports and responsive layout')


def reader(page, root, url, chapters):
    page.goto(url + 'index.html')
    assert page.evaluate('typeof window.sakustSearch') == 'undefined'
    for width in [320, 360, 390, 414, 720, 721, 768, 864, 865, 912, 1024, 1041, 1184, 1366, 1920]:
        fit(page, width)
        assert page.locator('#find').evaluate('el => el.scrollHeight <= el.clientHeight'), width
        for target in ['.hero h1', '.actions .button', '.counts']:
            assert page.locator(target).evaluate('el => el.scrollWidth <= el.clientWidth + 1'), (width, target)
    page.keyboard.press('Tab')
    expect(page.locator('.skip')).to_be_focused()
    assert page.locator('.skip').evaluate("el => getComputedStyle(el).outlineStyle !== 'none'")
    page.keyboard.press('Enter')
    expect(page.locator('main')).to_be_focused()
    page.locator('#theme').click()
    fit(page, 320)
    page.reload()
    expect(page.locator('html')).to_have_attribute('data-theme', 'light')
    fit(page, 1366)
    page.locator('#theme').click()
    page.locator('#resume').click()
    expect(page).to_have_url(url + '01-start.html')
    expect(page.locator('#complete')).to_have_attribute('aria-pressed', 'false')
    page.locator('#complete').click()
    page.reload()
    expect(page.locator('#complete')).to_have_attribute('aria-pressed', 'true')
    page.locator('#complete').click()
    expect(page.locator('[data-progress]')).to_have_text(f'0 из {len(chapters)}')
    page.locator('#complete').click()
    page.locator('.header .brand').click()
    expect(page.locator('#resume')).to_have_text('Продолжить · 02')
    expect(page.locator('[data-progress]')).to_have_text(f'1 из {len(chapters)}')
    page.locator('#resume').click()
    expect(page).to_have_url(url + '02-values.html')
    page.locator('a[rel=prev]').click()
    first = page.locator('#example-1')
    with page.expect_download() as downloaded:
        first.locator('a[download]').click()
    download = downloaded.value
    assert download.suggested_filename == '01-start-1.sak'
    assert download.path().read_bytes() == (root / 'solutions' / download.suggested_filename).read_bytes()
    first.locator('[data-copy]').click()
    expect(page.locator('#notice')).to_have_text(re.compile('Скопировано|Текст выделен'))
    first_title = page.locator('.toc nav a').first
    first_title.click()
    expect(page.locator('article h2').first).to_be_focused()
    assert page.locator('article h2').first.bounding_box()['y'] >= page.locator('.header').bounding_box()['height']
    page.go_back()
    page.goto(url + '45-arrays.html')
    for chapter in chapters[45:]:
        page.locator('a[rel=next]').click()
        expect(page).to_have_url(url + chapter.with_suffix('.html').name)
        expect(page.locator('#complete')).to_have_attribute('data-number', chapter.name[:2])
    page.locator('a[rel=next]').click()
    expect(page).to_have_url(url + 'practice.html#release')
    page.locator('#release summary').click()
    expect(page.locator('#release .review')).to_contain_text('побайтно')
    page.locator('#release a[href="48-release.html"]').click()
    expect(page.locator('article')).to_contain_text('order_release')
    page.goto(url + 'index.html')
    page.locator('.counts a[href="#projects"]').click()
    page.locator('#projects a[href="practice.html#project"]').click()
    page.locator('#project .review summary').click()
    expect(page.locator('#project .review')).to_have_attribute('open', '')
    print('PASS theme, chapter progress, continue, copy, download, chapter navigation and capstone')


def search(page, url):
    page.goto(url + 'index.html')
    page.keyboard.press('Control+k')
    query, results = page.locator('#query'), page.locator('#results a')
    expect(query).to_be_focused()
    expect(results.first).to_be_visible()
    page.keyboard.press('Escape')
    expect(page.locator('#find')).to_be_focused()
    page.keyboard.press('Control+k')
    expect(query).to_be_focused()
    query.fill('__no_result_ЗЯ_28736__')
    expect(results).to_have_count(0)
    expect(page.locator('#result-status')).to_contain_text('Совпадений нет')
    query.fill('зАдЕрЖки http')
    expect(results.first).to_have_attribute('href', '45-arrays.html')
    page.keyboard.press('ArrowDown')
    expect(results.first).to_be_focused()
    page.keyboard.press('ArrowUp')
    expect(query).to_be_focused()
    page.keyboard.press('Enter')
    expect(page).to_have_url(url + '45-arrays.html')
    page.locator('#find').click()
    query.fill('array_fold')
    expect(results.first.locator('mark').first).to_be_visible()
    page.keyboard.press('Escape')
    expect(page.locator('#search')).not_to_be_visible()
    fit(page, 320)
    page.locator('#menu').click()
    page.locator('#navigation a[href="practice.html"]').click()
    expect(page).to_have_url(url + 'practice.html')
    page.locator('#find').click()
    query.fill('std.csv')
    expect(results.first).to_be_visible()
    fit(page, 320)
    page.locator('#search [data-close]').click()
    page.goto(url + '01-start.html')
    page.locator('.mini-toc summary').click()
    page.locator('.mini-toc a').first.click()
    expect(page.locator('article h2').first).to_be_focused()
    print('PASS search, keyboard, mobile navigation and section anchors')


def repairs(page, url, chapters):
    tasks = build_exercises()
    assert {task['id'] for task in tasks} >= {'fix-29', 'fix-32', 'fix-39', 'fix-46', 'fix-47', 'fix-49', 'fix-50', 'fix-51', 'fix-52'}
    total = len(tasks)
    fit(page, 320)
    page.locator('.jump a[href="#diagnostics"]').press('Enter')
    expect(page).to_have_url(url + 'practice.html#diagnostics')
    expect(page.locator('#diagnostics .exercise')).to_have_count(len(tasks))
    counter = page.locator('#diagnostic-progress')
    expect(counter).to_have_text(f'Решено 0 из {total}')
    for i, item in enumerate(tasks):
        card = page.locator('#' + item['id'])
        if i:
            card.locator('summary').press('Enter')
        expect(card.locator('.reason')).to_be_hidden()
        assert card.locator('mark').text_content() == item['broken']
        assert card.locator('pre code').text_content() == item['left'] + item['broken'] + item['right']
        assert card.locator('.diagnosis code').text_content() == item['message']
        buttons = card.locator('fieldset button')
        assert buttons.all_text_contents() == [code for code, _ in item['choices']]
        card.locator('summary').focus()
        page.keyboard.press('Tab')
        expect(buttons.first).to_be_focused()
        for j, (_, hint) in enumerate(item['choices']):
            if j == item['answer']:
                continue
            button = buttons.nth(j)
            button.press('Enter')
            expect(button).to_be_focused()
            assert button.evaluate("el => getComputedStyle(el).outlineStyle !== 'none'")
            expect(card.locator('.feedback')).to_contain_text(hint)
            expect(card.locator('.reason')).to_be_hidden()
            expect(counter).to_have_text(f'Решено {i} из {total}')
            fit(page, 320)
        button = buttons.nth(item['answer'])
        button.press('Space')
        expect(button).to_be_focused()
        expect(card.locator('.feedback')).to_contain_text('Верно')
        expect(card.locator('.reason')).to_be_visible()
        expect(card.locator('.reason')).to_have_text(item['reason'])
        expect(counter).to_have_text(f'Решено {i+1} из {total}')
        assert card.evaluate('''el => [...el.querySelectorAll('pre, .diagnosis, fieldset, button')]
            .every(node => node.scrollWidth <= node.clientWidth + 1)'''), item['id']
        assert card.locator('summary .num').evaluate(
            'el => el.clientHeight <= parseFloat(getComputedStyle(el).lineHeight) + 1'), item['id']
        fit(page, 320)
        example = f"#example-{item['example']}"
        card.locator('a').press('Enter')
        expect(page).to_have_url(url + chapters[item['chapter'] - 1].stem + '.html' + example)
        expect(page.locator(example)).to_be_focused()
        expect(page.locator(example)).to_be_in_viewport()
        assert item['choices'][item['answer']][0] in page.locator(example + ' code').text_content()
        page.goto(url + 'practice.html#diagnostics')
    page.reload()
    expect(page.locator('.diagnostic.done')).to_have_count(total)
    expect(counter).to_have_text(f'Решено {total} из {total}')
    page.keyboard.press('Control+k')
    page.locator('#query').fill(tasks[-1]['title'])
    target = 'practice.html#' + tasks[-1]['id']
    expect(page.locator('#results a').first).to_have_attribute('href', target)
    page.keyboard.press('Enter')
    expect(page).to_have_url(url + target)
    expect(card.locator('.reason')).to_be_visible()
    expect(card.locator('button.correct')).to_have_count(1)
    print(f'PASS {total} compiler diagnostics, {3*total} choices, keyboard, 320px, saved explanations and example anchors')


def practice(page, url, chapters):
    page.goto(url + 'practice.html')
    fit(page, 390)
    exercises = page.locator('#exercises .exercise')
    count = exercises.count()
    assert count >= 19
    page.locator('#answer-01').fill('7 + 5')
    page.locator('#answer-01').press('Enter')
    expect(page.locator('#answer-01')).to_have_attribute('aria-invalid', 'true')
    expect(page.locator('#exercise-progress')).to_have_text(f'Решено 0 из {count}')
    for i in range(count):
        task = exercises.nth(i)
        if i:
            task.locator(':scope > summary').click()
        answer = task.locator('.explain code').text_content()
        if i == 0:
            assert answer == '12'
        field = task.locator('input')
        field.fill(answer)
        field.press('Enter')
        expect(field).to_have_attribute('aria-invalid', 'false')
        expect(task.locator('.feedback')).to_contain_text('Верно')
        fit(page, 320)
    page.reload()
    expect(page.locator('#exercise-progress')).to_have_text(f'Решено {count} из {count}')
    repairs(page, url, chapters)
    expect(page.locator('#exercise-progress')).to_have_text(f'Решено {count} из {count}')
    page.locator('#filter').fill('__none_47123__')
    expect(page.locator('#filter-status')).to_contain_text('Ничего не найдено')
    name = chapters[-1].stem + '-1.sak'
    page.locator('#filter').fill(name)
    expect(page.locator('.files:visible li:visible')).to_have_count(1)
    expect(page.locator('.files:visible [download]:visible')).to_have_text(name)
    page.locator('.files:visible a:visible').first.click()
    expect(page).to_have_url(url + chapters[-1].stem + '.html#example-1')
    fit(page, 1440)
    page.locator('.toc .to-library').click()
    expect(page.locator('#library-' + chapters[-1].stem[:2])).to_have_attribute('open', '')
    print(f'PASS {count} practice questions, saved answers and source library')


def editions(page, url, chapters):
    # A v0.2 tab can still write the old key after chapter 51 was added.
    # Use one origin and replay that write without depending on a historical checkout.
    page.goto(url + 'index.html')
    legacy = dict(format='sakust-progress', version=1, chapters=['01'], exercises=['task-01'], last='02')
    page.evaluate("old => localStorage.setItem('sakust:progress', JSON.stringify(old))", legacy)
    page.reload()
    expect(page.locator('[data-progress]')).to_have_text(f'1 из {len(chapters)}')
    expect(page.locator('#resume')).to_have_text('Продолжить · 02')
    page.goto(url + chapters[-1].stem + '.html')
    page.locator('#complete').click()
    assert page.evaluate("JSON.parse(localStorage.getItem('sakust:progress'))") == legacy
    stale = {**legacy, 'chapters': [], 'exercises': [], 'last': '03'}
    page.evaluate("old => localStorage.setItem('sakust:progress', JSON.stringify(old))", stale)
    page.goto(url + 'index.html#transfer')
    expect(page.locator('[data-progress]')).to_have_text(f'2 из {len(chapters)}')
    with page.expect_download() as event:
        page.locator('#export').click()
    latest = chapters[-1].name[:2]
    assert json.loads(event.value.path().read_bytes()) == {**legacy, 'chapters': ['01', latest], 'last': latest}
    event.value.delete()
    # The last 51-chapter edition used the first numbered progress key.
    # Resume an unfinished visit, skip a completed visit, or start the new material.
    for done, resume in ((['01'], '51'), (['01', '51'], '02'),
                         ([f'{n:02}' for n in range(1, 52)], '52')):
        previous = {**legacy, 'chapters': done, 'exercises': ['fix-51', 'task-51'], 'last': '51'}
        page.evaluate("""([count, previous]) => {
            localStorage.removeItem('sakust:progress:' + count);
            localStorage.setItem('sakust:progress:51', JSON.stringify(previous));
        }""", [len(chapters), previous])
        page.reload()
        expect(page.locator('#resume')).to_have_text('Продолжить · ' + resume)
        expect(page.locator('[data-progress]')).to_have_text(f'{len(done)} из {len(chapters)}')
        with page.expect_download() as event:
            page.locator('#export').click()
        assert json.loads(event.value.path().read_bytes()) == previous
        event.value.delete()
        assert page.evaluate("JSON.parse(localStorage.getItem('sakust:progress:51'))") == previous
        assert page.evaluate("n => JSON.parse(localStorage.getItem('sakust:progress:' + n))", len(chapters)) == previous
    print('PASS progress upgrade from both unnumbered and 51-chapter editions, older copy and re-export')


def transfer(page, url, chapters):
    page.goto(url + 'index.html#transfer')
    fit(page, 320)
    page.locator('#export').focus()
    with page.expect_download() as event:
        page.keyboard.press('Enter')
    download = event.value
    assert download.suggested_filename == 'sakust-progress.json'
    exported = json.loads(download.path().read_bytes())
    assert exported['chapters'] == ['01'] and {'task-48', 'task-49', 'task-50', 'task-51', 'task-52'} <= set(exported['exercises'])
    total = len(EXERCISES)
    assert {key for key in exported['exercises'] if key.startswith('fix-')} == {f'fix-{e.chapter:02}' for e in EXERCISES}
    assert exported['last'] == chapters[-1].name[:2]
    device = page.context.browser.new_context(viewport={'width': 320, 'height': 744})
    try:
        other = device.new_page()
        other.goto(url + '02-values.html')
        other.locator('#complete').click()
        other.goto(url + 'index.html#transfer')
        expect(other.locator('[data-progress]')).to_have_text(f'1 из {len(chapters)}')
        key = f'sakust:progress:{len(chapters)}'
        original = other.evaluate('key => localStorage.getItem(key)', key)
        assert json.loads(original)['chapters'] == ['02']
        bad = [b'broken', b'\xff', b'null', b'{"version":1}', b' ' * 17000,
               json.dumps(exported).replace('{', '{"version":1,', 1).encode()]
        for change in [{'format': 'other'}, {'version': 2}, {'chapters': ['01', '01']},
                       {'chapters': [1]}, {'exercises': ['task-99']}, {'last': '00'}, {'extra': True}]:
            bad.append(json.dumps({**exported, **change}).encode())
        status = other.locator('#transfer-status')
        for payload in bad:
            other.evaluate("document.querySelector('#transfer-status').textContent = ''")
            other.locator('#progress-file').set_input_files({
                'name': 'invalid.json', 'mimeType': 'application/json', 'buffer': payload})
            expect(status).to_have_text(re.compile('не изменились|без изменений'))
            assert other.evaluate('key => localStorage.getItem(key)', key) == original
        previous = {**exported, 'exercises': ['task-01'], 'last': '03'}
        other.locator('#progress-file').set_input_files({
            'name': 'previous.json', 'mimeType': 'application/json', 'buffer': json.dumps(previous).encode()})
        expect(status).to_contain_text('решено задач — 1.')
        expect(other.locator('#resume')).to_have_text('Продолжить · 03')
        for _ in range(2):
            other.evaluate("document.querySelector('#transfer-status').textContent = ''")
            with other.expect_file_chooser() as chooser:
                other.locator('#import').click()
            chooser.value.set_files({'name': download.suggested_filename, 'mimeType': 'application/json',
                                     'buffer': download.path().read_bytes()})
            expect(status).to_contain_text('Прогресс объединён')
            expect(other.locator('[data-progress]')).to_have_text(f'2 из {len(chapters)}')
        other.reload()
        fit(other, 320)
        expect(other.locator('#resume')).to_have_text('Продолжить · ' + exported['last'])
        other.goto(url + 'practice.html')
        expect(other.locator('.exercise.done')).to_have_count(len(exported['exercises']))
        expect(other.locator('#diagnostic-progress')).to_have_text(f'Решено {total} из {total}')
        expect(other.locator('.diagnostic').first.locator('.reason')).to_be_visible()
    finally:
        device.close()
    print(f'PASS progress transfer to a separate browser context, merge, repeated import and {len(bad)} invalid files')


def download_source(page, root, link, filename):
    original = page.url
    path = root / link.get_attribute('href')
    with page.expect_download() as event:
        link.click()
    file = event.value
    assert file.suggested_filename == filename, (file.suggested_filename, filename)
    assert file.path().read_bytes() == path.read_bytes(), filename
    assert page.url == original, (original, page.url)


def projects(page, root, url):
    events = (ROOT / 'examples/ledger/events.jsonl').read_text('utf-8').splitlines()
    for section, name in [('project', 'checkout'), ('release', 'release')]:
        page.goto(url + 'practice.html#' + section)
        task = page.locator('#' + section)
        if section == 'project':
            assert task.locator('pre code').text_content().splitlines() == [events[0], events[2]]
        source = 'projects/' + name + '.md'
        assert (root / source).read_bytes() == (ROOT / 'site' / source).read_bytes()
        download_source(page, root, task.locator('a[download]'), name + '.md')
        task.locator(f'a[href="{name}.html"]').click()
        expect(page.locator('article h1')).to_contain_text('протокол сдачи')
        expect(page.locator('article table')).to_have_count(4)
        fit(page, 320)
        download_source(page, root, page.locator('.worksheet a[download]'), name + '.md')
        page.locator('.worksheet a').first.click()
        expect(page).to_have_url(url + 'practice.html#' + section)
    print('PASS both project worksheets, downloads, local instructions and checkout data')


def coding(page, root, url):
    page.goto(url + '01-start.html')
    download_source(page, root, page.locator('#example-1 a[download]'), '01-start-1.sak')
    page.goto(url + 'practice.html#library-48')
    library = page.locator('.files a[download]')
    copies = library.evaluate_all("links => links.map(a => [a.getAttribute('href'), a.dataset.source])")
    assert {path for path, _ in copies} == {'solutions/' + p.name for p in (root / 'solutions').glob('*.sak')}
    for path, source in copies:
        assert source.encode() == (root / path).read_bytes(), path
    download_source(page, root, page.locator('#library-48 a[download]').last, '48-release-2.sak')
    for filename in ['49-interpolation-3.sak', '50-json-fields-5.sak', '51-json-patch-3.sak',
                     '52-storage-3.sak', '52-storage-4.sak']:
        page.goto(url + 'practice.html#library-' + filename[:2])
        download_source(page, root, page.locator(f'#library-{filename[:2]} a[href="solutions/{filename}"][download]'), filename)
    page.locator('.jump a[href^="coding.html"]').click()
    expect(page.locator('article h1')).to_contain_text('Тренажёр Sakust')
    expect(page.locator('article')).to_contain_text('python tools/check_practice.py --show cart')
    files = page.locator('article a[download]')
    assert files.count() == 10
    for link in files.all():
        relative = link.get_attribute('href')
        assert (root / relative).read_bytes() == (ROOT / 'site' / relative).read_bytes()
        prefix = 'answer_' if '/answers/' in relative else 'my_'
        assert link.get_attribute('download') == prefix + Path(relative).name
        download_source(page, root, link, prefix + Path(relative).name)
    fit(page, 320)
    print('PASS local coding instructions, five starter files and five reference solutions')


def delay_next_guest(page):
    """Delay a real WASI job past its runtime budget, before the guest starts."""
    page.evaluate("""() => {
        const send = Worker.prototype.postMessage;
        Worker.prototype.postMessage = function (data, ...args) {
            if (!data?.binary) return send.call(this, data, ...args);
            Worker.prototype.postMessage = send;
            setTimeout(() => send.call(this, data, ...args), 3300);
        };
    }""")


def trainer(page, root, url):
    page.goto(url + 'index.html')
    fit(page, 320)
    page.keyboard.press('Control+k')
    page.locator('#query').fill('Можно ли отгружать заказы?')
    expect(page.locator('#results a').first).to_have_attribute('href', 'lab.html#release')
    page.keyboard.press('Escape')
    page.locator('.actions a[href="lab.html"]').click()
    expect(page.locator('#cart')).to_be_visible()
    for name in ['cart', 'words', 'records', 'threshold', 'release']:
        page.goto(url + 'practice.html')
        page.locator(f'main a[href="lab.html#{name}"]').click()
        active = page.locator('#' + name)
        expect(active).to_be_visible()
        expect(page.locator('#lab-filename')).to_have_text(f'my_{name}.sak')
        expect(page.locator('#lab-command')).to_have_text(f'python -m sakust run my_{name}.sak')
        assert page.locator('#lab-practice').text_content().splitlines() == [
            f'python tools/check_practice.py --show {name}', f'python tools/check_practice.py {name} my_{name}.sak']
        assert active.locator('pre code').text_content() == (root / 'lab' / f'{name}.sak').read_text('utf-8')
        download_source(page, root, active.locator('a[download]'), f'my_{name}.sak')
        fit(page, 320)
        fit(page, 1440)
    submit = page.locator('.lab-console [type=submit]')
    submit.focus()
    page.keyboard.press('Enter')
    expect(page.locator('#lab-output')).to_have_text('{"rows":3,"units":6}')
    expect(submit).to_be_focused()
    # The shared console moves in the DOM at the mobile breakpoint. Wait for
    # each move so the assertion cannot pass before the media query fires.
    stdin, answer = page.locator('#lab-input'), page.locator('#lab-answer')
    for control in (submit, stdin, answer):
        if control is stdin:
            stdin.fill('SKU-1,2,SKU-1,2\nSKU-2,3,SKU-2,3')
            answer.fill('{"rows":2,"units":5}')
        control.focus()
        if control is not submit:
            control.evaluate('el => el.setSelectionRange(1, 4)')
        for width, parent in [(320, '#release'), (1440, '.lab-grid')]:
            fit(page, width)
            expect(page.locator(parent + ' > .lab-console')).to_be_visible()
            expect(control).to_be_focused()
            if control is not submit:
                expect(stdin).to_have_value('SKU-1,2,SKU-1,2\nSKU-2,3,SKU-2,3')
                expect(answer).to_have_value('{"rows":2,"units":5}')
                assert control.evaluate('el => [el.selectionStart, el.selectionEnd]') == [1, 4]
    page.locator('.lab-nav a[href="#cart"]').click()
    # A fragment navigation schedules hashchange after the click. Only type once
    # the cart has replaced the previous exercise in the shared console.
    expect(page.locator('#cart')).to_be_visible()
    expect(page.locator('#lab-input')).to_have_value('7 120')
    page.locator('#lab-input').fill('8 12')
    page.locator('#lab-answer').fill('72')
    delay_next_guest(page)
    submit.focus()
    page.keyboard.press('Enter')
    expect(page.locator('#lab-output')).to_have_text('72', timeout=25000)
    expect(submit).to_be_focused()
    expect(page.locator('#lab-status')).to_have_attribute('data-kind', 'ok')
    print('PASS trainer links, matching highlighted programs and WASI execution with keyboard focus')


def run(browser, root, url, lab, *, offline=False):
    context = browser.new_context(viewport={'width': 1366, 'height': 900})
    errors = []
    page = context.new_page()
    page.set_default_timeout(7000)
    page.on('pageerror', lambda exc: errors.append(str(exc)))
    page.on('request', lambda req: errors.append(req.url) if not req.url.startswith((url, 'blob:')) else None)
    page.on('response', lambda res: errors.append(f'{res.status} {res.url}') if res.status >= 400 else None)
    page.on('console', lambda msg: errors.append((msg.location, msg.text)) if msg.type == 'error' else None)
    chapters = sorted((ROOT / 'course').glob('[0-9][0-9]-*.md'))
    if not offline:
        content(page, root, url, chapters, lab)
        page.evaluate('localStorage.clear()')
        editions(page, url, chapters)
        page.evaluate('localStorage.clear()')
        reader(page, root, url, chapters)
        practice(page, url, chapters)
        transfer(page, url, chapters)
    else:
        page.goto(url + 'practice.html')
        repairs(page, url, chapters)
    if (root / 'play.html').is_file():
        page.goto(url + 'index.html')
        if not offline:
            for name in ('search', 'sync'):
                with page.expect_download() as saved:
                    page.locator(f'.demo a[download="Sakust-{name}.html"]').click()
                assert saved.value.suggested_filename == f'Sakust-{name}.html'
                assert saved.value.path().read_bytes() == (root / f'demos/{name}.html').read_bytes()
        page.locator('#sync-title a').click()
        expect(page).to_have_url(url + 'demos/sync.html')
        expect(page.locator('#total')).to_have_text('3')
        page.locator('#repeat').click()
        expect(page.locator('#status')).to_contain_text('Повтор')
        expect(page.locator('#total')).to_have_text('3')
        page.locator('#gap').click()
        expect(page.locator('#total')).to_have_text('3')
        page.locator('#repair').click()
        expect(page.locator('#total')).to_have_text('6')
        fit(page, 320)
        fit(page, 1366)
        print('PASS chat delivery, retry and recovery in the packaged course')
        page.goto(url + 'index.html')
        page.locator('#demo-title a').click()
        expect(page).to_have_url(url + 'demos/search.html')
        expect(page.locator('#summary')).to_have_text('Найдено 3 из 7')
        expect(page.locator('#hits li span')).to_have_text(['07', '04', '01'])
        fit(page, 320)
        fit(page, 1366)
        print('PASS local message search in the packaged course')
    comparison(page, url)
    projects(page, root, url)
    coding(page, root, url)
    search(page, url)
    if lab:
        trainer(page, root, url)
    context.close()
    assert not errors, errors
    print('PASS', 'file://' if offline else PREFIX, 'without external requests or browser errors')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    parser.add_argument('--skip-lab', action='store_true', help='Test a build made with --skip-lab')
    opts = parser.parse_args()
    dest = opts.output.resolve()
    with sync_playwright() as playwright, serve(dest) as base:
        chrome = playwright.chromium.launch(channel='chrome', headless=True)
        try:
            run(chrome, dest, base, not opts.skip_lab)
            run(chrome, dest, dest.as_uri() + '/', not opts.skip_lab, offline=True)
        finally:
            chrome.close()
