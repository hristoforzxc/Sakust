"""Exercise the native Inbox example in a real browser, with isolated local databases."""

import argparse
from contextlib import contextmanager
import json
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from sakust.compiler import build_executable, compile_source_file


@contextmanager
def serve(exe, path):
    with subprocess.Popen([exe, path, '0'], cwd=path.parent, stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
        ready = []
        reader = Thread(target=lambda: ready.append(proc.stdout.readline(128)), daemon=True)
        reader.start()
        try:
            reader.join(10)
            if not ready or not re.fullmatch(rb'http://127\.0\.0\.1:[1-9][0-9]{0,4}\n', ready[0]):
                raise RuntimeError(('missing server URL', ready))
            yield ready[0].decode().strip()
            assert proc.poll() is None, 'Inbox stopped before browser finished'
        finally:
            if proc.poll() is None:
                proc.terminate()
            reader.join(3)
            out, err = proc.communicate(timeout=5)
            if err or out:
                raise RuntimeError((out[:512], err[:512]))


def download(page):
    with page.expect_download() as event:
        page.locator('#download').click()
    data = event.value.path().read_bytes()
    event.value.delete()
    return data


def load(page, data):
    page.locator('#file').set_input_files({'name': 'Архив.jsonl', 'mimeType': 'application/x-ndjson', 'buffer': data})


def fit(page):
    assert page.evaluate('''() => document.documentElement.scrollWidth <= innerWidth &&
        document.documentElement.scrollHeight <= innerHeight &&
        document.querySelector('#content').scrollWidth <= document.querySelector('#content').clientWidth''')


def exercise(browser, exe, root, shots):
    issues = []
    page = browser.new_page(viewport={'width': 1340, 'height': 904}, locale='ru-RU', timezone_id='Europe/Moscow')
    page.on('pageerror', lambda exc: issues.append(str(exc)))
    page.on('console', lambda msg: issues.append(msg.text) if msg.type == 'error' else None)
    get = page.locator
    page.set_default_timeout(10000)
    with serve(exe, root / 'messages.db') as url:
        page.goto(url, wait_until='networkidle')
        expect(get('#welcome')).to_be_visible()
        expect(get('#chats .blank')).to_be_visible()
        get('#example').click()
        expect(get('.room')).to_have_count(6)
        expect(get('#title')).to_have_text('Студия Север')
        expect(get('#count')).to_have_text('5')
        expect(get('article')).to_have_count(7)
        expect(get('#read')).to_be_visible()
        fit(page)
        if shots:
            expect(get('#notice')).to_be_hidden(timeout=9000)
            page.mouse.move(0, 0)
            page.screenshot(path=shots / 'inbox.png')
        get('#unread').click()
        expect(get('.room')).to_have_count(4)
        get('#filter').fill('сЕвЕР')
        expect(get('.room')).to_have_count(1)
        get('#filter').fill('')
        get('#all').click()
        get('#search').click()
        get('#query').fill('Маша')
        expect(get('article')).to_have_count(3)
        expect(get('article mark')).to_have_count(3)
        get('#only').click()
        expect(get('article')).to_have_count(1)
        get('#cancel').click()
        expect(get('article')).to_have_count(7)
        get('#read').click()
        expect(get('#read')).to_be_hidden()
        expect(get('#count')).to_have_text('3')
        expect(get('.separator')).to_have_count(0)
        get('#draft').fill('Строка 1\nСтрока 2')
        get('.room').filter(has_text='Даша Орлова').click()
        expect(get('#draft')).to_have_value('')
        get('.room').filter(has_text='Студия Север').click()
        expect(get('#draft')).to_have_value('Строка 1\nСтрока 2')
        get('#draft').press('Enter')
        expect(get('article')).to_have_count(8)
        expect(get('article .body').last).to_have_text('Строка 1\nСтрока 2')
        expect(get('#draft')).to_have_value('')
        get('#new').click()
        get('#name').fill('Личные заметки')
        get('#confirm').click()
        expect(get('#title')).to_have_text('Личные заметки')
        expect(get('#messages .blank')).to_be_visible()
        get('#incoming').click()
        get('#name').fill('Аня')
        literal = '<b>Пишу</b> — 🫖 & "кавычки"\nВторая строка'
        get('#body').fill(literal)
        get('#confirm').click()
        expect(get('article .body')).to_have_text(literal)
        expect(get('article b')).to_have_count(0)
        expect(get('#read')).to_be_visible()
        backup = download(page)
        chat, entry = map(json.loads, backup.splitlines())
        assert chat['title'] == 'Личные заметки' and entry['text'] == literal and entry['unread']
        page.reload(wait_until='networkidle')
        expect(get('article .body')).to_have_text(literal)
        assert download(page) == backup
        # Let a request finish only after the user has selected another chat.
        held = []
        page.route('**/api/records', lambda route: held.append(route), times=1)
        get('#draft').fill('Сохранить в исходном чате')
        with page.expect_request('**/api/records'):
            get('#send').click()
        get('.room').filter(has_text='Даша Орлова').click()
        get('#draft').fill('Другой черновик')
        with page.expect_response('**/api/chats?*'):
            held.pop().continue_()
        expect(get('#title')).to_have_text('Даша Орлова')
        expect(get('#draft')).to_have_value('Другой черновик')
        get('.room').filter(has_text='Личные заметки').click()
        expect(get('article .body').last).to_have_text('Сохранить в исходном чате')
        expect(get('#draft')).to_have_value('')
        # A stale search must not repopulate the newly opened conversation.
        page.route('**/api/messages?*', lambda route: held.append(route), times=1)
        get('#search').click()
        with page.expect_request('**/api/messages?*'):
            get('#query').fill('исходном')
        get('.room').filter(has_text='Даша Орлова').click()
        expect(get('article')).to_have_count(2)
        with page.expect_response('**/api/messages?*'):
            held.pop().continue_()
        page.wait_for_load_state('networkidle')
        expect(get('#title')).to_have_text('Даша Орлова')
        expect(get('.author').first).to_have_text('Даша Орлова')
        expect(get('article')).to_have_count(2)
        page.goto('about:blank')
    with serve(exe, root / 'copy.db') as url:
        page.goto(url, wait_until='networkidle')
        load(page, backup)
        expect(get('article .body')).to_have_text(literal)
        assert download(page) == backup
        get('#read').click()
        expect(get('#summary')).to_have_text('Все сообщения прочитаны')
        with page.expect_response('**/api/records'):
            load(page, backup)
        page.wait_for_load_state('networkidle')
        expect(get('article')).to_have_count(1)
        assert json.loads(download(page).splitlines()[-1])['unread'] is False
        # Full pages of 40, then the single oldest message.
        data = b''.join((json.dumps(dict(entry, key=f'bulk{i}', text=f'Строка {i}')) + '\n').encode()
                        for i in range(80))
        load(page, data)
        expect(get('article')).to_have_count(40)
        get('#older').click()
        expect(get('article')).to_have_count(80)
        get('#older').click()
        expect(get('article')).to_have_count(81)
        expect(get('article .body').first).to_have_text(literal)
        expect(get('#older')).to_be_hidden()
        page.goto('about:blank')
    with serve(exe, root / 'telegram.db') as url:
        page.goto(url, wait_until='networkidle')
        sample = ROOT / 'examples/inbox/telegram-example.json'
        get('#file').set_input_files(sample)
        expect(get('#tg-file')).to_have_text(sample.name)
        # close() queues an event. Reopen in the same turn, then wait for the
        # old event to run. It must not reset the new file or the edited ID.
        page.evaluate('''() => new Promise(resolve => {
            const dialog = document.querySelector('#telegram');
            const input = document.querySelector('#file');
            const replacement = new DataTransfer();
            replacement.items.add(new File(['{}'], 'next.json', {type: 'application/json'}));
            dialog.addEventListener('close', () => resolve(true), {once:true});
            document.querySelector('#tg-close').click();
            input.files = replacement.files;
            input.dispatchEvent(new Event('change'));
            document.querySelector('#tg-id').value = '0042';
        })''')
        expect(get('#telegram')).to_be_visible()
        expect(get('#tg-file')).to_have_text('next.json')
        expect(get('#tg-id')).to_have_value('0042')
        get('#tg-confirm').click()
        expect(get('#tg-issue')).to_contain_text('ведущих нулей')
        get('#tg-close').click()
        expect(get('#telegram')).to_be_hidden()
        expect(get('#welcome')).to_be_visible()
        for attempt in range(2):
            get('#file').set_input_files(sample)
            expect(get('#telegram')).to_be_visible()
            expect(get('#tg-id')).to_have_value('')
            if not attempt:
                get('#tg-id').fill('0042')
                get('#tg-confirm').click()
                expect(get('#tg-issue')).to_be_visible()
                expect(get('.room')).to_have_count(0)
            get('#tg-id').fill('42')
            with page.expect_response('**/api/telegram') as event:
                get('#tg-confirm').click()
            assert event.value.status == 200
            expect(get('#telegram')).to_be_hidden()
            expect(get('#title')).to_have_text('Поездка в Выборг')
            expect(get('article')).to_have_count(3)
            expect(get('.mine .body')).to_have_text('Да, билеты у меня. 🚆')
            expect(get('#summary')).to_have_text('Все сообщения прочитаны')
            expect(get('#notice')).to_have_text('Чатов — 1. Сообщений — 3. Пропущено — 1.')
            fit(page)
        get('#search').click()
        get('#query').fill('у касс')
        expect(get('article mark')).to_have_text('у касс')
        expect(get('.body')).to_have_text('Встречаемся у касс в 8:30?')
        get('#cancel').click()
        result = download(page)
        assert [json.loads(v)['mine'] for v in result.splitlines()[1:]] == [False, True, False]
        page.goto('about:blank')
        archive = root / 'telegram.jsonl'
        subprocess.run([exe, root / 'telegram.db', 'export', archive], check=True, timeout=15)
        assert archive.read_bytes() == result
    with serve(exe, root / 'phone.db') as url:
        page.set_viewport_size({'width': 390, 'height': 832})
        page.goto(url, wait_until='networkidle')
        get('#chats .empty').click()
        expect(get('article')).to_have_count(7)
        expect(get('#read')).to_be_visible()
        expect(get('#rail')).to_be_hidden()
        expect(get('article').last).to_be_in_viewport(ratio=0.99)
        assert get('#notice').bounding_box()['y'] < get('#draft').bounding_box()['y']
        fit(page)
        if shots:
            expect(get('#notice')).to_be_hidden(timeout=9000)
            page.mouse.move(0, 0)
            page.screenshot(path=shots / 'inbox-mobile.png')
        get('#back').click()
        expect(get('#rail')).to_be_visible()
        get('.room').filter(has_text='Павел Ким').click()
        expect(get('article')).to_have_count(1)
        page.set_viewport_size({'width': 320, 'height': 568})
        get('#search').click()
        fit(page)
        get('#cancel').click()
        get('#draft').fill('Первая строка')
        get('#draft').press('Enter')
        expect(get('#draft')).to_have_value('Первая строка\n')
        get('#send').click()
        expect(get('article')).to_have_count(2)
        fit(page)
        get('#back').click()
        get('#file').set_input_files(sample)
        expect(get('#telegram')).to_be_visible()
        assert get('#telegram').evaluate('(el) => el.clientWidth >= el.scrollWidth')
        get('#tg-confirm').click()
        expect(get('#title')).to_have_text('Поездка в Выборг')
        expect(get('article')).to_have_count(3)
        expect(get('article.mine')).to_have_count(0)
        fit(page)
        page.close()
    assert not issues, issues


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--exe', type=Path)
    p.add_argument('--browser', choices=['chrome', 'chromium', 'firefox', 'webkit'], default='chrome')
    p.add_argument('--screenshots', type=Path)
    args = p.parse_args()
    if args.screenshots:
        args.screenshots.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix='inbox-browser-') as folder, sync_playwright() as api:
        root = Path(folder)
        exe = args.exe.resolve() if args.exe else build_executable(compile_source_file(ROOT / 'examples/inbox'),
                                                                  root / 'inbox.exe')
        browser = (api.chromium.launch(channel='chrome') if args.browser == 'chrome'
                   else getattr(api, args.browser).launch())
        try:
            exercise(browser, exe, root, args.screenshots)
            print(f'Inbox OK in {args.browser} {browser.version}: desktop, mobile, downloads, imports and delayed replies')
        finally:
            browser.close()


if __name__ == '__main__':
    main()
