"""Keep measured artifacts immutable while checking today's compiler separately."""

from hashlib import sha256
import json
from pathlib import Path


HERE = Path(__file__).resolve().parent
CHECKSUMS = HERE / 'checksums'
ARCHIVE = json.loads((CHECKSUMS / 'v0.3.0.json').read_bytes())
CURRENT = CHECKSUMS / 'compiler.json'


def archived(name):
    # Git stores LF, some existing Windows checkouts still have CRLF.
    raw = (HERE / name).read_bytes().replace(b'\r\n', b'\n')
    if sha256(raw).hexdigest() != ARCHIVE['reports'][name]:
        raise ValueError(f'{name}: the published report changed')
    return json.loads(raw)


class Signatures:
    """Validate fresh output before looking up the corresponding release value."""

    def __init__(self, *, capture=False):
        self.observed = {}
        self.expected = None if capture else json.loads(CURRENT.read_bytes())

    def measured(self, key, fresh):
        if self.expected is not None and self.expected[key] != fresh:
            raise ValueError(f'{key}: current compiler or source changed, review the difference')
        self.observed[key] = fresh
        return ARCHIVE['signatures'][key]

    def finish(self):
        if self.observed.keys() != ARCHIVE['signatures'].keys():
            raise ValueError('incomplete compiler signature set')
        if self.expected is None:
            # Only the current file is replaceable. Never rewrite the release manifest.
            CURRENT.write_text(json.dumps(self.observed, indent=2, sort_keys=True) + '\n', 'ascii', newline='\n')
        elif self.observed != self.expected:
            raise ValueError('unexpected compiler signature set')
