"""Check all session snapshots with the pinned Rattle toolchain."""
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import presence
import history_scan

with TemporaryDirectory() as tmp:
    folder = Path(tmp)
    binary = folder / 'presence'
    subprocess.run(['bash', history_scan.DRIVER, 'rattle-bin', 'upstream', presence.RUST, binary],
                   check=True, timeout=420)
    presence.check_inputs({'Rattle': binary}, folder)
    path = folder / 'stream.bin'
    for key, digest, (info, expected) in presence.suite().inputs(path, 1048579):
        output = subprocess.check_output([binary, path], timeout=30)
        assert output == expected and history_scan.digest(path) == digest
        print('::notice::Rattle verified', key, len(output), info['output_sha256'], flush=True)
