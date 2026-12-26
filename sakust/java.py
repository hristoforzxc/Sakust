"""Generate a 64-bit Java FFM client and capture native errors inside each downcall."""

from __future__ import annotations

import re

from .integers import NARROW
from .library import Export, Library, VIEWS
from .native import NativeCompilerError


TYPES = {'Int': 'long', 'Float': 'double', 'Bool': 'boolean', 'Bytes': 'byte[]', 'String': 'String', 'Unit': 'void',
         **{t: 'long' if t == 'U32' else 'int' for t in NARROW}}
LAYOUT = {'Int': 'JAVA_LONG', 'Float': 'JAVA_DOUBLE', 'Bool': 'JAVA_BYTE', 'String': 'BUFFER', 'Bytes': 'BUFFER',
          'U8': 'JAVA_BYTE', 'I8': 'JAVA_BYTE', 'U16': 'JAVA_SHORT', 'I16': 'JAVA_SHORT',
          'U32': 'JAVA_INT', 'I32': 'JAVA_INT'}
UNSIGNED = {'U8': 'Byte.toUnsignedInt', 'U16': 'Short.toUnsignedInt', 'U32': 'Integer.toUnsignedLong'}
KEYWORDS = frozenset('''abstract assert boolean break byte case catch char class const continue default do double else
    enum extends final finally float for goto if implements import instanceof int interface long native new package
    private protected public return short static strictfp super switch synchronized this throw throws transient try
    void volatile while true false null _'''.split())
RESERVED = KEYWORDS | frozenset('close wait notify notifyAll getClass toString hashCode clone finalize'.split())


def bridge(prefix: str, exp: Export) -> str:
    # A virtual Java thread can resume on another OS thread after a downcall.
    # Snapshot the TLS message before returning control to the JVM. Do not
    # expose a pointer into either thread's storage to the host.
    args = []
    for i, t in enumerate(exp.signature.parameters):
        args.append(f'arg{i}')
        if t in VIEWS:
            args.append(f'len{i}')
    if exp.result != 'Unit':
        args.append('output')
    declaration = exp.prototype('skj_' + prefix, capture_error=True)
    return f'''
SK_EXPORT {declaration} {{
    if (!output) return SAKUST_BAD_ARGUMENT;
    int32_t status = {prefix}_{exp.name}({', '.join(args)});
    if (status && status != SAKUST_BUSY) {{
        sakust_buffer *err = output;
        size_t size = strlen(sk_lib_error);
        err->data = malloc(size + 1);
        err->length = err->data ? size : 0;
        if (err->data) memcpy(err->data, sk_lib_error, size + 1);
    }}
    return status;
}}
'''


