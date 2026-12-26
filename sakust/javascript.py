"""Build portable Sakust exports as a self-contained WebAssembly reactor."""

from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path
from urllib.parse import quote

from . import ast
from .checker import SERIAL_BUILTINS, CheckedProgram
from .codegen import CEmitter
from .compiler import Compilation
from .integers import NARROW, NARROW_C_TYPES
from .library import Library
from .native import NativeCompilerError
from .stdlib import NATIVE_MODULES, PORTABLE_MODULES


HOST_BUILTINS = SERIAL_BUILTINS | {
    'read_text', 'try_read_text', 'read_bytes', 'try_read_bytes', 'arg_count', 'arg_at',
}
TYPES = {'Int': 'bigint', 'Float': 'number', 'Bool': 'boolean', 'String': 'string',
         'Bytes': 'Uint8Array', 'Unit': 'void', **dict.fromkeys(NARROW, 'number')}


def portable_application(app: Compilation, abi: Library) -> Compilation:
    """Keep only the checked call graph of the selected exports, including callbacks."""
    pending = []
    for exp in abi.exports:
        if exp.name == 'then':
            # A Promise resolving the library would treat it as a thenable.
            raise NativeCompilerError('then: reserved JavaScript binding name')
        pending.append((exp.signature.declaration.module_path, exp.name))
    live = set()
    while pending:
        key = pending.pop()
        if key in live:
            continue
        live.add(key)
        module, name = key
        fn = app.checked.signatures[key].declaration
        if fn.body is None and module not in PORTABLE_MODULES:
            raise NativeCompilerError(f"{'.'.join((*module, name))} is not available with --js")
        for node in ast.walk(fn.body):
            if not isinstance(node, ast.CallExpr):
                continue
            if node.parallel_worker is not None:
                raise NativeCompilerError(f'{node.name} needs native worker threads and cannot be used with --js')
            if node.array_callback is not None:
                pending.append(node.array_callback)
            if node.resolved_name is not None:
                pending.append((node.resolved_module_path, node.resolved_name))
            elif node.name in HOST_BUILTINS:
                raise NativeCompilerError(f'{name}: {node.name} is not available with --js. Pass data as an argument')
    signatures = {k: v for k, v in app.checked.signatures.items() if k in live}
    paths = {key[0] for key in live}
    modules = []
    for m in app.program.modules:
        if m.module_path not in paths:
            continue
        if m.module_path in NATIVE_MODULES and m.module_path not in PORTABLE_MODULES:
            raise NativeCompilerError(f"{'.'.join(m.module_path)} is not available with --js")
        functions = [f for f in m.functions if (m.module_path, f.name) in live]
        modules.append(replace(m, functions=functions))
    program = ast.Program(modules)
    checked = CheckedProgram(program, signatures, app.checked.struct_layouts)
    return replace(app, program=program, checked=checked)


# One allocation covers the output descriptor and every input. The 8-byte
# return slot holds a scalar or {pointer, byte length} on wasm32.
# Numeric-only calls need no allocation. Return data can alias an input, a
# heap object, or static storage until JS has copied it out of linear memory.
BRIDGE = '''
_Static_assert(sizeof(sakust_buffer) == 8, "expected wasm32 buffer layout");
static union {
    int64_t integer; uint64_t handle; double real; uint8_t flag; sakust_buffer view;
    int8_t i8; uint16_t u16; int16_t i16; uint32_t u32; int32_t i32;
} sk_js_scalar;

__attribute__((export_name("@BEGIN@"))) void *sk_js_begin(size_t size) {
    sk_js_detail = NULL;
    sk_js_detail_length = 0;
    sk_lib_error[0] = 0;
    return size == 8 ? (void *)&sk_js_scalar : malloc(size);
}
__attribute__((export_name("end"))) void sk_js_end(void *frame) {
    @CLEANUP@
    if (frame != (void *)&sk_js_scalar) free(frame);
}
__attribute__((export_name("error_data"))) const char *sk_js_error_data(void) {
    return sk_js_detail ? sk_js_detail : sk_lib_error;
}
__attribute__((export_name("error_length"))) size_t sk_js_error_length(void) {
    return sk_js_detail ? sk_js_detail_length : strlen(sk_lib_error);
}
'''


