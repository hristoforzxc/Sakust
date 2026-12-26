"""Build selected Sakust entry points for native hosts or WebAssembly."""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory

from .checker import FunctionSignature, _type_parts
from .codegen import CEmitter
from .compiler import Compilation, compile_source_file
from .integers import NARROW_C_TYPES
from .native import NativeCompilerError
from .stdlib import SERIAL_HANDLES


SCALARS = {'Int': 'int64_t', 'Float': 'double', 'Bool': 'uint8_t', **NARROW_C_TYPES}
VIEWS = {'String': 'char', 'Bytes': 'uint8_t'}
SUFFIX = '.dll' if os.name == 'nt' else '.dylib' if sys.platform == 'darwin' else '.so'


@dataclass(frozen=True, slots=True)
class Export:
    name: str
    signature: FunctionSignature
    result: str
    fallible: bool
    handle: str | None = None

    @property
    def receiver(self) -> bool:
        return self.handle is not None and self.signature.parameters[:1] == (self.handle,)

    @property
    def constructor(self) -> bool:
        return self.result == self.handle

    def prototype(self, prefix: str, *, capture_error: bool = False) -> str:
        args = []
        for i, t in enumerate(self.signature.parameters):
            if t in VIEWS:
                args.extend([f'const {VIEWS[t]} *arg{i}', f'size_t len{i}'])
            else:
                args.append(f'{"uint64_t" if t == self.handle else SCALARS[t]} arg{i}')
        if capture_error:
            args.append('void *output')
        elif self.result != 'Unit':
            result_type = 'uint64_t' if self.constructor else SCALARS.get(self.result, 'sakust_buffer')
            args.append(f'{result_type} *result')
        return f'int32_t {prefix}_{self.name}({", ".join(args) or "void"})'


def _handle_contains_views(app: Compilation, name: str) -> bool:
    """Inspect the full layout, including collections and recursive enum payloads."""
    seen = set()
    pending = [name]
    while pending:
        t = pending.pop()
        if not t or t in seen:
            continue
        seen.add(t)
        base, parts = _type_parts(t)
        if base in SERIAL_HANDLES:
            raise NativeCompilerError(f'--handle cannot retain a call-scoped resource of type {base}')
        if base in ('Array', 'Map'):
            pending.extend(parts)
        elif t in app.checked.struct_layouts:
            pending.extend(field.resolved_type for field in app.checked.struct_layouts[t].fields)
    return bool(seen.intersection(VIEWS))


