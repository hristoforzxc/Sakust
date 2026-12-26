"""Exercise the exported editor in a real browser, without any remote services."""

import argparse
from pathlib import Path
import re
import sys

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'site'), str(ROOT), str(ROOT / 'tools')]
from check import delay_next_guest, fit, serve
from check_course import chapters, examples
from check_practice import EXERCISES, expectation, quoted
from examples import playable

LAB = {'cart': '720\n', 'words': '2\nлипа 2\nдуб 1\n', 'records': '["Солярис","Дюна"]\n',
       'threshold': '[300,220]\ntrue\nfalse\n', 'release': '{"rows":3,"units":6}\n'}
BOOKS = '1. Солярис\n2. Дюна\n3. Сияние\nК оплате 700 ₽\n'


def source(page, text):
    field = page.locator('.cm-content')
    field.focus()
    page.keyboard.press('Control+a')
    if text:
        page.keyboard.insert_text(text)
    else:
        page.keyboard.press('Backspace')


def download(page, name, control='save'):
    with page.expect_download() as event:
        page.locator('#play-' + control).click()
    file = event.value
    assert file.suggested_filename == name, (name, file.suggested_filename)
    data = file.path().read_bytes()
    file.delete()
    return data


def finish(page):
    page.wait_for_function("document.querySelector('#play-status').dataset.state !== 'busy'", timeout=130000)
    return page.evaluate('''() => {
        const get = id => document.getElementById('play-' + id).textContent;
        return [get('status'), get('stdout'), get('stderr')];
    }''')


def command(page, button='run'):
    page.locator('#play-' + button).click()
    return finish(page)


def expect_run(page, output, code=0, err=''):
    actual = command(page)
    status = f'Код выхода {code}' if output or err else f'Нет вывода · код выхода {code}'
    assert actual == [status, output, err], (page.url, actual)
    expect(page.locator('#play-status')).to_have_attribute('data-state', 'ok' if not code else 'error')


def course(page, root, fixtures):
    """Use the visible selector, source downloads and Run button for each example."""
    select = page.locator('#play-example')
    ids = select.locator('option').evaluate_all('options => options.map(el => el.value)')
    assert len(set(ids)) == len(ids) and set(ids) == {'books', 'main', *LAB, *fixtures}
    for key, expected in LAB.items():
        select.select_option(key)
        assert download(page, key + '.sak') == (root / 'lab' / (key + '.sak')).read_text('utf8').encode()
        expect_run(page, expected)
    print(f'PASS {len(LAB)} editable lab programs', flush=True)
    linked = set()
    for chapter in chapters():
        html = (root / (chapter.stem + '.html')).read_text('utf8')
        for label, program, output, options in examples(chapter):
            name = label + '.sak'
            assert html.count(f'class="open-editor" href="play.html#sample-{name}"') == int(name in fixtures), name
            if name not in fixtures:
                continue
            linked.add(name)
            select.select_option(name)
            assert page.locator('#play-input').input_value() == re.sub(r'\r\n?', '\n', fixtures[name]['input']), name
            assert page.locator('#play-args').input_value() == '\n'.join(fixtures[name]['args']), name
            assert download(page, name) == program.encode(), name
            assert page.locator('#play-origin').get_attribute('href').startswith(chapter.stem + '.html#example-')
            expect_run(page, output.decode(), options.get('code', 0), options.get('error', ''))
    library = (root / 'practice.html').read_text('utf8')
    assert set(re.findall(r'href="play.html#sample-([^"]+)"', library)) == linked == fixtures.keys()
    print(f'PASS {len(linked)} course programs, inputs, downloads, stdout, stderr, exit codes and editor links', flush=True)


