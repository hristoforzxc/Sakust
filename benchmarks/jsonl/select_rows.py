"""Select /payload/value on the benchmark's valid UTF-8 JSON Lines corpus."""

import json
import sys


for line in sys.stdin.buffer:
    value = json.loads(line.decode('utf-8'))['payload']['value']
    sys.stdout.buffer.write(json.dumps(value, ensure_ascii=False).encode('utf-8') + b'\n')
