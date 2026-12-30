"""Built-in native modules. Only these compiler-owned files use the runtime ABI."""

# Import path -> (MSVC import library, Unix linker name). An ordinary module
# with an extern declaration always uses the restricted public adapter ABI.
# None on Linux means libc alone, also available on our static musl targets.
NATIVE_MODULES = {
    ('std', 'binary'): (None, None),
    ('std', 'bits'): (None, None),
    ('std', 'dir'): (None, None),
    ('std', 'env'): (None, None),
    ('std', 'fs'): ('bcrypt', None),
    ('std', 'csv_stream'): (None, None),  # borrows the std.fs cursor
    ('std', 'http'): ('winhttp', 'curl'),
    ('std', 'json'): (None, None),
    ('std', 'json_record'): (None, None),
    ('std', 'json_stream'): (None, None),
    ('std', 'scan'): (None, None),
    ('std', 'search'): (None, None),
    ('std', 'server'): ('ws2_32', None),
    ('std', 'sqlite'): ('winsqlite3', 'sqlite3'),
    ('std', 'sqlite_json'): (None, None),  # uses std.sqlite, std.json and std.fs
    ('std', 'task'): (None, None),
    ('std', 'time'): (None, None),
    ('std', 'tcp'): ('ws2_32', None),  # monotonic deadlines from std.time
    ('std', 'selector'): (None, None),  # uses std.tcp
}

# These use only memory owned by the guest, including in the browser.
PORTABLE_MODULES = frozenset({('std', 'binary'), ('std', 'bits'), ('std', 'json'),
                              ('std', 'json_record'), ('std', 'scan'), ('std', 'search')})
WASI_MODULES = PORTABLE_MODULES | frozenset({
    ('std', 'dir'), ('std', 'env'), ('std', 'fs'), ('std', 'csv_stream'), ('std', 'json_stream'), ('std', 'time'),
})
WORKER_MODULES = PORTABLE_MODULES | frozenset({
    ('std', 'dir'), ('std', 'http'), ('std', 'json_stream'), ('std', 'time'), ('std', 'tcp'),
    ('std', 'selector'),
})
SERIAL_HANDLES = frozenset({
    'std.fs.Reader', 'std.fs.Writer', 'std.sqlite.Database', 'std.sqlite.Statement', 'std.sqlite.Cursor',
    'std.server.Listener', 'std.server.Request', 'std.task.Task',
    'std.tcp.Token', 'std.tcp.Stream', 'std.tcp.Listener', 'std.tcp.Watch',
    'std.selector.Token', 'std.selector.Selector',
})