def method(exp: Export, index: int) -> tuple[str, str]:
    if exp.name in RESERVED:
        raise NativeCompilerError(f'{exp.name}: reserved Java binding name')
    args, prepare, layouts, values = [], [], [], []
    for i, t in enumerate(exp.signature.parameters):
        name = f'arg{i}'
        if t == exp.handle:
            args.append(f'Handle {name}')
            layouts.append('JAVA_LONG')
            prepare.append(f'            long token = {name}.sk$id(this);')
            values.append('token')
            continue
        args.append(f'{TYPES[t]} {name}')
        if t in VIEWS:
            layouts.extend(['ADDRESS', 'JAVA_LONG'])
            data = f'sk$utf8({name})' if t == 'String' else f'MemorySegment.ofArray({name})'
            prepare.append(f'            MemorySegment in{i} = {data};')
            values.extend([f'in{i}', f'in{i}.byteSize()'])
        else:
            layouts.append(LAYOUT[t])
            if t in NARROW and t != 'I32':
                low, high = NARROW[t]
                suffix = 'L' if t == 'U32' else ''
                prepare.extend([
                    f'            if ({name} < {low}{suffix} || {name} > {high}{suffix})',
                    f'                throw new IllegalArgumentException("{t} out of range at argument {i + 1}");',
                ])
                carrier = LAYOUT[t].removeprefix('JAVA_').lower()
                values.append(f'({carrier}) {name}')
            else:
                values.append(f'(byte) ({name} ? 1 : 0)' if t == 'Bool' else name)
    r = exp.result
    # A single aligned native block holds either the result or owned error
    # and the inputs. Preserve the original byte counts for every view.
    size = 'BUFFER.byteSize()'
    inputs = [f'in{i}' for i, t in enumerate(exp.signature.parameters) if t in VIEWS]
    for arg in inputs:
        size += f' + {arg}.byteSize()'
    prepare.append(f'            MemorySegment result = arena.allocate({size}, BUFFER.byteAlignment());')
    if inputs:
        prepare.append('            long offset = BUFFER.byteSize();')
    for i, arg in enumerate(inputs):
        prepare.append(f'            {arg} = result.asSlice(offset, {arg}.byteSize()).copyFrom({arg});')
        if i < len(inputs) - 1:
            prepare.append(f'            offset += {arg}.byteSize();')
    layouts.append('ADDRESS')
    values.append('result')
    # U32 uses two slots in the public method and only one for the downcall.
    slots = sum(2 if TYPES.get(t) in ('long', 'double') else 1 for t in exp.signature.parameters)
    if slots > 254 or sum(2 if x in ('JAVA_LONG', 'JAVA_DOUBLE') else 1 for x in layouts) > 253:
        raise NativeCompilerError(f'{exp.name}: too many Java method handle arguments')
    return_type = 'Handle' if exp.constructor else TYPES[r]
    code = [f'    public {return_type} {exp.name}({", ".join(args)}) {{',
            '        lock.readLock().lock();',
            '        try (Arena arena = Arena.ofConfined()) {',
            '            if (!library.scope().isAlive()) throw new IllegalStateException("library closed");',
            *prepare,
            f'            int status = (int) fn{index}.invokeExact({", ".join(values)});',
            *(['            if (status == 2) arg0.sk$discard();',
               '            if (status == 4) throw new CallException(4, "Sakust handle is busy");'] if exp.receiver else []),
            '            if (status != 0) throw sk$failure(status, result);']
    if exp.constructor:
        code.append('            return sk$own(result.get(JAVA_LONG, 0));')
    elif r in VIEWS:
        code.extend(['            byte[] data = sk$take(result);',
                     '            return ' + ('new String(data, UTF_8);' if r == 'String' else 'data;')])
    elif r != 'Unit':
        value = f'result.get({LAYOUT[r]}, 0)'
        if r in UNSIGNED:
            value = f'{UNSIGNED[r]}({value})'
        elif r == 'Bool':
            value += ' != 0'
        code.append(f'            return {value};')
    code.extend(['        } catch (RuntimeException | Error e) {', '            throw e;',
                 '        } catch (Throwable e) {', '            throw new AssertionError(e);',
                 '        } finally {', '            lock.readLock().unlock();', '        }', '    }', ''])
    return ', '.join(layouts), '\n'.join(code)


# The owner holds all live handles so it can release them before unloading
# the library. All native operations (including release) hold the read lock.
# The native table arbitrates overlapping calls on the same handle.
HANDLE = '''
    private final MethodHandle release;
    private final java.util.Set<Handle> handles = java.util.concurrent.ConcurrentHashMap.newKeySet();

    public final class Handle implements AutoCloseable {
        private volatile long id;

        private Handle(long token) { id = token; }

        private long sk$id(@CLASS@ owner) {
            if (owner != @CLASS@.this) throw new IllegalArgumentException("handle belongs to another library");
            long token = id;
            if (token == 0) throw new IllegalStateException("closed Sakust handle");
            return token;
        }

        private void sk$discard() {
            id = 0;
            handles.remove(this);
        }

        public boolean isClosed() { return id == 0; }

        @Override public void close() {
            lock.readLock().lock();
            try {
                long token = id;
                if (token != 0) {
                    sk$release(token);
                    sk$discard();
                }
            } finally {
                lock.readLock().unlock();
            }
        }
    }

    private void sk$release(long token) {
        try {
            int status = (int) release.invokeExact(token);
            if (status == 4) throw new CallException(status, "Sakust handle is busy");
            if (status != 0 && status != 1) throw new CallException(status, "handle release failed");
        } catch (RuntimeException | Error e) {
            throw e;
        } catch (Throwable e) {
            throw new AssertionError(e);
        }
    }

    private Handle sk$own(long token) {
        try {
            Handle handle = new Handle(token);
            handles.add(handle);
            return handle;
        } catch (RuntimeException | Error e) {
            sk$release(token);
            throw e;
        }
    }'''