def practice(page, root):
    selector = page.locator('#play-example')
    feedback = page.locator('#play-feedback')
    tests = page.locator('#play-tests')
    assert LAB.keys() == EXERCISES.keys()
    total = 0
    for key, exercise in EXERCISES.items():
        selector.select_option(key)
        expect(page.locator('#play-task-title')).to_have_text(exercise.title)
        page.locator('#play-instructions summary').click()
        expect(page.locator('#play-rule')).to_have_text(exercise.rule)
        inputs = page.locator('#play-input')
        original = inputs.input_value()
        count = len(exercise.cases)
        first = exercise.cases[0]
        expect(tests).to_contain_text(str(count))
        assert command(page, 'tests')[0] == f'Тест 1 из {count} · {first.label}'
        expect(page.locator('#play-status')).to_have_attribute('data-state', 'error')
        for part in [quoted(first.data), expectation(first), exercise.hint]:
            assert part in feedback.text_content(), (key, part, feedback.text_content())
        if key == 'cart':
            assert '"360\\n"' in feedback.text_content()
            for width in (320, 390, 640, 833, 1024, 1366):
                fit(page, width)
            # The grading run supplies its own stdin and argv without replacing the draft.
            inputs.fill('14 120')
            page.locator('#play-args-box summary').click()
            page.locator('#play-args').fill('тест')
        source(page, (root / 'lab/answers' / (key + '.sak')).read_text('utf8'))
        expect(feedback).to_be_hidden()
        assert command(page, 'tests') == [f'Пройдено {count} из {count} тестов.', '', '']
        expect(page.locator('#play-status')).to_have_attribute('data-state', 'ok')
        expect(feedback).to_be_hidden()
        if key == 'cart':
            expect(inputs).to_have_value('14 120')
            expect(page.locator('#play-args')).to_have_value('тест')
            expect_run(page, '1440\n')
        else:
            expect(inputs).to_have_value(original)
        page.once('dialog', lambda dialog: dialog.accept())
        page.locator('#play-reset').click()
        expect(inputs).to_have_value(original)
        expect_run(page, LAB[key])
        total += count
    selector.select_option('books')
    expect(page.locator('#play-task')).to_be_hidden()
    print(f'PASS {len(EXERCISES)} starter diagnostics and {total} practice cases, reset and independent inputs', flush=True)


def editing(page):
    select = page.locator('#play-example')
    select.select_option('main')
    raw = '\n<section title="тест">{count} \\n</section>\n// inside the string\n'
    source(page, 'func main(){print("""' + raw + '""");}')
    expect(page.locator('.cm-content .tok-string').filter(has_text='inside the string')).to_have_count(1)
    assert 'отформатирован' in command(page, 'format')[0]
    assert ('"""' + raw + '"""').encode() in download(page, 'main.sak')
    expect_run(page, raw + '\n')
    code = 'func main(){print("🧪");}'
    source(page, code)
    assert 'отформатирован' in command(page, 'format')[0]
    assert download(page, 'main.sak') == 'func main() {\n    print("🧪");\n}\n'.encode()
    page.locator('.cm-content').focus()
    page.keyboard.press('Control+z')
    assert download(page, 'main.sak') == code.encode()
    page.locator('.cm-content').focus()
    page.keyboard.press('Control+y')
    assert b'\n    print(' in download(page, 'main.sak')
    page.locator('.cm-content').focus()
    page.keyboard.press('Control+f')
    find = page.locator('.cm-search input[name="search"]')
    expect(find).to_be_focused()
    find.fill('print')
    find.press('Enter')
    expect(page.locator('.cm-searchMatch')).to_have_count(1)
    find.press('Escape')
    expect(page.locator('.cm-search')).to_have_count(0)
    page.keyboard.press('Control+Enter')
    assert finish(page) == ['Код выхода 0', '🧪\n', '']
    wasm = download(page, 'main.wasm', 'wasm')
    assert wasm.startswith(b'\0asm\1\0\0\0')
    assert page.evaluate('bytes => WebAssembly.validate(new Uint8Array(bytes))', list(wasm))
    # Capture the button's payload without replacing the user's system clipboard.
    page.evaluate("""Object.defineProperty(navigator, 'clipboard', {configurable: true,
        value: {writeText: async text => { window.lastCopy = text; }}})""")
    page.locator('#play-copy').click()
    expect(page.locator('#notice')).to_have_text('Результат скопирован')
    assert page.evaluate('window.lastCopy') == '🧪\n'
    page.evaluate("Object.defineProperty(navigator, 'clipboard', {configurable: true, value: undefined})")
    source(page, 'func main() { print("чай"); eprint("кофе"); }')
    expect_run(page, 'чай\n', err='кофе\n')
    page.locator('#play-copy').click()
    selection = page.locator('#play-selection')
    expect(selection).to_be_focused()
    assert selection.evaluate('el => el.value.slice(el.selectionStart, el.selectionEnd)') == 'чай\nкофе\n'
    page.locator('#play-input').focus()
    expect(selection).to_be_hidden()
    expect(page.locator('#play-stderr')).to_be_visible()
    page.evaluate('delete navigator.clipboard')
    source(page, 'func main() {')
    page.keyboard.press('Enter')
    page.keyboard.insert_text('print("item");')
    assert download(page, 'main.sak').startswith(b'func main() {\n    print')
    source(page, 'func main() { print("🧪"); let n: Int = false; }')
    assert 'main.sak:1:27:' in command(page, 'check')[2]
    expect(page.locator('.cm-sak-error-line')).to_have_count(1)
    expect(page.locator('#play-jump')).to_contain_text('столбец 27')
    page.locator('#play-jump').click()
    assert page.evaluate('getSelection().toString()') == 'let n: Int = false;'
    page.keyboard.insert_text('let n: Int = 12;')
    expect(page.locator('.cm-sak-error-line')).to_have_count(0)
    expect_run(page, '🧪\n')
    source(page, 'func main() { let n = ; }')
    assert 'error:' in command(page, 'format')[2]
    expect(page.locator('#play-wasm')).to_be_hidden()
    source(page, 'import std.json; func main() { print("📙"); std.json.qu')
    page.keyboard.press('Control+Space')
    option = page.locator('.cm-tooltip-autocomplete li').filter(has_text='quote')
    expect(option).to_be_visible(timeout=12000)
    option.click()
    assert download(page, 'main.sak').endswith(b'std.json.quote')
    source(page, 'func main() { let bookCount = 3; print("📚"); bookC')
    page.keyboard.press('Control+Space')
    expect(page.locator('.cm-completionLabel').filter(has_text='bookCount')).to_be_visible()
    page.keyboard.press('Escape')
    print('PASS formatting, undo/redo, search, indentation, diagnostics, completion and valid WASM', flush=True)


