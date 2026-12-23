"""Preview 1 host with fd_readdir on Windows and Linux. Run in the fixture directory."""

import os
import sys

from wasmtime import Engine, ExitTrap, Linker, Module, Store, WasiConfig


def main():
    config = WasiConfig()
    config.argv = sys.argv[1:]
    config.preopen_dir(os.getcwd(), '/data')
    config.inherit_stdout()
    config.inherit_stderr()
    engine = Engine()
    store = Store(engine)
    store.set_wasi(config)
    linker = Linker(engine)
    linker.define_wasi()
    instance = linker.instantiate(store, Module.from_file(engine, sys.argv[1]))
    try:
        instance.exports(store)['_start'](store)
    except ExitTrap as exit_status:
        return exit_status.code
    return 0


if __name__ == '__main__':
    sys.exit(main())
