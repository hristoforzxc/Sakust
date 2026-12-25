"""Exercise an installed VSIX and Sakust CLI in a disposable VS Code profile."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile


def check(code: Path, cli: Path, vsix: Path):
    with tempfile.TemporaryDirectory(prefix='sakust vscode ') as temp:
        root = Path(temp).resolve()
        profile = root / 'profile'
        user = profile / 'User'
        user.mkdir(parents=True)
        settings = {'sakust.serverPath': str(cli), 'extensions.autoUpdate': False,
                    'workbench.startupEditor': 'none', 'files.autoSave': 'off',
                    'update.mode': 'none', 'telemetry.telemetryLevel': 'off'}
        (user / 'settings.json').write_text(json.dumps(settings), encoding='utf-8')
        # Only the test harness is a development extension. The real language
        # client must load from the installed archive, including its dependencies.
        runner = root / 'runner'
        runner.mkdir()
        manifest = {'name': 'sakust-check', 'version': '0.0.1', 'publisher': 'local', 'engines': {'vscode': '*'}}
        (runner / 'package.json').write_text(json.dumps(manifest), encoding='utf-8')
        case = root / 'sample'
        case.mkdir()
        helper = ('struct Token { id: Int; }\n'
                  'pub struct Row<T> { tag: String; value: T; hidden: Token; }\n'
                  'pub func echo<T>(x: T) -> T { return x; }\n')
        (case / 'helper.sak').write_text(helper, encoding='utf-8')
        source = 'import helper;\r\nfunc main() {\r\n    print(f"ёж😀 {helper.echo(42)}");\r\n}\r\n'
        path = case / 'main.sak'
        path.write_bytes(source.encode())
        env = {k: v for k, v in os.environ.items() if k.upper() not in
               ('ELECTRON_RUN_AS_NODE', 'VSCODE_IPC_HOOK_CLI', 'PYTHONHOME', 'PYTHONPATH')}
        flags = ['--user-data-dir', profile, '--extensions-dir', root / 'extensions']
        if os.name == 'nt':
            install = code.parent / 'bin/code.cmd'
        else:
            install = code.parent / 'bin/code'
        subprocess.run([install, *flags, '--install-extension', vsix], cwd=root, env=env, check=True, timeout=90)
        result = root / 'result.json'
        env['SAKUST_VSCODE_RESULT'] = str(result)
        tests = Path(__file__).with_name('vscode_smoke.cjs').resolve()
        proc = subprocess.run([code, *flags, '--disable-workspace-trust', '--skip-welcome', '--skip-release-notes',
                               '--disable-updates', '--disable-gpu', '--extensionDevelopmentPath=' + str(runner),
                               '--extensionTestsPath=' + str(tests), case], cwd=root, env=env, timeout=100)
        report = json.loads(result.read_text(encoding='utf-8')) if result.exists() else {}
        if proc.returncode or not report.get('ok') or path.read_bytes() != source.encode():
            raise RuntimeError((proc.returncode, report))
        print('PASS installed VSIX:', report)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('code', type=Path, help='VS Code application executable (not the CLI wrapper)')
    parser.add_argument('cli', type=Path, help='installed sakust executable')
    parser.add_argument('vsix', type=Path)
    options = parser.parse_args()
    check(*(p.resolve(strict=True) for p in (options.code, options.cli, options.vsix)))
