"""Built-in native modules. Only these compiler-owned files use the runtime ABI."""

# Import path -> (MSVC import library, Unix linker name). An ordinary module
# with an extern declaration always uses the restricted public adapter ABI.
NATIVE_MODULES = {
    ('std', 'http'): ('winhttp', 'curl'),
    ('std', 'sqlite'): ('winsqlite3', 'sqlite3'),
}