def assistance(page):
    """Use only visible user actions, including edits before an asynchronous reply."""
    editor = page.locator('.cm-content')
    tip = page.locator('.cm-sak-signature')
    active = tip.locator('strong')
    fix = page.locator('#play-fix')
    select = page.locator('#play-example')
    select.select_option('main')
    prefix = 'func main() {\n    print("📚"); replace('
    source(page, prefix)
    expect(active).to_have_text('text: String', timeout=30000)
    page.keyboard.insert_text('"чай",')
    expect(active).to_have_text('old: String')
    page.keyboard.insert_text(' join(["a,b", "c"],')
    expect(active).to_have_text('separator: String')
    page.keyboard.insert_text(' ",")')
    expect(active).to_have_text('old: String')
    page.keyboard.insert_text(',')
    expect(active).to_have_text('new: String')
    page.keyboard.press('Escape')
    expect(tip).to_have_count(0)
    page.keyboard.press('Control+Shift+Space')
    expect(active).to_have_text('new: String')
    page.keyboard.press('Control+Home')
    expect(tip).to_have_count(0)
    page.keyboard.press('Control+End')
    page.keyboard.press('Control+Shift+Space')
    expect(active).to_have_text('new: String')
    page.locator('#play-input').focus()
    expect(tip).to_have_count(0)
    source(page, 'func main() { print(')
    page.keyboard.press('Control+Shift+Space')
    select.select_option('books')
    assert 'Ошибок нет' in command(page, 'check')[0]
    expect(tip).to_have_count(0)
    select.select_option('main')
    source(page, 'func main() { print("🧪"); // replace(')
    page.keyboard.press('Control+Shift+Space')
    page.wait_for_timeout(250)
    expect(tip).to_have_count(0)
    source(page, 'func main() { let data = encode_utf8("📚"); slice(data,')
    expect(tip).to_contain_text('value: Bytes')
    expect(active).to_have_text('start: Int')
    source(page, 'func main() { byte_at(')
    expect(active).to_have_text('value: String | Bytes')
    source(page, 'func main() { let count = 1; let bound = 2; print(cound); }')
    assert "unknown variable 'cound'" in command(page, 'check')[2]
    expect(fix).to_be_hidden()
    # The same spelling in a string or comment must be left intact. The
    # preceding emoji occupies two UTF-16 units and one source column.
    broken = 'func main() {\n    print("📚 prnit"); prnit(42); // prnit\n}\n'
    repaired = broken.replace('prnit(42)', 'print(42)')
    # Keyboard input uses logical lines. Exercise physical CRLF via a real file in files().
    source(page, broken)
    assert "did you mean 'print'?" in command(page, 'check')[2]
    expect(fix).to_have_text('Заменить на print')
    page.locator('#play-jump').click()
    assert page.evaluate('getSelection().toString()') == 'prnit'
    fix.click()
    expect(fix).to_be_hidden()
    expect(editor).to_be_focused()
    assert download(page, 'main.sak') == repaired.encode()
    editor.focus()
    page.keyboard.press('Control+z')
    assert download(page, 'main.sak') == broken.encode()
    assert 'unknown function' in command(page, 'check')[2]
    fix.click()
    expect_run(page, '📚 prnit\n42\n')
    source(page, 'func main() { prnit(42); }')
    assert 'unknown function' in command(page, 'check')[2]
    expect(fix).to_be_visible()
    source(page, 'func main() { print(23); }')
    expect(fix).to_be_hidden()
    expect_run(page, '23\n')
    print('PASS nested signatures, keyboard, focus, Unicode typo fixes, ambiguous names, one-step undo and recovery', flush=True)


