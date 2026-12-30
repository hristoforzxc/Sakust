"""Exercise the actual pinned compiler with the same sources as the full driver."""
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import sys
import roundtrip
import query_bytes
import filter_bytes

name = sys.argv[1]
with TemporaryDirectory() as tmp:
    folder = Path(tmp)
    binary = folder / 'trial'
    if name == 'net':
        source = roundtrip.NET / 'serve.rs'
    else:
        module = {'query': query_bytes, 'filter': filter_bytes}[name]
        source = module.RUST
    subprocess.run(['bash', roundtrip.DRIVER, 'rattle-bin', 'upstream', source, binary], check=True, timeout=420)
    print('compiled', name, roundtrip.digest(binary), flush=True)
    if name == 'net':
        roundtrip.check_protocol(binary)
        client = folder / 'client'
        subprocess.run(['g++', roundtrip.NET / 'client.cpp', *roundtrip.options('client', 'linux'), '-o', client], check=True)
        for key, case in roundtrip.CASES.items():
            _, data, audit = roundtrip.trial(binary, client, case, capture=True)
            reference = roundtrip.oracle(case)
            assert all(audit[k] == reference[k] for k in ('input_sha256', 'output_sha256'))
            print('verified', key, len(data), audit, flush=True)
    else:
        module.check_inputs({'Rattle': binary}, folder)
        path = folder / 'records.bin'
        raw, digest = module.generate(path, 8 * 65536 + 29)
        for key in module.CASES:
            _, expected = module.oracle(raw, digest, key)
            assert subprocess.check_output([binary, path, key], timeout=30) == expected
            print('verified', key, len(expected), flush=True)
    print('::notice::Rattle passed ' + name + ' on ' + roundtrip.digest(source), flush=True)