def java_bindings(abi: Library, package: str) -> tuple[str, str, str]:
    parts = package.split('.')
    if (parts[0] == 'java' or any(name in KEYWORDS or not re.fullmatch(r'[A-Za-z_][A-Za-z_0-9]*', name)
                                  for name in parts)):
        raise NativeCompilerError('expected a valid Java package outside java.*')
    name = 'Sakust' + ''.join(part[:1].upper() + part[1:] for part in abi.prefix[7:].split('_'))
    fields, links, bodies, native = [], [], [], []
    if abi.handle:
        fields.append(HANDLE.replace('@CLASS@', name))
        links.append(f'            release = sk$bind(symbols, "{abi.prefix}_handle_free", '
                     'FunctionDescriptor.of(JAVA_INT, JAVA_LONG));')
    for k, exp in enumerate(abi.exports):
        layouts, body = method(exp, k)
        fields.append(f'    private final MethodHandle fn{k};')
        symbol = f'skj_{abi.prefix}_{exp.name}'
        links.append(f'            fn{k} = sk$bind(symbols, "{symbol}", FunctionDescriptor.of(JAVA_INT, {layouts}));')
        bodies.append(body)
        native.append(bridge(abi.prefix, exp))
    lines = [f'''// Generated by Sakust for 64-bit JDK 22+. Close the library when finished.
package {package};

import java.lang.foreign.*;
import java.lang.invoke.MethodHandle;
import java.nio.CharBuffer;
import java.nio.charset.CharacterCodingException;
import java.nio.file.Path;
import java.util.concurrent.locks.ReentrantReadWriteLock;
import static java.lang.foreign.ValueLayout.*;
import static java.nio.charset.StandardCharsets.UTF_8;

public final class {name} implements AutoCloseable {{
    public static final class CallException extends RuntimeException {{
        private static final long serialVersionUID = 1L;
        public final int status;

        private CallException(int status, String message) {{
            super(message);
            this.status = status;
        }}
    }}

    private static final Linker LINKER = Linker.nativeLinker();
    private static final MemoryLayout BUFFER = MemoryLayout.structLayout(ADDRESS, JAVA_LONG);
    private final ReentrantReadWriteLock lock = new ReentrantReadWriteLock();
    private final Arena library = Arena.ofShared();
    private final MethodHandle free;''', *fields, '', f'''    public {name}(Path binary) {{
        try {{
            if (ADDRESS.byteSize() != 8) throw new UnsupportedOperationException("64-bit JVM required");
            SymbolLookup symbols = SymbolLookup.libraryLookup(binary.toAbsolutePath(), library);
            free = sk$bind(symbols, "{abi.prefix}_buffer_free", FunctionDescriptor.ofVoid(ADDRESS));''',
             *links, '''        } catch (RuntimeException | Error e) {
            library.close();
            throw e;
        }
    }

    private static MethodHandle sk$bind(SymbolLookup symbols, String name, FunctionDescriptor type) {
        MemorySegment f = symbols.find(name).orElseThrow(() -> new UnsatisfiedLinkError(name));
        return LINKER.downcallHandle(f, type);
    }

    private static MemorySegment sk$utf8(String value) {
        try {
            // getBytes would silently substitute malformed UTF-16 input.
            return MemorySegment.ofBuffer(UTF_8.newEncoder().encode(CharBuffer.wrap(value)));
        } catch (CharacterCodingException e) {
            throw new IllegalArgumentException("malformed UTF-16", e);
        }
    }

    private CallException sk$failure(int status, MemorySegment result) throws Throwable {
        if (status == 4) return new CallException(status, "nested Sakust call");
        if (result.get(ADDRESS, 0).address() == 0) return new CallException(status, "out of memory");
        return new CallException(status, new String(sk$take(result), UTF_8));
    }

    private byte[] sk$take(MemorySegment buffer) throws Throwable {
        try {
            int size = Math.toIntExact(buffer.get(JAVA_LONG, 8));
            return buffer.get(ADDRESS, 0).reinterpret(size).toArray(JAVA_BYTE);
        } finally {
            free.invokeExact(buffer);
        }
    }

    @Override public void close() {
        lock.writeLock().lock();
        try {
            if (library.scope().isAlive()) {''',
             *(['                for (Handle handle : handles) handle.close();'] if abi.handle else []),
             '''                library.close();
            }
        } finally {
            lock.writeLock().unlock();
        }
    }
''', *bodies, '}', '']
    return name + '.java', '\n'.join(lines), ''.join(native)