def limits(page):
    page.locator('#play-example').select_option('08-cli-1.sak')
    args, stdin = page.locator('#play-args'), page.locator('#play-input')
    args.fill('чай с молоком 📘')
    expect_run(page, 'item=чай с молоком 📘\n')
    args.fill('')
    expect_run(page, '', 2, 'usage: label NAME\n')
    args.fill('x\n' * 128 + 'x')
    assert '128 аргументов' in command(page)[0]
    args.fill('я' * 4096 + 'a')
    assert '8192' in command(page)[0]
    args.fill('я' * 4096)
    expect_run(page, 'item=' + 'я' * 4096 + '\n')
    page.locator('#play-example').select_option('main')
    source(page, 'func main() { print(read_stdin()); }')
    stdin.fill('ё' * 4096)
    expect_run(page, 'ё' * 4096 + '\n')
    stdin.fill('ё' * 4096 + '1')
    assert '8192' in command(page)[0]
    expect(stdin).to_have_attribute('aria-invalid', 'true')
    stdin.fill('строка\nя🙂!')
    source(page, '''func main() {
        print(try_read_line().value);
        print(try_read_chunk(4294967297).ok);
        let first = try_read_chunk(3).value;
        let last = try_read_chunk(10).value;
        print(len(first)); print(len(last));
        print(decode_utf8(first + last));
        print(len(try_read_chunk(1).value));
    }''')
    expect_run(page, 'строка\nfalse\n3\n4\nя🙂!\n0\n')
    stdin.fill('')
    program = 'func main() { for i in 0..1024 { print("1234567890123456789012345678901"); } }'
    source(page, program)
    expect_run(page, '1234567890123456789012345678901\n' * 1024)
    source(page, program.replace('1024', '1025'))
    status, out, err = command(page)
    assert '32 КиБ' in status and not (out or err)
    source(page, """import std.binary;
        import std.bits;
        import std.search;
        import std.scan;
        func main() {
            let data = encode_utf8("1234");
            for line in std.binary.records(data, 2) { print(std.binary.u16be(line, 0)); }
            print(std.scan.integer(data, 1).value);
            print(std.search.byte(data, 52, 0));
            let pair = std.bits.pack32(4294967295, 6);
            print(std.bits.high32(pair));
            print(std.bits.popcount(std.bits.low32(pair)));
            let bytes = std.binary.pack_u16be(513) + std.binary.pack_i64le(-2);
            let text = std.binary.hex(bytes);
            print(text);
            print(std.binary.i64le(std.binary.try_unhex(text).value, 2));
        }""")
    expect_run(page, '12594\n13108\n234\n3\n4294967295\n2\n0201feffffffffffffff\n-2\n')
    source(page, """func main() {
        var data: Array<U8> = array_filled(65539, 255);
        let frozen = bytes_from(data);
        data[0] = 1;
        print(byte_array(frozen)[0]); print(data[0]); print(data[65538]);
        let table: Map<I16, U32> = {-32768: 4294967295};
        let r = try_to_i8(128);
        print(f"{table[-32768]} {r.ok}");
    }""")
    expect_run(page, '255\n1\n255\n4294967295 false\n')
    source(page, """import std.binary;
        func main() {
            var a: Array<U8> = array_filled(7, 0);
            std.binary.put_i16be(a, 1, -2);
            let saved = bytes_from(a);
            std.binary.put_u32le(a, 3, 4294967295);
            print(std.binary.get_i16be(a, 1)); print(std.binary.get_u32le(a, 3));
            print(std.binary.hex(saved)); print(std.binary.hex(take_bytes(a)));
            print(len(a));
        }""")
    expect_run(page, '-2\n4294967295\n00fffe00000000\n00fffeffffffff\n0\n')
    source(page, '''func main() {
        var a: Array<U8> = array_filled(7, 0);
        copy_into(a, 0, encode_utf8("abc123"), 0, 6);
        copy_into(a, 1, a, 0, 6);
        print(decode_utf8(take_bytes(a)));
    }''')
    expect_run(page, 'aabc123\n')
    source(page, 'func main() { var a = [1]; copy_into(a, 0, a, 0, 4294967296); }')
    _, out, err = command(page)
    assert not out and 'copy range out of bounds' in err, (out, err)
    source(page, 'import std.binary; func main() { std.binary.put_u32le(byte_array(encode_utf8("x")), 0, 1); }')
    _, out, err = command(page)
    assert not out and 'binary field out of bounds' in err, (out, err)
    source(page, 'func main() { let x: U8 = 255; print(x + 1); }')
    _, out, err = command(page)
    assert not out and 'U8 value outside 0..255' in err, (out, err)
    source(page, 'import std.fs; func main() {}')
    assert 'Ошибок нет' in command(page, 'check')[0]
    assert 'std.fs' in command(page)[0]
    source(page, 'extern func value() -> Int; func main() { print(value()); }')
    assert 'Внешние функции' in command(page)[0]
    source(page, 'func main() { while true {} }')
    page.locator('#play-run').click()
    expect(page.locator('#play-status')).to_contain_text('Выполняю программу', timeout=60000)
    page.locator('#play-run').click()
    expect(page.locator('#play-status')).to_have_attribute('data-state', 'stopped')
    assert 'дольше 3 секунд' in command(page)[0]
    page.locator('#play-run').click()
    expect(page.locator('#play-status')).to_contain_text('Выполняю программу')
    source(page, 'func main() { print("Восстановлено"); }')
    expect_run(page, 'Восстановлено\n')
    prefix = 'func main() {}\n// 📙'
    boundary = prefix + 'a' * (65536 - len(prefix.encode()))
    source(page, boundary)
    assert 'Ошибок нет' in command(page, 'check')[0]
    source(page, boundary + 'b')
    assert '64 КиБ' in command(page, 'check')[0]
    print('PASS UTF-8, argv, native restrictions, boundary sizes, stop, timeout and recovery', flush=True)