@dataclass(frozen=True, slots=True)
class Library:
    prefix: str
    exports: tuple[Export, ...]
    wasm: bool = False
    handle: str | None = None
    retains_views: bool = False

    @classmethod
    def select(cls, app: Compilation, name: str, names: tuple[str, ...], *,
               wasm: bool = False, handle: str | None = None) -> Library:
        if not re.fullmatch('[A-Za-z][A-Za-z0-9_]*', name):
            raise NativeCompilerError('use --name with a C identifier starting with a letter')
        if not names:
            raise NativeCompilerError('select at least one pub func with --export NAME')
        if len(set(names)) != len(names):
            raise NativeCompilerError('duplicate library export')
        root = (app.project.root.name,) if app.project else ()
        retains_views = False
        if handle is not None:
            canonical = '.'.join((*root, handle))
            layout = app.checked.struct_layouts.get(canonical)
            if (not layout or not layout.is_public or layout.is_builtin or layout.is_enum or
                    layout.type_parameters or layout.module_path != root or layout.name != handle):
                raise NativeCompilerError('--handle expects a public concrete struct in the library root')
            handle = canonical
            retains_views = _handle_contains_views(app, handle)
            if 'handle_free' in names:
                raise NativeCompilerError('handle_free: reserved handle release function')
        exports = []
        for export in names:
            sig = app.checked.signatures.get((root, export))
            if not sig or not sig.declaration.is_public or sig.declaration.body is None or export == 'main':
                raise NativeCompilerError(f'expected a public Sakust function in the library root: {export}')
            if not re.fullmatch('[A-Za-z_][A-Za-z0-9_]*', export) or export in ('last_error', 'buffer_free'):
                raise NativeCompilerError(f'unsupported or reserved C export name: {export}')
            if sig.declaration.type_parameters or sig.declaration.specialization_of:
                raise NativeCompilerError(f'{export}: export a concrete function instead of a generic declaration')
            for i, t in enumerate(sig.parameters):
                if t == handle:
                    if i:
                        raise NativeCompilerError(f'{export}: the handle must be the first and only handle parameter')
                elif t not in SCALARS and t not in VIEWS:
                    raise NativeCompilerError(f'{export}: unsupported library parameter type {t}')
            base, args = _type_parts(sig.return_type)
            fallible = base == 'std.result.Result' and len(args) == 2 and args[1] == 'String'
            result = args[0] if fallible else sig.return_type
            if result == handle and handle in sig.parameters:
                raise NativeCompilerError(f'{export}: a handle constructor cannot borrow another handle')
            if result not in (*SCALARS, *VIEWS, 'Unit', handle):
                raise NativeCompilerError(f'{export}: unsupported library return type {sig.return_type}')
            exports.append(Export(export, sig, result, fallible, handle))
        if handle and not any(exp.constructor for exp in exports):
            raise NativeCompilerError(f'--handle requires a constructor returning {handle} or Result<{handle}, String>')
        if handle and not any(exp.receiver for exp in exports):
            raise NativeCompilerError(f'--handle requires an export taking {handle} as its first parameter')
        if wasm:
            # The web builder checks the transitive dependencies of the exports.
            return cls(f'sakust_{name}', tuple(exports), True, handle, retains_views)
        for module in app.program.modules:
            if module.module_path in (('std', 'server'), ('std', 'http'), ('std', 'task')):
                raise NativeCompilerError(f'{".".join(module.module_path)} is not available in library builds')
        if app.checked.threaded:
            raise NativeCompilerError('library builds do not support Sakust worker threads')
        return cls(f'sakust_{name}', tuple(exports), False, handle, retains_views)

    def header(self, *, types_only: bool = False) -> str:
        lines = [
            '/* Generated by Sakust. Inputs are borrowed for the duration of a call.',
            ' * String inputs are UTF-8 without NUL. All lengths are byte counts.',
            ' * Pass writable, non-overlapping result storage. Release successful',
            ' * String/Bytes results using this library\'s buffer_free before reuse.',
            ' * last_error is borrowed until the next call on the same thread. */',
            '#ifndef SAKUST_BUFFER_ABI_V1', '#define SAKUST_BUFFER_ABI_V1',
            '#include <stddef.h>', '#include <stdint.h>',
            'typedef struct { uint8_t *data; size_t length; } sakust_buffer;',
            'enum { SAKUST_OK = 0, SAKUST_BAD_ARGUMENT = 1, SAKUST_RUNTIME_ERROR = 2,',
            '       SAKUST_ERR = 3, SAKUST_BUSY = 4 };',
            '#endif',
        ]
        if types_only:
            return '\n'.join(lines)
        lines += [
            '#ifdef __cplusplus', 'extern "C" {', '#endif',
            f'const char *{self.prefix}_last_error(void);',
            f'void {self.prefix}_buffer_free(sakust_buffer *buffer);',
        ]
        if self.handle:
            lines.extend([
                '/* A successful constructor returns an opaque id scoped to this loaded library.',
                ' * Free it once after use. Concurrent calls on the same id return SAKUST_BUSY.',
                ' * A runtime trap invalidates that id. A normal SAKUST_ERR keeps it live. */',
                f'int32_t {self.prefix}_handle_free(uint64_t id);',
            ])
        for exp in self.exports:
            fn = exp.signature.declaration
            args = ', '.join(f'{p.name}: {p.resolved_type}' for p in fn.parameters)
            lines.append(f'/* {exp.name}({args}) -> {exp.signature.return_type} */'.encode('ascii', 'backslashreplace').decode())
            lines.append(exp.prototype(self.prefix) + ';')
        return '\n'.join([*lines, '#ifdef __cplusplus', '}', '#endif', ''])

    def wrappers(self, emitter: CEmitter) -> list[str]:
        handles = []
        if self.handle:
            trace = emitter._tracer(self.handle)
            handles = [f'typedef {emitter._c_type(self.handle)} sk_handle_value;',
                       f'#define SK_HANDLE_FREE {self.prefix}_handle_free',
                       (f'#define sk_handle_trace {trace}' if trace != 'NULL' else
                        'static void sk_handle_trace(const void *slot) { (void)slot; }'),
                       (Path(__file__).with_name('runtime') / 'handles.h').read_text(encoding='ascii')]
        lines = [
            *handles,
            *(['static const char *sk_js_detail;', 'static size_t sk_js_detail_length;'] if self.wasm else []),
            f'SK_EXPORT const char *{self.prefix}_last_error(void) {{ return sk_lib_error; }}',
            f'SK_EXPORT void {self.prefix}_buffer_free(sakust_buffer *buffer) {{',
            '    if (!buffer) return;',
            '    free(buffer->data);',
            '    buffer->data = NULL;',
            '    buffer->length = 0;',
            '}', '',
            'static int32_t sk_lib_finish(int32_t status) {',
        ]
        fs = ('std', 'fs') in emitter.sources
        if fs:
            lines.extend(['    sk_fs_shutdown();', '    sk_fs_serial = 0;'])
        if ('std', 'sqlite') in emitter.sources:
            lines.extend(['    sk_sqlite_shutdown();', '    sk_sqlite_serial = 0;'])
        lines.extend([
            *([] if self.wasm else ['    sk_handle_leave(status == SAKUST_RUNTIME_ERROR);' if self.handle
                                   else '    sk_collect_heap(NULL);']),
            '    sk_lib_active = false;',
            '    return status;',
            '}', '',
            'static int32_t sk_lib_invalid(const char *why) {',
            '    sk_lib_message(0, why, strlen(why));',
            '    return sk_lib_finish(SAKUST_BAD_ARGUMENT);',
            '}', '',
        ])
        for exp in self.exports:
            fn = exp.signature.declaration
            key = (fn.module_path, fn.name)
            lines.extend([
                (f'__attribute__((export_name("fn_{exp.name}"))) ' if self.wasm else 'SK_EXPORT ')
                + exp.prototype(self.prefix) + ' {',
                '    if (sk_lib_active) return SAKUST_BUSY;',
                '    sk_lib_active = true;',
                '    sk_lib_error[0] = 0;',
                *([] if self.wasm else ['    if (setjmp(sk_lib_return)) return sk_lib_finish(SAKUST_RUNTIME_ERROR);']),
            ])
            if exp.result != 'Unit':
                lines.append('    if (!result) return sk_lib_invalid("missing result pointer");')
                lines.append('    memset(result, 0, sizeof(*result));')
            args = []
            roots = '&sk_fs_roots' if fs else 'NULL'
            collect = key in emitter.collectors
            persist = self.retains_views and (exp.receiver or exp.constructor)
            if exp.receiver:
                lines.extend(['    int32_t status = sk_handle_enter(arg0);',
                              '    if (status) return sk_lib_finish(status);'])
                if collect:
                    lines.append(f'    const sk_root owner = {{{roots}, &sk_borrowed->value, sk_handle_trace}};')
                    roots = '&owner'
            for i, t in enumerate(exp.signature.parameters):
                if t == self.handle:
                    args.append('sk_borrowed->value')
                elif t in VIEWS:
                    lines.extend([
                        f'    if ((!arg{i} && len{i}) || len{i} > (size_t)INT64_MAX)',
                        f'        return sk_lib_invalid("invalid {t} buffer at argument {i + 1}");',
                        f'    const char *p{i} = len{i} ? (const char *)arg{i} : "";',
                    ])
                    if t == 'String':
                        lines.extend([
                            f'    if (memchr(p{i}, 0, len{i}) || !sk_valid_utf8(p{i}, len{i}))',
                            f'        return sk_lib_invalid("expected UTF-8 without NUL at argument {i + 1}");',
                        ])
                    if persist:
                        # Both Bytes and String can be converted to the other type.
                        # A retained interior slice must never point into the host.
                        lines.append(f'    sk_string in{i} = sk_copy_text(sk_view(p{i}, len{i}));')
                        if collect:
                            lines.append(f'    const sk_root root{i} = {{{roots}, &in{i}, sk_trace_string}};')
                            roots = f'&root{i}'
                        args.append(f'in{i}')
                    else:
                        args.append(f'sk_view(p{i}, len{i})')
                else:
                    if t == 'Bool':
                        lines.append(f'    if (arg{i} > 1) return sk_lib_invalid("expected Bool at argument {i + 1}");')
                    args.append(f'arg{i}')
            if collect:
                args.insert(0, roots)
            call = f'{emitter._function_symbol(*key)}({", ".join(args)})'
            value = 'value'
            if exp.fallible:
                layout = emitter.structs[exp.signature.return_type]
                tag = next(i for i, field in enumerate(layout.fields) if field.name == 'Err')
                lines.extend([
                    f'    {emitter._c_type(exp.signature.return_type)} outcome = {call};',
                    f'    if (outcome.sk_tag == {tag}) {{',
                    '        sk_string error = outcome.sk_data.sk_f_Err;',
                    *(['        sk_js_detail = error.data;', '        sk_js_detail_length = error.length;']
                      if self.wasm else ['        sk_lib_message(0, error.data, error.length);']),
                    '        return sk_lib_finish(SAKUST_ERR);',
                    '    }',
                ])
                value = 'outcome.sk_data.sk_f_Ok'
            elif exp.result == 'Unit':
                lines.append(f'    {call};')
            else:
                lines.append(f'    {emitter._c_type(exp.result)} value = {call};')
            if exp.constructor:
                lines.append(f'    *result = sk_handle_create({value});')
            elif self.wasm and exp.result in VIEWS:
                # The JS host copies the view before ending the call. The heap
                # and the input frame both stay live until sk_js_end().
                lines.extend([f'    result->data = (uint8_t *){value}.data;',
                              f'    result->length = {value}.length;'])
            elif exp.result in VIEWS:
                # A detached byte store can still be reachable from an exported
                # state. Suppress ownership transfer in that case.
                if exp.receiver and self.retains_views:
                    value = f'sk_view({value}.data, {value}.length)'
                lines.append(f'    *result = sk_lib_buffer({value});')
            elif exp.result != 'Unit':
                lines.append(f'    *result = {value};')
            lines.extend(['    return sk_lib_finish(SAKUST_OK);', '}', ''])
        return lines


