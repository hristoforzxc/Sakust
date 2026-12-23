"""Built-in native modules. Only these compiler-owned files use the runtime ABI."""

# Import path -> (MSVC import library, Unix linker name). An ordinary module
# with an extern declaration always uses the restricted public adapter ABI.
# None on Linux means libc alone, also available on our static musl targets.
NATIVE_MODULES = {
    ('std', 'http'): ('winhttp', 'curl'),
    ('std', 'server'): ('ws2_32', None),
    ('std', 'sqlite'): ('winsqlite3', 'sqlite3'),
}

SERIAL_HANDLES = frozenset({'std.sqlite.Database', 'std.server.Listener', 'std.server.Request'})