def files(page):
    select, stdin = page.locator('#play-example'), page.locator('#play-input')
    select.select_option('books')
    custom = 'func main() { print(read_stdin()); }'
    source(page, custom)
    stdin.fill('Набор 📙')
    page.locator('#play-args-box summary').click()
    page.locator('#play-args').fill('два слова\n🍐')
    select.select_option('cart')
    expect(stdin).to_have_value('7 120')
    select.select_option('books')
    expect(stdin).to_have_value('Набор 📙')
    page.reload()
    expect(select).to_have_value('books')
    expect(page.locator('#play-args')).to_have_value('два слова\n🍐')
    assert download(page, 'books.sak') == custom.encode()
    expect_run(page, 'Набор 📙\n')
    page.once('dialog', lambda dialog: dialog.dismiss())
    page.locator('#play-reset').click()
    expect(stdin).to_have_value('Набор 📙')
    page.once('dialog', lambda dialog: dialog.accept())
    page.locator('#play-reset').click()
    expect_run(page, BOOKS)
    upload = page.locator('#play-upload')
    for name, data, error in [('a.txt', b'text', 'расширением'), ('big.sak', b'x' * 65537, '64 КиБ'),
                              ('a.sak', b'\xff', 'UTF-8')]:
        upload.set_input_files({'name': name, 'mimeType': 'text/plain', 'buffer': data})
        expect(page.locator('#notice')).to_contain_text(error)
        expect(select).to_have_value('books')
    content = 'func main() {\r\n    print("Привет, мир");\r\n}\r\n'
    with page.expect_file_chooser() as chooser:
        page.locator('#play-open').click()
    chooser.value.set_files({'name': 'пример.sak', 'mimeType': 'text/plain', 'buffer': content.encode('utf-8-sig')})
    expect(select).to_have_value('local')
    assert download(page, 'пример.sak') == content.encode('utf-8-sig')
    expect_run(page, 'Привет, мир\n')
    source(page, 'func main(){prnit("📚");}')
    assert "did you mean 'print'?" in command(page, 'check')[2]
    page.locator('#play-fix').click()
    assert 'отформатирован' in command(page, 'format')[0]
    modified = 'func main() {\r\n    print("📚");\r\n}\r\n'.encode('utf-8-sig')
    assert download(page, 'пример.sak') == modified
    page.once('dialog', lambda dialog: dialog.dismiss())
    upload.set_input_files({'name': 'other.sak', 'mimeType': 'text/plain', 'buffer': b'func main() {}'})
    expect(page.locator('#play-name')).to_have_text('пример.sak')
    page.reload()
    expect(select).to_have_value('local')
    expect(page.locator('#play-name')).to_have_text('пример.sak')
    assert download(page, 'пример.sak') == modified
    page.once('dialog', lambda dialog: dialog.accept())
    page.locator('#play-reset').click()
    assert download(page, 'пример.sak') == content.encode('utf-8-sig')
    for name, raw in [('lf.sak', b'func main() {}\n'), ('crlf.sak', b'func main() {}\r\n'),
                      ('mixed.sak', b'func main() {\r\n}\n'), ('empty.sak', b'')]:
        page.once('dialog', lambda dialog: dialog.accept())
        upload.set_input_files({'name': name, 'mimeType': 'text/plain', 'buffer': raw})
        expect(page.locator('#play-name')).to_have_text(name)
        assert download(page, name) == raw
    select.select_option('books')
    expect(page.locator('#play-name')).to_have_text('books.sak')
    print('PASS independent drafts, reload, reset, validation, import, download, cancelled overwrite', flush=True)


