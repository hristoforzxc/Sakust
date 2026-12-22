from collections import Counter
from pathlib import Path
import sys


data = Path(sys.argv[1]).read_bytes()
data.decode('utf-8')
if b'\0' in data:
    sys.exit(1)
counts = Counter(data.split())
sys.stdout.buffer.writelines(b'%s\t%d\n' % item for item in counts.items())
