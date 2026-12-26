"""Built-in native modules. Only these compiler-owned files use the runtime ABI."""

# Import path -> (MSVC import library, Unix linker name). An ordinary module
# with an extern declaration always uses the restricted public adapter ABI.
# None on Linux means libc alone, also available on our static musl targets.
NATIVE_MODULES = {
    ('std', 'dir'): (None, None),
    ('std', 'env'): (None, None),
    ('std', 'fs'): ('bcrypt', None),
    ('std', 'csv_stream'): (None, None),  # borrows the std.fs cursor
    ('std', 'http'): ('winhttp', 'curl'),
    ('std', 'scan'): (None, None),
    ('std', 'search'): (None, None),
    ('std', 'server'): ('ws2_32', None),
    ('std', 'sqlite'): ('winsqlite3', 'sqlite3'),
    ('std', 'task'): (None, None),
    ('std', 'time'): (None, None),
}

WASI_MODULES = frozenset({('std', 'dir'), ('std', 'env'), ('std', 'fs'), ('std', 'csv_stream'),
                          ('std', 'scan'), ('std', 'search'), ('std', 'time')})
WORKER_MODULES = frozenset({('std', 'dir'), ('std', 'http'), ('std', 'scan'), ('std', 'search'),
                            ('std', 'time')})
SERIAL_HANDLES = frozenset({
    'std.fs.Reader', 'std.fs.Writer', 'std.sqlite.Database', 'std.sqlite.Statement', 'std.sqlite.Cursor',
    'std.server.Listener', 'std.server.Request', 'std.task.Task',
})
