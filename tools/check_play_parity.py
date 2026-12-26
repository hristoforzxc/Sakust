"""Compare a built offline frontend.js with the repository CLI in Chrome.

Run python tools/check_play_parity.py BUILD/play with Python Playwright and
Chrome already installed. Only the temporary fixture is served on loopback.
"""

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.parse import urljoin

from playwright.sync_api import sync_playwright


ROOT = Path(__file__).resolve().parents[1]
LIMIT = 64 * 1024
MODES = ('check', 'compile', 'format')
PREFIX = 'func main() {}\n// 🧪'
BOUNDARY = PREFIX + 'a' * (LIMIT - len(PREFIX.encode()))


def cases():
    # Explicit expectations keep a broken CLI from silently shrinking the test set.
    groups = {
        'c': 'hello fibonacci control_flow collections structs word_count generics unit_and_strings '
             'tail_lines json_get audit_summary report_path wav_info profile_patch',
        'std.csv_stream': 'csv_to_jsonl csv_totals csv_totals_db latency_report reconcile_csv '
                          'select_csv settle_csv sort_csv',
        'std.fs': 'jsonl_file replace_file stock_diff',
        'std.http': 'fetch_json', 'std.server': 'json_api serve_file', 'parallel': 'jsonl_get',
        'source': 'jsonl_dir',  # its sibling jsonl_file.sak is absent in a one-file editor
    }
    paths = {f'examples/{name}.sak': kind for kind, names in groups.items() for name in names.split()}
    paths.update({f'site/lab/{name}.sak': 'c' for name in ('cart', 'threshold', 'words', 'records', 'release')})
    paths.update({'tests/clock.sak': 'std.time', 'tests/env_probe.sak': 'std.env',
                  'tests/propagation.sak': 'parallel', 'tests/tasks.sak': 'std.task'})
    for path, kind in paths.items():
        yield path, (ROOT / path).read_text(encoding='utf-8'), kind
    yield 'extern', 'extern func value() -> Int; func main() { print(value()); }', 'extern'
    yield 'type', 'func main() {\n\tprint("чай🧪中e\u0301"); let n: Int = false;\n}', 'source'
    yield 'BOM CRLF', '\ufefffunc main(){\r\n    print("🙂");\r\n}\r\n', 'c'
    yield 'correction', 'func main() {\r\n    print("📚"); prnit(1);\r\n}', 'source'
    yield 'ambiguous', 'func main() { let count = 0; let bound = 1; print(cound); }', 'source'
    yield 'import', 'import std.unknown; func main() {}', 'source'
    yield 'syntax', 'func main() {\n\tprint("茶🧪"); let n = ;\n}', 'syntax'
    yield 'interpolation', 'func main() { print(f"чай {1 + ', 'syntax'
    yield 'empty', '', 'source'
    yield 'assert', ('import std.utf8; func main(){let s="Я🧪";'
                     'assert(std.utf8.count(s)==2,"длина");print(f"{s}");}'), 'c'
    yield 'bits', ('import std.bits; func main() { let x = std.bits.pack32(4294967295, 5); '
                   'print(std.bits.shr(x, 32)); print(std.bits.popcount(x)); }'), 'c'
    yield 'binary', ('import std.binary; func main() { let x = std.binary.pack_i64be(-17); '
                     'print(std.binary.i64be(std.binary.try_unhex(std.binary.hex(x)).value, 0)); }'), 'c'
    yield 'mutable fields', ('import std.binary; func main() { var a: Array<U8> = array_filled(7, 0); '
                             'std.binary.put_i16be(a, 1, -2); std.binary.put_u32le(a, 3, 4294967295); '
                             'print(std.binary.get_i16be(a, 1)); print(std.binary.get_u32le(a, 3)); }'), 'c'
    yield 'transfer', ('func main() { var a: Array<U8> = [0, 255]; let alias = a; '
                       'let b = take_bytes(a); print(len(alias)); print(byte_at(b, 1)); }'), 'c'
    yield 'copy', ('func main() { var a: Array<U8> = array_filled(4, 0); '
                   'copy_into(a, 0, encode_utf8("abc"), 0, 3); copy_into(a, 1, a, 0, 3); '
                   'write_stdout_bytes(take_bytes(a)); }'), 'c'
    yield 'wrong copy type', 'func main() { var a = [1]; copy_into(a, 0, encode_utf8("x"), 0, 1); }', 'source'
    yield 'chunk', 'func main() { let r = try_read_chunk(16); if r.ok { write_stdout_bytes(r.value); } }', 'c'
    yield 'wrong length', 'func main() { try_read_chunk(false); }', 'source'
    yield 'immutable transfer', 'func main() { let a: Array<U8> = [11]; take_bytes(a); }', 'source'
    yield 'wrong buffer type', ('import std.binary; func main() { let a: Array<Int> = [1, 2]; '
                                'std.binary.put_u16be(a, 0, 3); }'), 'source'
    yield 'fixed widths', ('func main() { var a: Array<U8> = array_filled(17, 255); '
                           'a[0] = try_to_u8(0).value; print(byte_array(bytes_from(a))[1]); '
                           'let m: Map<I16, U32> = {-32768: 4294967295}; print(m[-32768]); }'), 'c'
    yield 'byte range', 'func main() { let a: Array<U8> = array_filled(3, 256); }', 'source'
    yield 'conversion required', 'func main() { let x = 13; let v: I8 = x; }', 'source'
    yield '64 KiB', BOUNDARY, 'c'


