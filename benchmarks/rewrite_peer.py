"""Whole-file reference for valid replace_file inputs in the timing experiment."""

import os
from pathlib import Path
import sys
from tempfile import NamedTemporaryFile


def main(source, target, old, new, limit):
    data = Path(source).read_bytes()
    a, b = old.encode(), new.encode()
    count = data.count(a)
    if len(data) + count * (len(b) - len(a)) > int(limit):
        print('output limit exceeded', file=sys.stderr)
        return 1
    result = data.replace(a, b)
    temp = NamedTemporaryFile(dir=Path(target).parent, delete=False)
    try:
        with temp:
            temp.write(result)
        os.replace(temp.name, target)
    finally:
        Path(temp.name).unlink(missing_ok=True)
    print(count)
    return 0


if __name__ == '__main__':
    sys.exit(main(*sys.argv[1:]))