# Each reactor has a separate identity. A trap retires the instance, so an
# old JS object must never regain access when the next reactor reuses id 1.
HANDLES = r'''  let epoch = {};
  let active = false;
  const tokens = new WeakMap();
  const cleanup = typeof FinalizationRegistry === 'function'
    ? new FinalizationRegistry(record => {
        if (record.epoch === epoch && current && !active) current.handle_free(record.id);
      }) : null;

  function handleId(handle) {
    const record = tokens.get(handle);
    if (!record) throw new TypeError('Expected a SakustHandle from this library');
    if (!record.id || record.epoch !== epoch) throw new SakustError(1, 'closed Sakust handle');
    return record.id;
  }

  function own(id) {
    try {
      const record = { id, epoch };
      const handle = Object.freeze({
        get closed() { return !record.id || record.epoch !== epoch; },
        close() {
          if (!record.id || record.epoch !== epoch) return;
          if (active) throw new SakustError(4, 'Sakust library is busy');
          const status = current.handle_free(record.id);
          if (status) throw new SakustError(status, detail(current));
          record.id = 0n;
          cleanup?.unregister(handle);
        }
      });
      tokens.set(handle, record);
      cleanup?.register(handle, record, handle);
      return handle;
    } catch (error) {
      current.handle_free(id);
      throw error;
    }
  }

  function exclusive(fn) {
    return (...args) => {
      if (active) throw new SakustError(4, 'Sakust library is busy');
      active = true;
      try { return fn(...args); }
      finally { active = false; }
    };
  }
'''