def cli(directory, args, fails):
    env = {**os.environ, 'PYTHONPATH': str(ROOT), 'PYTHONUTF8': '1', 'PYTHONIOENCODING': 'utf-8'}
    proc = subprocess.run([sys.executable, '-B', '-m', 'sakust', *args, 'main.sak'],
                          cwd=directory, env=env, capture_output=True, timeout=60)
    diagnostic = fails and args[0] != 'check'
    if proc.returncode != int(fails) or (proc.stdout if diagnostic else proc.stderr):
        raise AssertionError(f'CLI {args} returned {proc.returncode}: {proc.stderr[:500]!r} {proc.stdout[:200]!r}')
    if diagnostic:
        # print(..., file=sys.stderr) adds exactly one platform newline.
        message = proc.stderr.decode().replace(os.linesep, '\n')
        if not message.endswith('\n'):
            raise AssertionError(f'missing diagnostic newline: {message!r}')
        return message[:-1]
    return proc.stdout.decode()


def browser_c(code):
    # The last sk_assert argument embeds a source location as octal UTF-8.
    # Map the known stdlib directory only. Keep main.sak, filenames, line and column exact.
    def octal(path):
        return ''.join(rf'\{b:03o}' for b in path.encode())

    local = octal(str(ROOT / 'sakust' / 'std') + os.sep)
    remote = octal('/compiler/sakust/std/')
    pattern = r'(?m)^( *sk_assert\([^,"\n]+, [^,"\n]+, ")' + re.escape(local)
    return re.sub(pattern, lambda match: match[1] + remote, code)


def reference(case):
    name, text, kind = case
    valid = kind not in ('syntax', 'source')
    try:
        with TemporaryDirectory(prefix='sakust-cli-') as directory:
            (Path(directory) / 'main.sak').write_bytes(text.encode())
            check = json.loads(cli(directory, ['check', '--json'], not valid))
            emitted = cli(directory, ['emit-c'], not valid)
            formatted = cli(directory, ['fmt', '--stdout'], kind == 'syntax')
        if check['ok'] is not valid or len(check['diagnostics']) != int(not valid):
            raise AssertionError(check)
        if not valid:
            info, = check['diagnostics']
            if info['path'] != 'main.sak' or not info['start'] or not info['end']:
                raise AssertionError(info)
            if name == 'correction' and info.get('replacement') != 'print':
                raise AssertionError(info)
            if name == 'ambiguous' and 'replacement' in info:
                raise AssertionError(info)
            checked = compiled = {'error': 'source', 'diagnostics': emitted, **info}
        else:
            if not emitted:
                raise AssertionError('empty C output')
            checked = {'checked': True}
            if kind == 'c':
                compiled = {'c': browser_c(emitted)}
            elif kind.startswith('std.'):
                compiled = {'error': 'module', 'name': kind}
            else:
                compiled = {'error': kind}
        preview = {**checked, 'diagnostics': formatted} if kind == 'syntax' else {'formatted': formatted}
        return name, text, {'check': checked, 'compile': compiled, 'format': preview}
    except Exception as exc:
        raise AssertionError(f'{name}: {exc}') from exc


SEND = """(worker, request) => new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(Error('worker timeout: ' + request.id)), 60000);
    worker.onmessage = event => { clearTimeout(timer); resolve(event.data); };
    worker.onerror = event => { clearTimeout(timer); reject(Error(event.message)); };
    worker.onmessageerror = () => { clearTimeout(timer); reject(Error('invalid worker reply')); };
    worker.postMessage(request);
})"""