def layout(page):
    page.locator('#play-example').select_option('50-json-fields-5.sak')
    for width in (320, 360, 390, 412, 512, 513, 650, 672, 673, 740, 768, 832, 833, 864, 865,
                  960, 992, 993, 1024, 1168, 1169, 1184, 1185, 1280, 1366, 1440, 1920):
        fit(page, width, 740)
        # A page can fit the viewport but still have code bleeding over the footer.
        problems = page.evaluate('''() => {
            const rect = selector => document.querySelector(selector).getBoundingClientRect();
            const bad = ['.play-file', '.play-top', '.play-actions', '.play-side', '.play-result',
                         '.play-data', '.play-grid', '.play-scroll'].filter(selector => {
                const el = document.querySelector(selector);
                return el.scrollWidth > el.clientWidth + 1;
            });
            if (rect('.cm-scroller').bottom > rect('.play-file .play-foot').top + 1) bad.push('editor height');
            if (rect('#play-run').right > innerWidth) bad.push('run button');
            if (rect('#play-example').width < 120) bad.push('program selector');
            return bad;
        }''')
        assert not problems, (width, problems)
    fit(page, 320, 660)
    page.locator('#theme').click()
    expect(page.locator('html')).to_have_attribute('data-theme', 'light')
    page.locator('.cm-content').focus()
    page.keyboard.press('Control+f')
    expect(page.locator('.cm-search')).to_be_visible()
    fit(page, 320, 660)
    assert page.evaluate('''() => document.querySelector('.cm-scroller').getBoundingClientRect().bottom <=
        document.querySelector('.play-file .play-foot').getBoundingClientRect().top + 1''')
    page.keyboard.press('Escape')
    page.locator('#theme').click()
    page.locator('#play-example').select_option('books')
    page.locator('#play-run').focus()
    page.keyboard.press('Enter')
    assert finish(page)[1] == BOOKS
    fit(page, 1366, 840)
    print('PASS 320–1920 px, long programs, search, themes and keyboard controls', flush=True)


