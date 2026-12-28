from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


class NativeCompilerError(Exception):
    """A required system compiler is missing or rejected generated C code."""


CROSS_TARGETS = {
    "linux-x64": "x86_64-linux-musl",
    "linux-arm64": "aarch64-linux-musl",
    "wasm32-wasi": "wasm32-wasi",
}


def executable_path(source: Path, target: str) -> Path:
    if target == "native":
        return source.with_suffix(".exe" if os.name == "nt" else "")
    if target == "wasm32-wasi":
        return source.with_suffix(".wasm")
    return source.with_name(f"{source.stem}-{target}")


def _visual_studio_installation() -> Path | None:
    candidates: list[Path] = []
    installer = Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"))
    vswhere = installer / "Microsoft Visual Studio" / "Installer" / "vswhere.exe"

    if vswhere.is_file():
        result = subprocess.run(
            [
                str(vswhere),
                "-latest",
                "-products",
                "*",
                "-requires",
                "Microsoft.VisualStudio.Component.VC.Tools.x86.x64",
                "-property",
                "installationPath",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode == 0 and result.stdout.strip():
            candidates.append(Path(result.stdout.strip().splitlines()[0]))

    root = installer / "Microsoft Visual Studio"
    if root.is_dir():
        for version_directory in sorted(root.glob("20*"), reverse=True):
            for edition in ("BuildTools", "Community", "Professional", "Enterprise"):
                candidate = version_directory / edition
                if candidate not in candidates:
                    candidates.append(candidate)

    for candidate in candidates:
        if (candidate / "VC" / "Auxiliary" / "Build" / "vcvars64.bat").is_file():
            return candidate
    return None


def _x64_environment(installation: Path) -> dict[str, str] | None:
    """Resolve the standard x64 C toolchain without running a developer shell."""
    import winreg

    try:
        version = (installation / 'VC/Auxiliary/Build/Microsoft.VCToolsVersion.default.txt').read_text(
            encoding='utf-8-sig'
        ).strip()
        if not re.fullmatch(r'\d+(?:\.\d+)+', version):
            return None
        tools = installation / 'VC/Tools/MSVC' / version
        binaries = tools / 'bin/Hostx64/x64'
        if not all((tools / path).is_file() for path in (
            'bin/Hostx64/x64/cl.exe', 'bin/Hostx64/x64/link.exe', 'include/intrin.h', 'lib/x64/libcmt.lib'
        )):
            return None
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r'SOFTWARE\Microsoft\Windows Kits\Installed Roots') as key:
            sdk = Path(winreg.QueryValueEx(key, 'KitsRoot10')[0])
        versions = [p for p in (sdk / 'Include').iterdir() if re.fullmatch(r'10\.\d+\.\d+\.\d+', p.name)]
        for include in sorted(versions, key=lambda p: tuple(map(int, p.name.split('.'))), reverse=True):
            lib = sdk / 'Lib' / include.name
            if not all(p.is_file() for p in (include / 'ucrt/stdio.h', include / 'um/Windows.h',
                                              include / 'shared/windef.h', lib / 'ucrt/x64/libucrt.lib',
                                              lib / 'um/x64/kernel32.lib')):
                continue
            env = {key.upper(): value for key, value in os.environ.items()}
            env['PATH'] = os.pathsep.join((str(binaries), env.get('PATH', '')))
            env['INCLUDE'] = os.pathsep.join(map(str, [tools / 'include', include / 'ucrt',
                                                       include / 'um', include / 'shared']))
            env['LIB'] = os.pathsep.join(map(str, [tools / 'lib/x64', lib / 'ucrt/x64', lib / 'um/x64']))
            return env
    except (OSError, UnicodeError):
        pass
    return None


def _compiler_environment() -> dict[str, str]:
    installation = _visual_studio_installation()
    if installation is not None:
        direct = _x64_environment(installation)
        if direct is not None:
            return direct
        vcvars = installation / "VC" / "Auxiliary" / "Build" / "vcvars64.bat"
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="ascii", suffix=".cmd", delete=False
        ) as batch_file:
            batch_path = Path(batch_file.name)
            batch_file.write("@echo off\r\nchcp 65001 >nul\r\n")
            batch_file.write(f'call "{vcvars}" >nul\r\n')
            batch_file.write("if errorlevel 1 exit /b 1\r\nset\r\n")
        try:
            result = subprocess.run(
                [os.environ.get("COMSPEC", "cmd.exe"), "/d", "/c", str(batch_path)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                check=False,
            )
        finally:
            batch_path.unlink(missing_ok=True)
        if result.returncode != 0:
            detail = result.stdout.strip() or result.stderr.strip()
            if not detail:
                detail = "vcvars64.bat did not initialize its environment"
            raise NativeCompilerError(f"could not initialize the Visual Studio C compiler: {detail}")
        environment = {key.upper(): value for key, value in os.environ.items()}
        for line in result.stdout.splitlines():
            match = re.match(r"^([^=]+)=(.*)$", line)
            if match is not None:
                environment[match.group(1).upper()] = match.group(2)
        return environment

    raise NativeCompilerError(
        "no supported native C compiler was found; install Visual Studio Build Tools "
        "with the 'Desktop development with C++' workload"
    )


def compile_c_file(c_file: Path, output_path: Path, target: str = "native", *,
                   link_c: tuple[Path, ...] = (), header: Path | None = None,
                   libraries: tuple[str, ...] = (), threads: bool = False,
                   cache_dir: Path | None = None, shared: bool = False) -> None:
    adapters = []
    stems = {c_file.stem.casefold()}
    for path in link_c:
        path = path.resolve()
        if not path.is_file() or path.suffix != '.c':
            raise NativeCompilerError(f'--link-c requires an existing .c file: {path}')
        if output_path.exists() and path.samefile(output_path):
            raise NativeCompilerError(f"output would overwrite C adapter '{path}'")
        # CL names the object from the source stem, even across directories.
        if path.stem.casefold() in stems:
            raise NativeCompilerError(f'duplicate C object name: {path.stem}')
        stems.add(path.stem.casefold())
        adapters.append(str(path))
    environment = None
    if target == "native" and os.name == "nt":
        environment = _compiler_environment()
        compiler = shutil.which("cl.exe", path=environment["PATH"])
        if compiler is None:
            raise NativeCompilerError("Visual Studio initialized, but cl.exe was not on its compiler PATH")
        objects = str(c_file.parent) + '\\' if adapters else str(c_file.with_suffix('.obj'))
        command = [compiler, "/nologo", "/std:c11", "/W4", "/MT", "/O2", "/GL", "/utf-8",
                   f"/Fo:{objects}", f"/Fe:{output_path}"]
        if header:
            # CL accepts incompatible C definitions with a warning by default.
            command.extend([f'/FI{header}', '/we4142', '/we4028', '/we4029'])
        command.extend([str(c_file), *adapters])
        command.extend(f'{name}.lib' for name in libraries)
        if shared:
            command.extend(['/LD', '/link', '/IMPLIB:' + str(output_path.with_suffix('.lib'))])
        elif 'ws2_32' in libraries:
            # Local commands in a multi-purpose executable may never open a
            # socket. /link must follow all inputs and compiler switches.
            command.extend(['delayimp.lib', '/link', '/DELAYLOAD:WS2_32.dll'])
    else:
        if target == "native":
            cc = shutil.which(os.environ.get("CC", "cc"))
            if not cc:
                raise NativeCompilerError("install GCC or Clang and set CC to the compiler executable")
            command = [cc]
        elif target in CROSS_TARGETS:
            zig = shutil.which(os.environ.get("SAKUST_ZIG", "zig"))
            if not zig:
                raise NativeCompilerError(f"{target} requires Zig; set SAKUST_ZIG to the zig executable")
            command = [zig, "cc", "-target", CROSS_TARGETS[target]]
            if target.startswith("linux-"):
                command.append("-static")
        else:
            raise NativeCompilerError(f"unsupported target: {target}")
        if shared and target == 'wasm32-wasi':
            # The default 16 MiB C stack dominates small JS libraries. Heap
            # buffers grow separately. A trapped instance is discarded by JS.
            command.extend(['-mexec-model=reactor', '-Wl,--strip-all', '-Wl,-z,stack-size=1048576'])
        elif shared:
            command.extend(['-fPIC', '-fvisibility=hidden', '-dynamiclib' if sys.platform == 'darwin' else '-shared'])
        if threads and target != 'wasm32-wasi':
            command.append('-pthread')
        if header:
            command.extend(['-include', str(header)])
        command.extend(["-std=c11", "-O2", str(c_file), *adapters])
        command.extend(f'-l{name}' for name in libraries)
        command.extend(["-lm", "-o", str(output_path)])
    output_path.parent.mkdir(parents=True, exist_ok=True)
    if cache_dir is not None and target == 'native' and not adapters and header is None and not shared:
        from .build_cache import cached_build
        cached_build(cache_dir, c_file, output_path, command, environment, _invoke)
    else:
        _invoke(command, environment)


def _invoke(command: list[str], environment: dict[str, str] | None) -> None:
    result = subprocess.run(
        command,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
        env=environment,
    )
    if result.returncode == 0:
        return
    details = "\n".join(part.strip() for part in (result.stdout, result.stderr) if part.strip())
    if not details:
        details = f"{command[0]} exited with status {result.returncode}"
    raise NativeCompilerError(f"native compiler failed:\n{details}")
