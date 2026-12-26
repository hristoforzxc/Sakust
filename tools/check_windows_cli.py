"""Exercise a trusted unpacked Sakust CLI from outside its installation directory."""

import argparse
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

if __package__:
    from .check_sync_install import check_sync
else:
    from check_sync_install import check_sync


def require(ok, message):
    if not ok:
        raise ValueError(message)


def manifest(files):
    return ''.join(f'{sha256(data).hexdigest()}  {name}\n' for name, data in sorted(files.items())
                   if name != 'SHA256SUMS').encode()


def check_manifest(root):
    files = {path.relative_to(root).as_posix(): path.read_bytes() for path in root.rglob('*') if path.is_file()}
    require(files.get('SHA256SUMS') == manifest(files), 'missing, changed or extra files in CLI directory')


def frame(method, ident=None, **params):
    packet = {'jsonrpc': '2.0', 'method': method, 'params': params}
    if ident is not None:
        packet['id'] = ident
    data = json.dumps(packet, ensure_ascii=False).encode()
    return f'Content-Length: {len(data)}\r\n\r\n'.encode() + data


def check_lsp(run, path, version):
    uri = path.as_uri()
    broken = 'func main() { let amount = 1; print(amoutn); }'
    # UTF-16 offsets count the teacup as two code units. The caret sits directly
    # after the comma, so a code-point offset would select the other parameter.
    prefix = 'func main() { print("чай 🍵"); print(max(3,'
    fixed = prefix + ' 4)); }'
    position = dict(line=0, character=len(prefix.encode('utf-16-le')) // 2)
    request = (frame('initialize', 1, capabilities={}) + frame('initialized') +
               frame('textDocument/didOpen', textDocument=dict(uri=uri, languageId='sakust', version=1, text=broken)) +
               frame('textDocument/didChange', textDocument=dict(uri=uri, version=2), contentChanges=[{'text': fixed}]) +
               frame('textDocument/signatureHelp', 2, textDocument=dict(uri=uri), position=position) +
               frame('shutdown', 3) + frame('exit'))
    stream = BytesIO(run('lsp', data=request))
    packets = []
    while header := stream.readline():
        require(re.fullmatch(rb'Content-Length: [0-9]+\r\n', header) and stream.readline() == b'\r\n', header)
        packets.append(json.loads(stream.read(int(header.split(b':')[1]))))
    start, first, second, signature, stop = packets
    require(start['id'] == 1 and start['result']['serverInfo'] == {'name': 'sakust', 'version': version}, start)
    capabilities = start['result']['capabilities']
    require(capabilities['positionEncoding'] == 'utf-16' and
            ',' in capabilities['signatureHelpProvider']['triggerCharacters'], capabilities)
    for v, report in enumerate((first, second), 1):
        params = report['params']
        require(report['method'] == 'textDocument/publishDiagnostics' and params['uri'] == uri and
                params['version'] == v, report)
    require("did you mean 'amount'?" in first['params']['diagnostics'][0]['message'] and not second['params']['diagnostics'],
            (first, second))
    result = signature.get('result')
    require(signature['id'] == 2 and result and result['activeParameter'] == 1, signature)
    active = result['signatures'][result['activeSignature']]
    require(active['label'] == 'max(a: Int, b: Int) -> Int' and active['parameters'][1]['label'] == 'b: Int', active)
    require(stop['id'] == 3 and stop['result'] is None, stop)


def smoke(root, version, native):
    root = root.resolve()
    exe = root / 'sakust.exe'
    check_manifest(root)
    with tempfile.TemporaryDirectory(prefix='Sakust CLI #ёж ') as tmp:
        cwd = Path(tmp).resolve()
        # No external Python or user site should supply the compiler or Python libraries.
        system = Path(os.environ['SystemRoot'])
        env = dict(os.environ, PATH=str(system / 'System32') + os.pathsep + str(system),
                   PYTHONHOME=str(cwd / 'absent'), PYTHONPATH=str(cwd), PYTHONIOENCODING='ascii')
        for name in ['sakust.py', 'sitecustomize.py']:
            (cwd / name).write_text('raise RuntimeError("wrong import path")\n', encoding='ascii')
        require(not shutil.which('python.exe', path=env['PATH']), 'unexpected Python on the restricted PATH')

        def run(*args, data=b'', code=0):
            r = subprocess.run([exe, *args], cwd=cwd, input=data, env=env, capture_output=True, timeout=90)
            require(r.returncode == code and not r.stderr, (args, r.returncode, r.stdout[:400], r.stderr[:400]))
            return r.stdout

        require(run('--version').splitlines() == [f'sakust {version}'.encode()], 'wrong CLI version')
        shutil.copyfile(exe, cwd / 'alone.exe')
        alone = subprocess.run([cwd / 'alone.exe', '--version'], cwd=cwd, env=env, input=b'', capture_output=True,
                               timeout=15)
        require(alone.returncode == 1 and not alone.stdout and b'Extract the entire archive' in alone.stderr,
                'launcher accepted missing runtime')
        name = 'вход с пробелами.sak'
        src = cwd / name
        src.write_text('func main() { prnit("чай"); }', encoding='utf-8')
        bad = json.loads(run('check', name, '--json', code=1))
        require(not bad['ok'] and "did you mean 'print'?" in bad['diagnostics'][0]['message'], bad)
        require(run('fmt', '-', data='func main(){print("чай 🍵");}'.encode()) ==
                'func main() {\n    print("чай 🍵");\n}\n'.encode(), 'wrong Unicode stdin formatting')
        raw = 'import std.json;func main(){print(std.json.quote(arg_at(0)));}'.encode()
        src.write_bytes(raw)
        expected = b'import std.json;\n\nfunc main() {\n    print(std.json.quote(arg_at(0)));\n}\n'
        require(run('fmt', '-', data=raw) == expected, 'wrong stdin formatting')
        run('fmt', '--check', name, code=1)
        require(src.read_bytes() == raw, 'fmt --check edited its input')
        run('fmt', name)
        require(src.read_bytes() == expected, 'wrong file formatting')
        run('fmt', '--check', name)
        require(json.loads(run('check', name, '--json')) == {'ok': True, 'diagnostics': []}, 'type check failed')
        require(b'int main(' in run('emit-c', name), 'C runtime missing')
        check_lsp(run, src, version)
        require(src.read_bytes() == expected, 'unsaved editor changes reached disk')
        for folder, options in [('example', ()), ('helpers', ('--lib',))]:
            run('init', folder, *options)
            run('check', folder)
            require(not run('fmt', '--check', folder), f'unformatted project: {folder}')
        (cwd / 'paths.sak').write_text('import std.path; func main() { print(std.path.stem(::Windows, "a.csv")); }',
                                       encoding='utf-8')
        run('check', 'paths.sak')
        shutil.copyfile(Path(__file__).resolve().parents[1] / 'tests/storage.sak', cwd / 'storage.sak')
        run('check', 'storage.sak')
        run('pack', 'example', '-o', 'sample.sakpkg')
        digest = sha256((cwd / 'sample.sakpkg').read_bytes()).hexdigest()
        info = json.loads(run('inspect', 'sample.sakpkg', '--json'))
        require(info['root'] == 'example' and info['sha256'] == digest, info)
        run('unpack', 'sample.sakpkg', '--sha256', digest, '-o', 'копия')
        run('check', 'копия')
        print('PASS portable version, spelling, fmt, emit-c, LSP signatureHelp and packages without Python on PATH')
        if native:
            require(run('run', 'storage.sak').splitlines() == [b'-2147516544', b'65534', b'255/0/255', b'false'],
                    'portable compiler changed fixed-width integers or byte snapshots')
            print('PASS fixed-width arithmetic, map keys and byte snapshots from the portable CLI')
            # The portable compiler runs with no Python on PATH. The verifier
            # supplies the interpreter only for the separate host application.
            check_sync(run, cwd, sys.executable, env)
            argument = 'чай "лето" 🍵\\'
            output = (json.dumps(argument, ensure_ascii=False) + '\n').encode()
            require(run('run', name, '--', argument) == output, 'run changed the program output')
            app = cwd / 'готовый файл.exe'
            run('build', name, '-o', app.name)
            r = subprocess.run([app, argument], cwd=cwd, env=env, input=b'', capture_output=True, timeout=15)
            require((r.returncode, r.stdout, r.stderr) == (0, output, b''), r)
            tests = cwd / 'тесты.sak'
            tests.write_text('func test_math() { assert(max(3, 4) == 4, "неверный результат"); }', encoding='utf-8')
            require(run('test', tests.name).splitlines() == [b'PASS test_math', b'1 passed, 0 failed'],
                    'Sakust native test failed')
            print('PASS MSVC run, build and test, Unicode arguments, spaces, quotes and trailing backslash')
    check_manifest(root)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    parser.add_argument('--version', required=True, help='expected Sakust version')
    parser.add_argument('--native', action='store_true', help='also check run/build with MSVC')
    args = parser.parse_args()
    smoke(args.directory, args.version, args.native)