def storage(context, page, base):
    def pending(tab):
        return tab.evaluate("!dispatchEvent(new Event('beforeunload', {cancelable: true}))")

    assert not pending(page)
    # Private windows and restrictions on file URLs should never disable editing.
    private = context.new_page()
    private.add_init_script("Object.defineProperty(window, 'localStorage', { get() { throw new Error('disabled'); } })")
    private.goto(base + 'play.html#sample-main')
    expect(private.locator('#play-draft')).to_have_attribute('role', 'status')
    assert not pending(private)
    source(private, 'func main() { print(13); }')
    expect(private.locator('#play-draft')).to_have_text('Не сохранено. Скачай код.')
    private.locator('#play-example').select_option('words')
    assert pending(private)
    private.locator('#play-example').select_option('main')
    assert download(private, 'main.sak') == b'func main() { print(13); }'
    private.once('dialog', lambda dialog: dialog.accept())
    private.locator('#play-reset').click()
    assert not pending(private)
    private.close()
    if base.startswith('http:'):
        page.locator('#play-example').select_option('records')
        other = context.new_page()
        other.goto(base + 'play.html#sample-records')
        page.locator('#play-input').fill('1,first')
        other.locator('#play-input').fill('2,second')
        expect(other.locator('#play-draft')).to_contain_text('Другая вкладка')
        assert pending(other) and not pending(page)
        other.once('dialog', lambda dialog: dialog.accept())
        other.reload()
        expect(other.locator('#play-input')).to_have_value('1,first')
        other.close()
    print('PASS storage unavailable and independent local copies', flush=True)


def cancellation(page):
    # Stop while the first Python worker is initializing, then replace the
    # example during Clang initialization. No old completion may update it.
    status, run = page.locator('#play-status'), page.locator('#play-run')
    with page.expect_event('worker'):
        page.locator('#play-check').click()
    expect(status).to_have_attribute('data-state', 'busy')
    run.click()
    expect(status).to_have_attribute('data-state', 'stopped')
    expect(page.locator('#play-check')).to_be_enabled()
    assert 'Ошибок нет' in command(page, 'check')[0]
    with page.expect_event('worker'):
        run.click()
    expect(status).to_contain_text('Clang')
    page.locator('#play-example').select_option('cart')
    expect(status).to_have_attribute('data-state', 'idle')
    expect(page.locator('#play-wasm')).to_be_hidden()
    expect_run(page, LAB['cart'])
    source(page, 'func main() { while true {} }')
    page.locator('#play-tests').click()
    expect(status).to_contain_text('Тест 1 из', timeout=60000)
    run.click()
    expect(status).to_have_attribute('data-state', 'stopped')
    expect(page.locator('#play-tests')).to_be_enabled()
    page.once('dialog', lambda dialog: dialog.accept())
    page.locator('#play-reset').click()
    page.locator('#play-example').select_option('books')
    expect_run(page, BOOKS)
    print('PASS cancelled frontend, sample change during Clang, stopped test suite and recovery', flush=True)


def slow_start(context, base):
    # A deferred script can arrive after the HTML is already interactive.
    page = context.new_page()
    delayed = []
    page.route('**/play/editor.js', lambda route: delayed.append(route))
    page.goto(base + 'play.html#sample-words', wait_until='commit')
    for name in ('example', 'run', 'check', 'input', 'args', 'open', 'save', 'reset'):
        expect(page.locator('#play-' + name)).to_be_disabled()
    assert len(delayed) == 1
    delayed[0].continue_()
    expect(page.locator('#play-example')).to_be_enabled()
    expect(page.locator('#play-example')).to_have_value('words')
    page.locator('#play-example').select_option('cart')
    expect(page.locator('#play-input')).to_have_value('7 120')
    page.close()
    print('PASS delayed editor script, protected inputs and first selection', flush=True)