def compare(label, actual, expected):
    if not isinstance(actual, dict) or actual.get('id') != label:
        raise AssertionError(f'{label}: unexpected reply {str(actual)[:300]}')
    del actual['id']
    if expected.get('error') != 'length':
        elapsed = actual.pop('translateMs', None)
        if type(elapsed) is not int or elapsed < 0:
            raise AssertionError(f'{label}: invalid translateMs {elapsed!r}, reply {str(actual)[:300]}')
    if actual.keys() != expected.keys():
        raise AssertionError(f'{label}: expected {list(expected)}, received {str(actual)[:300]}')
    for field, want in expected.items():
        got = actual[field]
        if isinstance(want, str) and isinstance(got, str) and want != got:
            pos = next((i for i, (x, y) in enumerate(zip(want, got)) if x != y), min(len(want), len(got)))
            line = want.count('\n', 0, pos) + 1
            col = pos - want.rfind('\n', 0, pos)
            raise AssertionError(f'{label} {field} at {line}:{col}: '
                                 f'expected {want[pos:pos+90]!r}, received {got[pos:pos+90]!r}')
        # JSON distinguishes true from 1, including within source ranges.
        if json.dumps(got) != json.dumps(want):
            raise AssertionError(f'{label} {field}: expected {str(want)[:200]}, received {str(got)[:200]}')


def completion_cases():
    # Match the native editor API, including recovery on partially typed input.
    sys.path.insert(0, str(ROOT))
    from sakust.editor import completions
    from sakust.source import SourceFile
    docs = {
        'integer type': ('func main() { let x: U| }', 'U32'),
        'conversion': ('func main() { try_to_| }', 'try_to_i8'),
        'conversion field': ('func main() { let r = try_to_u16(20); r.| }', 'value'),
        'local': ('func main() { let price = 600; print("🧪"); pri| }', 'price'),
        'module': ('import std.json; func main() { std.json.| }', 'quote'),
        'field': ('struct Book { title: String; price: Int; } func main() { '
                  'let book = Book { title: "📗", price: 1 }; book.| }', 'price'),
        'enum': ('enum Way { Left; Right; } func main() { let w: Way = ::| }', 'Left'),
        'string': ('func main() { let note = "pri|"; }', None),
        'comment': ('func main() { // pri|\n }', None),
    }
    with TemporaryDirectory(prefix='sakust-editor-') as tmp:
        path = (Path(tmp) / 'main.sak').resolve()
        for name, (doc, label) in docs.items():
            text = doc.replace('|', '')
            pos = doc.index('|')
            items = completions(path, SourceFile(str(path), text), pos, {path: text.encode()}, None)
            if (not label and items) or (label and not any(i['label'] == label for i in items)):
                raise AssertionError(f'Unexpected native completions for {name}: {items[:3]}')
            yield {'id': 'complete ' + name, 'mode': 'complete', 'text': text, 'offset': pos}, {'items': items}