MODULE = r'''// Generated by Sakust. Keep this file next to its matching .wasm module.
const signatures = @SIGNATURES@;
const encoder = new TextEncoder();
const decoder = new TextDecoder('utf-8', { fatal: true, ignoreBOM: true });

class SakustError extends Error {
  constructor(status, message) {
    super(message);
    this.name = 'SakustError';
    this.status = status;
  }
}

// Read the intrinsic view bounds exactly once. A subclass can override
// byteLength and resize a backing buffer while other arguments are checked.
const typed = Object.getPrototypeOf(Uint8Array.prototype);
const viewGetter = name => Object.getOwnPropertyDescriptor(typed, name).get;
const tag = viewGetter(Symbol.toStringTag);
const bufferOf = viewGetter('buffer');
const offsetOf = viewGetter('byteOffset');
const lengthOf = viewGetter('byteLength');

function argument(type, value, index) {
  switch (type) {
    case 'Int':
      if (typeof value !== 'bigint') break;
      if (value < -9223372036854775808n || value > 9223372036854775807n)
        throw new RangeError('Int outside signed 64-bit range at argument ' + index);
      return value;
@INTEGER_ARGUMENTS@    case 'Float': if (typeof value === 'number') return value; break;
    case 'Bool': if (typeof value === 'boolean') return Number(value); break;
    case 'String':
      if (typeof value !== 'string') break;
      if (value.includes('\0') || /[\ud800-\udfff]/u.test(value))
        throw new SakustError(1, 'Expected Unicode without NUL at argument ' + index);
      return encoder.encode(value);
    case 'Bytes':
      if (tag.call(value) === 'Uint8Array')
        return new Uint8Array(bufferOf.call(value), offsetOf.call(value), lengthOf.call(value));
      break;
  }
  throw new TypeError('Expected ' + type + ' at argument ' + index);
}

function detail(wasm) {
  const start = wasm.error_data() >>> 0;
  const length = wasm.error_length() >>> 0;
  return decoder.decode(new Uint8Array(wasm.memory.buffer, start, length));
}

function result(wasm, frame, type) {
  if (type === 'Unit') return;
  // The WebAssembly call can grow memory, detaching every old DataView.
  const memory = wasm.memory.buffer;
  const slot = new DataView(memory, frame, 8);
  if (type === 'Int') return slot.getBigInt64(0, true);
  if (type === 'Float') return slot.getFloat64(0, true);
  if (type === 'Bool') return slot.getUint8(0) !== 0;
@INTEGER_RESULTS@  const data = new Uint8Array(memory, slot.getUint32(0, true), slot.getUint32(4, true));
  return type === 'String' ? decoder.decode(data) : data.slice();
}

function createSakust(source) {
  const module = source instanceof WebAssembly.Module ? source : new WebAssembly.Module(source);
  function instantiate() {
    const wasm = new WebAssembly.Instance(module, {}).exports;
    if (typeof wasm.@BEGIN@ !== 'function') throw new TypeError('Mismatched Sakust WebAssembly module');
    wasm._initialize();
    return wasm;
  }
  let current = instantiate();
@HANDLES@  const api = Object.create(null);
  for (const [name, types, output] of signatures) {
    const invoke = (...args) => {
      if (args.length !== types.length) throw new TypeError(name + ' expects ' + types.length + ' arguments');
      let size = 8;
      for (let i = 0; i < types.length; i++) {
        args[i] = @HANDLE_ARG@argument(types[i], args[i], i + 1);
        if (types[i] === 'String' || types[i] === 'Bytes') size += args[i].byteLength;
      }
      if (size > 0xffffffff) throw new RangeError('Arguments exceed WebAssembly memory');
      const wasm = current ??= instantiate();
      let frame = 0;
      let value;
      let running = true;
      try {
        frame = wasm.@BEGIN@(size) >>> 0;
        running = false;
        if (!frame) throw new SakustError(2, 'out of memory');
        const raw = [];
        let offset = frame + 8;
        for (let i = 0; i < types.length; i++) {
          const value = args[i];
          if (types[i] === 'String' || types[i] === 'Bytes') {
            new Uint8Array(wasm.memory.buffer, offset, value.byteLength).set(value);
            raw.push(offset, value.byteLength);
            offset += value.byteLength;
          } else raw.push(value);
        }
        if (output !== 'Unit') raw.push(frame);
        running = true;
        const status = wasm['fn_' + name](...raw);
        running = false;
        if (status) throw new SakustError(status, detail(wasm));
        value = result(wasm, frame, @OUTPUT_TYPE@);
      } catch (error) {
        // Stack exhaustion can be a JS RangeError or InternalError, even
        // though it interrupted a Wasm call. Retire every interrupted instance.
        if (!running && !(error instanceof WebAssembly.RuntimeError)) throw error;
        current = null;@INVALIDATE@
        let message = error.message;
        try { message = detail(wasm) || message; } catch { /* The trapped instance may be unreadable. */ }
        throw new SakustError(2, message);
      } finally {
        if (frame && current === wasm) wasm.end(frame);
      }
      // Finish the borrow before wrapping an id. A host allocation failure
      // must be able to release the just-created state synchronously.
      return @HANDLE_RESULT@value;
    };
    api[name] = @INVOKE@;
  }
  return Object.freeze(api);
}

export { createSakust, SakustError };

export async function loadSakust(url = new URL(@FILENAME@, import.meta.url)) {
  const target = new URL(url, import.meta.url);
  if (target.protocol === 'file:' && typeof process !== 'undefined' && process.versions?.node) {
    const { readFile } = await import('node:fs/promises');
    return createSakust(await readFile(target));
  }
  const response = await fetch(target);
  if (!response.ok) throw new Error('Cannot load Sakust module: HTTP ' + response.status);
  return createSakust(await WebAssembly.compile(await response.arrayBuffer()));
}
'''