def navigation(page, base):
    for path, selector in [('index.html', '.hero-copy'), ('01-start.html', 'article p')]:
        page.goto(base + path)
        link = page.locator(selector + ' a[href="play.html#sample-01-start-1.sak"]')
        expect(link).to_be_in_viewport()
        link.click()
        expect(page.locator('#play-example')).to_have_value('01-start-1.sak')
    page.goto(base + '01-start.html')
    page.locator('#example-1 .open-editor').click()
    expect(page.locator('#play-example')).to_have_value('01-start-1.sak')
    page.locator('#play-origin').click()
    expect(page).to_have_url(base + '01-start.html#example-1')
    page.goto(base + 'lab.html#threshold')
    # The editor must use the trainer's first input for every exercise.
    defaults = {key: page.locator(f'#{key} [data-stdin]').first.get_attribute('data-stdin') for key in LAB}
    page.locator('#threshold .open-editor').click()
    expect(page.locator('#play-example')).to_have_value('threshold')
    page.locator('#play-origin').click()
    expect(page).to_have_url(base + 'lab.html#threshold')
    page.locator('.navigation a[href="play.html"]').click()
    expect(page.locator('#play-example')).to_have_value('books')
    for key, value in defaults.items():
        page.locator('#play-example').select_option(key)
        expect(page.locator('#play-input')).to_have_value(value)
    print('PASS direct links from a lesson and the trainer, return links, menu and default inputs', flush=True)


def session(browser, root, base, fixtures):
    offline = base.startswith('file:')
    chromium = browser.browser_type.name == 'chromium'
    errors, requests = [], []
    with browser.new_context(offline=offline, service_workers='block', viewport={'width': 1366, 'height': 840}) as context:
        def guard(route):
            url = route.request.url
            if url.startswith(base):
                requests.append(url[len(base):])
                route.continue_()
            else:
                errors.append('Unexpected request ' + url[:180])
                route.abort()
        context.route('**/*' if chromium else 'http*://**/*', guard)
        page = context.new_page()
        page.set_default_timeout(12000)
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.on('response', lambda res: errors.append(f'{res.status} {res.url}') if res.status >= 400 else None)
        page.on('console', lambda msg: errors.append(msg.text) if msg.type == 'error' else None)
        page.goto(base + 'play.html')
        expect(page.locator('#play-example')).to_have_value('books')
        expect(page.locator('.cm-line').first).to_contain_text('func main()')
        assert 'play/frontend.js' not in requests and 'play/clang.js' not in requests
        assert page.evaluate('!window.makeSakustFrontendWorker && !window.makeSakustClangWorker')
        if chromium:
            cancellation(page)
        else:
            assert 'Ошибок нет' in command(page, 'check')[0]
            assert page.evaluate('!!window.makeSakustFrontendWorker && !window.makeSakustClangWorker')
            expect_run(page, BOOKS)
        if chromium or not offline:
            assert requests.count('play/frontend.js') == requests.count('play/clang.js') == 1, requests
        delay_next_guest(page)
        expect_run(page, BOOKS)
        expect(page.locator('#play-stats')).to_contain_text('Повторный запуск')
        print('PASS', 'file://' if offline else 'HTTP', 'lazy compilation, repeated execution', flush=True)
        layout(page)
        course(page, root, fixtures)
        practice(page, root)
        editing(page)
        assistance(page)
        limits(page)
        files(page)
        navigation(page, base)
        if not offline:
            slow_start(context, base)
        storage(context, page, base)
        assert not errors, errors
    print('PASS no external requests or browser errors', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path, help='directory built with node site/build.mjs OUTPUT --play')
    parser.add_argument('--browser', choices=('chrome', 'firefox', 'webkit'), default='chrome')
    options = parser.parse_args()
    root = options.output.resolve()
    fixtures = playable()
    with sync_playwright() as pw, serve(root) as base:
        with (pw.chromium.launch(channel='chrome') if options.browser == 'chrome'
              else getattr(pw, options.browser).launch()) as browser:
            print(options.browser, browser.version, flush=True)
            session(browser, root, root.as_uri() + '/', fixtures)
            session(browser, root, base, fixtures)


if __name__ == '__main__':
    main()