def signature_cases():
    sys.path.insert(0, str(ROOT))
    from sakust.signature_help import signature_help
    from sakust.source import SourceFile
    docs = {
        'chunk': ('func main() { try_read_chunk(|', 'try_read_chunk', 0),
        'copy': ('func main() { var a: Array<U8> = []; copy_into(a, 0, encode_utf8("x"), 0, |', 'copy_into', 4),
        'transfer': ('func main() { var xs: Array<U8> = []; take_bytes(|', 'take_bytes', 0),
        'filled': ('func main() { let a: Array<U8> = array_filled(3, |', 'array_filled', 1),
        'convert': ('func main() { print(try_to_i32(|', 'try_to_i32', 0),
        'nested': ('func main() { print("🧪"); replace(join(["a,b", "b"], |", "), "a", "b"); }', 'join', 1),
        'outer': ('func main() { replace(join(["a,b"], ","), "a", |', 'replace', 2),
        'lambda': ('func main() { array_fold([1,2], 0, (a, |x) => a+x); }', 'array_fold', 2),
        'local': ('func tax(n: Int, fee: Int) -> Int {return n+fee;}\r\nfunc main(){ tax(1, |', 'tax', 1),
        'string': ('func main() { print("replace(|"); }', None, None),
        'comment': ('func main() { // replace(|\n}', None, None),
        'closed': ('func main() { print(1)|; }', None, None),
        'empty': ('func main() { arg_count(|); }', 'arg_count', None),
        'recovery': ('func main() { print(f"ёж😀 {max(1, |', 'max', 1),
        'bytes': ('func main() { let data = encode_utf8("📚"); slice(data, |', 'slice', 1),
        'shadow': ('func f(b:Bytes) { { let b = "s"; byte_at(b, |', 'byte_at', 1),
        'unresolved': ('func main() { byte_at(|', 'byte_at', 0),
    }
    with TemporaryDirectory(prefix='sakust-signatures-') as tmp:
        path = (Path(tmp) / 'main.sak').resolve()
        for name, (doc, target, active) in docs.items():
            text, pos = doc.replace('|', ''), doc.index('|')
            help_info = signature_help(path, SourceFile(str(path), text), pos, {path: text.encode()}, None)
            label = help_info['signatures'][help_info['activeSignature']]['label'] if help_info else None
            if (label and label.partition('(')[0]) != target or (help_info or {}).get('activeParameter') != active:
                raise AssertionError(f'Unexpected native signature for {name}: {help_info}')
            kind = {'bytes': 'Bytes', 'shadow': 'String', 'unresolved': 'String | Bytes'}.get(name)
            if kind and not label.startswith(f'{target}(value: {kind},'):
                raise AssertionError(f'Unexpected native overload for {name}: {label}')
            yield {'id': 'signature ' + name, 'mode': 'signature', 'text': text, 'offset': pos}, {'help': help_info}


def run(browser, url, references, editor_refs):
    errors = []
    allowed = {url, urljoin(url, 'frontend.js')}

    def route_request(route):
        if route.request.url in allowed:
            route.continue_()
        else:
            errors.append('unexpected request ' + route.request.url[:200])
            route.abort()

    with browser.new_context(service_workers='block', offline=url.startswith('file:')) as context:
        context.route('**/*', route_request)
        page = context.new_page()
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.goto(url)
        context.set_offline(True)
        worker = page.evaluate_handle('makeSakustFrontendWorker()')
        try:
            for name, text, expected in references:
                for mode in MODES:
                    label = f'{name} {mode}'
                    reply = worker.evaluate(SEND, {'id': label, 'text': text, 'mode': mode})
                    compare(label, reply, expected[mode])
            for request, expected in editor_refs:
                compare(request['id'], worker.evaluate(SEND, request), expected)
        finally:
            worker.evaluate('w => w.terminate()')
        if errors:
            raise AssertionError(errors)
    print(f'{url}: {len(references) * len(MODES) + len(editor_refs)} requests passed', flush=True)


@contextmanager
def http_root(directory):
    handler = partial(SimpleHTTPRequestHandler, directory=str(directory))
    with ThreadingHTTPServer(('127.0.0.1', 0), handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f'http://127.0.0.1:{server.server_port}/'
        finally:
            server.shutdown()
            thread.join()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('demo', type=Path, help='built directory containing frontend.js')
    parser.add_argument('--browser', type=Path, help='Chrome or Chromium executable (default: Chrome channel)')
    args = parser.parse_args()
    options = {'executable_path': str(args.browser.resolve())} if args.browser else {'channel': 'chrome'}
    with TemporaryDirectory(prefix='sakust play ') as tmp:
        root = Path(tmp).resolve()
        demo = root / 'project' / 'demo'
        demo.mkdir(parents=True)
        shutil.copyfile(args.demo / 'frontend.js', demo / 'frontend.js')
        html = demo / 'index.html'
        html.write_text('<!doctype html><meta charset="utf-8"><link rel="icon" href="data:,">'
                        '<script src="frontend.js"></script>', encoding='utf-8')
        with ThreadPoolExecutor(max_workers=4) as pool:
            refs = list(pool.map(reference, cases()))
        print(f'Collected CLI responses for {len(refs)} sources', flush=True)
        rejected = {mode: {'error': 'length'} for mode in MODES}
        refs.extend([('64 KiB + 1', BOUNDARY + 'a', rejected), ('non-string', None, rejected),
                     ('recovery', refs[0][1], refs[0][2])])
        editor_refs = [*completion_cases(), *signature_cases()]
        with sync_playwright() as pw:
            with pw.chromium.launch(**options) as browser:
                run(browser, html.as_uri(), refs, editor_refs)
                with http_root(root) as url:
                    run(browser, url + html.relative_to(root).as_posix(), refs, editor_refs)


if __name__ == '__main__':
    main()