def integer_bindings(abi: Library) -> tuple[str, str]:
    inputs = {t for exp in abi.exports for t in exp.signature.parameters}
    outputs = {exp.result for exp in abi.exports}
    arguments, results = [], []
    for t, (low, high) in NARROW.items():
        if t in inputs:
            arguments.append(f"""    case '{t}':
      if (typeof value !== 'number') break;
      if (!Number.isInteger(value) || value < {low} || value > {high})
        throw new RangeError('{t} out of range at argument ' + index);
      return value;
""")
        if t in outputs:
            width = NARROW_C_TYPES[t].removesuffix('_t').capitalize()
            args = '0' if t in ('I8', 'U8') else '0, true'
            results.append(f"  if (type === '{t}') return slot.get{width}({args});\n")
    return ''.join(arguments), ''.join(results)


def write_bindings(app: Compilation, abi: Library, unit: Path, binary: Path) -> None:
    def external(t: str) -> str:
        return 'SakustHandle' if t == abi.handle else t

    signatures = [[e.name, tuple(map(external, e.signature.parameters)), external(e.result)] for e in abi.exports]
    spec = json.dumps(signatures, separators=(',', ':'))
    identity = json.dumps([abi.prefix, signatures, [e.fallible for e in abi.exports]])
    if abi.handle:
        identity += ':handle:' + abi.handle
    begin = 'begin_v1_' + sha256(identity.encode()).hexdigest()[:24]
    cleanup = 'sk_handle_leave(false);' if abi.handle else 'if (sk_gc.objects) sk_collect_heap(NULL);'
    bridge = BRIDGE.replace('@BEGIN@', begin).replace('@CLEANUP@', cleanup)
    unit.write_text(CEmitter(app.checked).emit(library=abi) + bridge,
                    'ascii', newline='\n')
    app.link(unit, binary, 'wasm32-wasi', (), shared=True)
    arguments, results = integer_bindings(abi)
    js = MODULE.replace('@SIGNATURES@', spec).replace('@BEGIN@', begin)
    js = js.replace('@INTEGER_ARGUMENTS@', arguments).replace('@INTEGER_RESULTS@', results)
    js = js.replace('@HANDLES@', HANDLES if abi.handle else '')
    js = js.replace('@HANDLE_ARG@', "types[i] === 'SakustHandle' ? handleId(args[i]) : " if abi.handle else '')
    js = js.replace('@OUTPUT_TYPE@', "output === 'SakustHandle' ? 'Int' : output" if abi.handle else 'output')
    js = js.replace('@HANDLE_RESULT@', "output === 'SakustHandle' ? own(value) : " if abi.handle else '')
    js = js.replace('@INVOKE@', 'exclusive(invoke)' if abi.handle else 'invoke')
    js = js.replace('@INVALIDATE@', '\n        epoch = {};' if abi.handle else '')
    binary.with_suffix('.mjs').write_text(js.replace('@FILENAME@', json.dumps('./' + quote(binary.name))),
                                          'utf-8', newline='\n')
    lines = [
        'export declare class SakustError extends Error {', '  readonly status: number;',
        '  constructor(status: number, message: string);', '}',
    ]
    if abi.handle:
        lines.extend(['declare const owner: unique symbol;', 'export interface SakustHandle {',
                      '  readonly [owner]: never;', '  readonly closed: boolean;', '  close(): void;', '}'])
    lines.append('export interface SakustLibrary {')
    types = {**TYPES, 'SakustHandle': 'SakustHandle'}
    for name, parameters, result in signatures:
        args = ', '.join(f'arg{i}: {types[t]}' for i, t in enumerate(parameters))
        lines.append(f'  readonly {name}: ({args}) => {types[result]};')
    lines.extend(['}', 'export declare function createSakust(source: WebAssembly.Module | ArrayBuffer | Uint8Array): SakustLibrary;',
                  'export declare function loadSakust(url?: string | URL): Promise<SakustLibrary>;', ''])
    binary.with_suffix('.d.mts').write_text('\n'.join(lines), 'utf-8', newline='\n')