def build_library(source: Path, exports: tuple[str, ...], output: Path | None = None, *,
                  name: str | None = None, link_c: tuple[Path, ...] = (),
                  emit_c: bool = False, python: bool = False, rust: bool = False, java: bool = False,
                  java_package: str | None = None, js: bool = False, handle: str | None = None) -> tuple[Path, ...]:
    app = compile_source_file(source, library=True)
    default = app.project.root.name if app.project else source.stem
    if js and (emit_c or link_c or python or rust or java or java_package is not None):
        raise NativeCompilerError('--js builds a separate WebAssembly library. Omit native binding and C options')
    abi = Library.select(app, name or default, exports, wasm=js, handle=handle)
    stem = ('' if js or os.name == 'nt' else 'lib') + (name or default)
    parent = app.project.root.directory if app.project else source.resolve().parent
    suffix = '.wasm' if js else '.c' if emit_c else SUFFIX
    output = output or parent / 'build' / (stem + suffix)
    if output.suffix != suffix:
        raise NativeCompilerError(f'expected a {suffix} output for this library build')
    if java_package is not None and not java:
        raise NativeCompilerError('--java-package requires --java')
    if emit_c and (link_c or python or rust or java):
        raise NativeCompilerError('--emit-c only writes C and a header; omit --link-c, --python, --rust and --java')
    if js:
        from .javascript import portable_application, write_bindings
        portable = portable_application(app, abi)
        outputs = [output, output.with_suffix('.mjs'), output.with_suffix('.d.mts')]
    else:
        outputs = [output, output.with_suffix('.h')]
    if os.name == 'nt' and not emit_c and not js:
        outputs.append(output.with_suffix('.lib'))
    # CPython imports a same-stem .so before a .py module. Strip the usual
    # Unix lib prefix, or give a custom unprefixed .so a distinct host name.
    module = output.stem
    if os.name != 'nt' and module.startswith('lib') and len(module) > 3:
        module = module[3:]
    elif output.suffix == '.so':
        module += '_bindings'
    if python:
        outputs.append(output.with_name(module + '.py'))
    if rust:
        outputs.append(output.with_name(module + '.rs'))
    extra_c = ''
    if java:
        from .java import java_bindings
        filename, java_source, extra_c = java_bindings(abi, 'sakust.bindings' if java_package is None else java_package)
        outputs.append(output.with_name(filename))
    for path in outputs:
        app.output_path(path)
        if path.is_symlink() or (path.exists() and not path.is_file()):
            raise NativeCompilerError(f'expected regular output file: {path}')
        for adapter in link_c:
            if path.exists() and adapter.exists() and path.samefile(adapter):
                raise NativeCompilerError(f'output would overwrite C adapter: {adapter}')
    output.parent.mkdir(parents=True, exist_ok=True)
    outputs = [p.absolute() for p in outputs]
    # Build beside the destination. A compiler/linker failure leaves every
    # file from the previous successful build intact.
    with TemporaryDirectory(prefix='.sakust-lib-', dir=outputs[0].parent) as tmp:
        stage = Path(tmp)
        binary = stage / output.name
        unit = binary if emit_c else stage / 'sakust_module.c'
        if js:
            write_bindings(portable, abi, unit, binary)
        else:
            unit.write_text(CEmitter(app.checked).emit(library=abi) + extra_c, 'ascii', newline='\n')
            binary.with_suffix('.h').write_text(abi.header(), 'ascii', newline='\n')
        if java:
            (stage / filename).write_text(java_source, 'utf-8', newline='\n')
        if not emit_c and not js:
            app.link(unit, binary, 'native', link_c, shared=True)
        if python or rust:
            from .bindings import python_module, rust_module
            if python:
                (stage / (module + '.py')).write_text(python_module(abi, output.name), 'utf-8', newline='\n')
            if rust:
                (stage / (module + '.rs')).write_text(rust_module(abi), 'utf-8', newline='\n')
        for path in outputs:
            if not (stage / path.name).stat().st_size:
                raise NativeCompilerError(f'empty library output: {path.name}')
        for path in outputs:
            (stage / path.name).replace(path)
    return tuple(outputs)
