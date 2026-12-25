"""Verify Sakust programs in isolated Alpine guests, optionally compiling inside Linux."""

import argparse
import gzip
import hashlib
import re
import shutil
import stat
import struct
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
KERNELS = {
    'x86_64': 'e0d2b6564c86a6979191387635e362b980ae948046dc0e4c85112064245adea2',
    'aarch64': '76c75d9e2f489ff3616ab70108891d4a5966e5dd96065a4bd17f0738c213e85a',
}
ROOTFS = {
    'x86_64': 'b1382140c8e6c1b83d2aa7a1e2f1ea96d049110e9e75f79ea64af63ec0fa5a53',
    'aarch64': 'ec3045bc27d4fdb0a6f4405f7f8a71058477832225c03f853f062e949d442964',
}


def verified(path, expected):
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError(f'unexpected Alpine 3.25.1 file: {path}')
    return data


def initrd(files, rootfs=None):
    """Write newc directly, including a Linux console device, even on Windows."""
    archive = bytearray()

    def add(name, mode, data=b'', major=0, minor=0):
        name = name.encode() + b'\0'
        fields = (len(archive) + 1, mode, 0, 0, 1, 0, len(data), 0, 0, major, minor, len(name), 0)
        archive.extend(('070701' + ''.join(f'{n:08x}' for n in fields)).encode())
        archive.extend(name)
        archive.extend(bytes(-len(archive) % 4))
        archive.extend(data)
        archive.extend(bytes(-len(archive) % 4))

    directories = set()

    def directory(name, mode=0o755):
        if name and name not in directories:
            directory(name.rpartition('/')[0])
            add(name, stat.S_IFDIR | mode)
            directories.add(name)

    if rootfs:
        with tarfile.open(rootfs) as root:
            for entry in root:
                name = entry.name.removeprefix('./')
                if name in ('', '.'):
                    continue
                if entry.isdir():
                    directory(name, entry.mode)
                elif entry.issym():
                    add(name, stat.S_IFLNK | entry.mode, entry.linkname.encode())
                elif entry.isfile():
                    add(name, stat.S_IFREG | entry.mode, root.extractfile(entry).read())
                else:
                    raise ValueError(f'unhandled rootfs entry: {entry.name}')
    directory('dev')
    add('dev/console', stat.S_IFCHR | 0o600, major=5, minor=1)
    # BusyBox redirects a background command's stdin before opening its FIFO.
    add('dev/null', stat.S_IFCHR | 0o666, major=1, minor=3)
    for name, data in files.items():
        directory(name.rpartition('/')[0])
        add(name, stat.S_IFREG | 0o755, data)
    add('TRAILER!!!', 0)
    return gzip.compress(archive, compresslevel=1, mtime=0)


def build(source, dest, target, *extra):
    path = ROOT / 'examples' / source
    subprocess.run([sys.executable, '-m', 'sakust', 'build', path if path.is_dir() else path.with_suffix('.sak'),
                    '--target', target, '-o', dest, *extra], cwd=ROOT, check=True)
    return dest.read_bytes()


def bundle(name, work):
    source = ROOT / 'examples' / name
    archive = work / (name + '.sakpkg')
    subprocess.run([sys.executable, '-m', 'sakust', 'pack', source, '-o', archive], cwd=ROOT, check=True)
    return archive


def restored(name, work):
    destination = work / 'restored' / name
    subprocess.run([sys.executable, '-m', 'sakust', 'unpack', bundle(name, work), '-o', destination],
                   cwd=ROOT, check=True)
    return destination


def guest_compiler(files, assets, work):
    # apk checks the local index and packages against the pinned rootfs's keys.
    repo = assets / 'native' / 'x86_64'
    files['repo/x86_64/APKINDEX.tar.gz'] = (repo / 'APKINDEX.tar.gz').read_bytes()
    for package in repo.glob('*.apk'):
        files['repo/x86_64/' + package.name] = package.read_bytes()
    for path in (ROOT / 'sakust').rglob('*'):
        if path.suffix in ('.py', '.h', '.sak') and path.is_file():
            files[path.relative_to(ROOT).as_posix()] = path.read_bytes()
    for name in ('word_count', 'csv_totals', 'csv_to_jsonl', 'tail_lines', 'json_get', 'jsonl_get', 'jsonl_file',
                 'jsonl_dir', 'wav_info', 'serve_file', 'json_api', 'stock_diff', 'replace_file', 'settle_csv',
                 'reconcile_csv', 'latency_report', 'select_csv', 'report_path', 'audit_summary'):
        files[name + '.sak'] = (ROOT / 'examples' / (name + '.sak')).read_bytes()
    # The guest receives neither the checkout nor a sibling series directory.
    for name in ('metrics', 'ledger', 'order_release'):
        archive = bundle(name, work)
        files[archive.name] = archive.read_bytes()
    for name in ('main.sak', 'peak.c'):
        files['examples/pcm/' + name] = (ROOT / 'examples/pcm' / name).read_bytes()
    files['clock.sak'] = (ROOT / 'tests/clock.sak').read_bytes()
    files['propagation.sak'] = (ROOT / 'tests/propagation.sak').read_bytes()
    files['env_probe.sak'] = (ROOT / 'tests/env_probe.sak').read_bytes()
    files['tasks.sak'] = (ROOT / 'tests/tasks.sak').read_bytes()
    return '''export PATH=/usr/bin:/bin:/usr/sbin:/sbin
mount -t devtmpfs devtmpfs /dev || fail dev
mount -t proc proc /proc || fail proc
mount -t sysfs sysfs /sys || fail sys
echo /repo >/etc/apk/repositories
set -- /repo/x86_64/*.apk
apk --no-network --no-progress verify "$@" || fail verify-packages
echo "PASS apk verify $# packages"
apk --no-network --no-progress --no-cache add gcc musl-dev python3 || fail apk
export CC=gcc PYTHONUTF8=1
python3 --version || fail python
gcc -dumpfullversion || fail gcc
for p in metrics ledger order_release; do
    python3 -m sakust inspect "$p.sakpkg" || fail inspect-"$p"
    python3 -m sakust unpack "$p.sakpkg" -o "examples/$p" || fail unpack-"$p"
    python3 -m sakust pack "examples/$p" -o copy.sakpkg || fail pack-"$p"
    /bin/busybox cmp "$p.sakpkg" copy.sakpkg || fail bundle-bytes-"$p"
done
echo 'PASS host and guest .sakpkg bytes match for metrics, ledger and order_release'
python3 -m sakust build word_count.sak -o /words || fail build-words
python3 -m sakust build csv_totals.sak -o /csv || fail build-csv
python3 -m sakust build csv_to_jsonl.sak -o /convert || fail build-convert
python3 -m sakust build tail_lines.sak -o /tail || fail build-tail
python3 -m sakust build json_get.sak -o /json || fail build-json
python3 -m sakust build jsonl_get.sak -o /jsonl || fail build-jsonl
python3 -m sakust build jsonl_file.sak -o /snapshot || fail build-snapshot
python3 -m sakust build jsonl_dir.sak -o /merge || fail build-merge
python3 -m sakust build serve_file.sak -o /serve || fail build-server
python3 -m sakust build json_api.sak -o /api || fail build-api
python3 -m sakust test examples/metrics/vendor/series || fail test-series
python3 -m sakust build examples/metrics -o /metrics || fail build-metrics
python3 -m sakust build wav_info.sak -o /wav || fail build-wav
python3 -m sakust test examples/ledger || fail test-ledger
python3 -m sakust build examples/ledger -o /ledger || fail build-ledger
python3 -m sakust build examples/pcm/main.sak --link-c examples/pcm/peak.c -o /pcm || fail build-pcm
python3 -m sakust build clock.sak -o /clock || fail build-clock
python3 -m sakust build propagation.sak -o /propagation || fail build-propagation
python3 -m sakust build env_probe.sak -o /envprobe || fail build-envprobe
python3 -m sakust build tasks.sak -o /tasks || fail build-tasks
python3 -m sakust build stock_diff.sak -o /stock_diff || fail build-stock-diff
python3 -m sakust build replace_file.sak -o /replace_file || fail build-replace-file
python3 -m sakust build settle_csv.sak -o /settle || fail build-settle
python3 -m sakust build reconcile_csv.sak -o /reconcile || fail build-reconcile
python3 -m sakust build latency_report.sak -o /latency || fail build-latency
python3 -m sakust build select_csv.sak -o /select_csv || fail build-select
python3 -m sakust build report_path.sak -o /report_path || fail build-report-path
python3 -m sakust build audit_summary.sak -o /audit_summary || fail build-audit-summary
python3 -m sakust test examples/order_release || fail test-release
python3 -m sakust build examples/order_release -o /order_release || fail build-release
echo 'PASS native CC=gcc build'
'''


def check(options, arch, work):
    arm = arch == 'aarch64'
    cpu = 'arm64' if arm else 'x64'
    system = f'qemu-system-{arch}'
    qemu = shutil.which(system, path=str(options.qemu)) if options.qemu else shutil.which(system)
    if not qemu:
        raise FileNotFoundError(system)
    kernel = options.assets / arch / 'vmlinuz-virt'
    image = verified(kernel, KERNELS[arch])
    if arm:
        # ARM64 EFI zboot uses a compressed Image, not directly bootable by -kernel.
        offset, size = struct.unpack_from('<II', image, 8)
        image = gzip.decompress(image[offset:offset + size])
        if image[56:60] != b'ARM\x64':
            raise ValueError('expected ARM64 Linux Image')
        kernel = work / 'Image'
        kernel.write_bytes(image)
    tar = options.assets / f'alpine-minirootfs-3.25.1-{arch}.tar.gz'
    verified(tar, ROOTFS[arch])
    files = {}
    script = '''#!/bin/busybox sh
/bin/busybox uname -rm
fail() { echo "FAILED $1"; /bin/busybox reboot -f; exit 1; }
'''
    if options.native_gcc:
        script += guest_compiler(files, options.assets, work)
    else:
        with tarfile.open(tar) as root:
            for p in ('bin/busybox', f'lib/ld-musl-{arch}.so.1'):
                files[p] = root.extractfile('./' + p).read()
        files['words'] = ((options.words / f'words-{cpu}').read_bytes() if options.words else
                          build('word_count', work / 'words', 'linux-' + cpu))
        if not options.words:
            files['csv'] = build('csv_totals', work / 'csv', 'linux-' + cpu)
            files['convert'] = build('csv_to_jsonl', work / 'convert', 'linux-' + cpu)
            files['tail'] = build('tail_lines', work / 'tail', 'linux-' + cpu)
            files['json'] = build('json_get', work / 'json', 'linux-' + cpu)
            files['jsonl'] = build('jsonl_get', work / 'jsonl', 'linux-' + cpu)
            files['snapshot'] = build('jsonl_file', work / 'snapshot', 'linux-' + cpu)
            files['merge'] = build('jsonl_dir', work / 'merge', 'linux-' + cpu)
            files['serve'] = build('serve_file', work / 'serve', 'linux-' + cpu)
            files['api'] = build('json_api', work / 'api', 'linux-' + cpu)
            files['metrics'] = build(restored('metrics', work), work / 'metrics', 'linux-' + cpu)
            files['wav'] = build('wav_info', work / 'wav', 'linux-' + cpu)
            files['ledger'] = build(restored('ledger', work), work / 'ledger', 'linux-' + cpu)
            files['pcm'] = build('pcm/main', work / 'pcm', 'linux-' + cpu, '--link-c', 'examples/pcm/peak.c')
            files['clock'] = build(ROOT / 'tests/clock.sak', work / 'clock', 'linux-' + cpu)
            files['propagation'] = build(ROOT / 'tests/propagation.sak', work / 'propagation', 'linux-' + cpu)
            files['envprobe'] = build(ROOT / 'tests/env_probe.sak', work / 'envprobe', 'linux-' + cpu)
            files['tasks'] = build(ROOT / 'tests/tasks.sak', work / 'tasks', 'linux-' + cpu)
            files['stock_diff'] = build('stock_diff', work / 'stock_diff', 'linux-' + cpu)
            files['replace_file'] = build('replace_file', work / 'replace_file', 'linux-' + cpu)
            files['settle'] = build('settle_csv', work / 'settle', 'linux-' + cpu)
            files['reconcile'] = build('reconcile_csv', work / 'reconcile', 'linux-' + cpu)
            files['latency'] = build('latency_report', work / 'latency', 'linux-' + cpu)
            files['select_csv'] = build('select_csv', work / 'select_csv', 'linux-' + cpu)
            for name in ('report_path', 'audit_summary'):
                files[name] = build(name, work / name, 'linux-' + cpu)
            files['order_release'] = build(restored('order_release', work), work / 'order_release', 'linux-' + cpu)

    words = 'ёж 12\v12\r\n🥝\u00a0A\tёж a A 008 8\n'.encode() * 257
    counts = {}
    for token in re.findall(rb'[^\x09-\x0d ]+', words):
        counts[token] = counts.get(token, 0) + 1
    files['вход файл.txt'] = words
    files['expected'] = b''.join(k + b'\t%d\n' % v for k, v in counts.items())
    script += '''/words '/вход файл.txt' >actual || fail words
/bin/busybox cmp actual expected || fail output
/words missing >actual
[ $? -eq 1 ] || fail missing
/words >actual
[ $? -eq 2 ] || fail usage
echo 'PASS word_count status=0,1,2 exact-output'
'''
    if not options.words:
        files['windows-path.txt'] = (r'\\shop\stock\reports\чай.12.summary.json' + '\n').encode()
        files['posix-path.txt'] = '/in/reports/чай.12.summary.json\n'.encode()
        files['audit.json'] = (b'{"pending":{"recorded":0,"missing":2,"conflict":0},'
                               b'"confirmed":{"recorded":3,"missing":1,"conflict":0},'
                               b'"first_issue":{"id":"007","state":"missing","confirmed":true}}')
        files['audit-expected.json'] = b'{"pending":2,"confirmed":4,"issues":1,"first_id":"007"}\n'
        script += '''/report_path windows '//shop/stock/2026/../чай.12.csv' >actual || fail windows-path
/bin/busybox cmp actual windows-path.txt || fail windows-path-result
/report_path posix '/in/2026/../чай.12.csv' >actual || fail posix-path
/bin/busybox cmp actual posix-path.txt || fail posix-path-result
/report_path windows 'C:/x.csv/' >actual 2>error
[ $? -eq 1 ] && [ ! -s actual ] || fail path-reject
echo 'PASS report_path POSIX and UNC paths, UTF-8 interpolation and invalid suffix'
/audit_summary <audit.json >actual 2>error
[ $? -eq 3 ] && [ ! -s error ] || fail audit-status
/bin/busybox cmp actual audit-expected.json || fail audit-result
echo '{}' | /audit_summary >actual 2>error
[ $? -eq 1 ] && [ ! -s actual ] && [ -s error ] || fail audit-reject
echo 'PASS audit_summary typed JSON fields, issue status and missing field'
'''
        files['requests.csv'] = b'status,ms\r\n' + b'200,2\n204,10\n500,60000\n' * 257
        files['bad-requests.csv'] = files['requests.csv'] + b'500,60001'
        files['requests.json'] = b'{"requests":771,"ok":514,"p50_ms":2,"p95_ms":10}\n'
        script += '''/latency requests.csv >actual || fail latency
/bin/busybox cmp actual requests.json || fail latency-result
/latency - <bad-requests.csv >actual 2>error
[ $? -eq 1 ] && [ ! -s actual ] || fail latency-reject
[ "$(/bin/busybox cat error)" = 'record 773: expected ms 0..60000' ] || fail latency-message
echo 'PASS latency_report sequential array operations, exact ranks and late rejection'
'''
        files['orders.csv'] = 'id,buyer,sku,qty,note\r\n007,A,"чай,зелёный",2,"a\nb"\n7,B,milk,1,'.encode()
        files['shipping.csv'] = 'sku,id,qty,note\n"чай,зелёный",007,2,"a\nb"\nmilk,7,1,\n'.encode()
        files['wrong-order.csv'] = files['shipping.csv'].replace(b'milk,7,', b'milk,007,')
        files['truncated.csv'] = files['orders.csv'] + b'\nbad'
        script += '''/select_csv orders.csv candidate.csv sku id qty note >actual || fail select
[ "$(/bin/busybox cat actual)" = '{"rows":2,"columns":4}' ] || fail select-summary
/bin/busybox cmp candidate.csv shipping.csv || fail select-order
/select_csv - candidate.csv sku id qty note <truncated.csv >actual 2>error
[ $? -eq 1 ] && [ ! -s actual ] || fail select-reject
/bin/busybox cmp candidate.csv shipping.csv || fail select-rollback
/order_release orders.csv candidate.csv report.csv >actual || fail release
[ "$(/bin/busybox cat actual)" = '{"rows":2,"units":3}' ] || fail release-summary
/bin/busybox cmp report.csv shipping.csv || fail release-data
/order_release orders.csv wrong-order.csv report.csv >actual 2>error
[ $? -eq 1 ] && [ ! -s actual ] || fail release-reject
[ "$(/bin/busybox cat error)" = 'record 3: id mismatch' ] || fail release-error
/bin/busybox cmp report.csv shipping.csv || fail release-rollback
echo 'PASS select_csv and order_release: multiline UTF-8, column order, leading zeros and rollback'
'''
        files['money.csv'] = b'id,amount\r\n007,0.01\nr,-0.05\nx,0.03'
        files['money.saved'] = b'id,amount,fee,net\n007,0.01,0.00,0.01\nr,-0.05,-0.02,-0.03\nx,0.03,0.02,0.01\n'
        files['money.summary'] = b'{"rows":3,"amount":"-0.01","fee":"0.00","net":"-0.01"}\n'
        files['money.bad'] = b'id,amount\na,-92233720368547758.08\nb,-0.01'
        files['bank.csv'] = b'id,net\r\n007,0.02\n007,-0.01\np,0\nx,0.02'
        files['bank.bad'] = b'id,net\n007,0.01\nx,0.01\nr,-0.03'
        files['diff.saved'] = b'id,expected,actual,status\np,,0.00,unexpected\nr,-0.03,,missing\nx,0.01,0.02,different\n'
        files['diff.summary'] = b'{"matched":1,"missing":1,"unexpected":1,"different":1}\n'
        script += '''/settle money.csv money.csv 5000 >actual || fail settle
/bin/busybox cmp actual money.summary || fail settlement-summary
/bin/busybox cmp money.csv money.saved || fail settlement-lines
/settle - money.csv 5000 <money.bad >actual 2>error
[ $? -eq 1 ] && [ ! -s actual ] || fail settlement-reject
[ "$(/bin/busybox cat error)" = 'record 3: amount overflow' ] || fail settlement-overflow
/bin/busybox cmp money.csv money.saved || fail settlement-rollback
echo 'PASS settle_csv half-even fees, negative refund, in-place publication and overflow rollback'
/reconcile money.csv bank.csv diff.csv >actual
[ $? -eq 3 ] || fail reconcile-status
/bin/busybox cmp actual diff.summary || fail reconcile-summary
/bin/busybox cmp diff.csv diff.saved || fail reconcile-output
/reconcile money.csv bank.bad diff.csv >actual 2>error
[ $? -eq 1 ] && [ ! -s actual ] || fail reconcile-reject
[ "$(/bin/busybox cat error)" = 'bank record 4: id out of order' ] || fail reconcile-error
/bin/busybox cmp diff.csv diff.saved || fail reconcile-rollback
echo 'PASS reconcile_csv split payment, absent vs zero, sorted merge and late rollback'
'''
        files['rewrite.in'] = b'\xff' * 16383 + '猫猫'.encode() + b'\x00\xe7\x8c'
        files['rewrite.old'] = files['rewrite.in']
        files['rewrite.new'] = files['rewrite.in'].replace('猫'.encode(), b'tea')
        script += '''/replace_file rewrite.in rewrite.in 猫 tea 16391 >actual 2>error
[ $? -eq 1 ] && [ ! -s actual ] || fail rewrite-limit
/bin/busybox cmp rewrite.in rewrite.old || fail rewrite-rollback
/replace_file rewrite.in rewrite.in 猫 tea 16392 >actual || fail rewrite
[ "$(/bin/busybox cat actual)" = 2 ] || fail rewrite-count
/bin/busybox cmp rewrite.in rewrite.new || fail rewrite-bytes
echo 'PASS replace_file split UTF-8, binary suffix, in-place rollback and publication'
'''
        files['want.tasks'] = b'42\n'
        files['before.jsonl'] = (ROOT / 'examples/ledger/expected.jsonl').read_bytes()
        files['after.jsonl'] = (ROOT / 'examples/stock/after.jsonl').read_bytes()
        files['want.diff'] = (ROOT / 'examples/stock/changes.jsonl').read_bytes()
        script += '''/tasks >actual || fail tasks
/bin/busybox cmp actual want.tasks || fail task-result
/stock_diff before.jsonl after.jsonl >actual || fail stock-diff
/bin/busybox cmp actual want.diff || fail stock-diff-result
echo 'PASS std.task borrowed inputs, cycles, cancellation, shutdown and stock_diff'
'''
        files['want.propagation'] = b'30\ninvalid decimal Int\n0\nInt parsing overflow\nexpected two numbers\n0\n-1\n'
        files['env-missing'] = b'missing\n'
        files['env-empty'] = b'present:\n'
        files['env-unicode'] = 'present:чай 🐈\n'.encode()
        # Preserve the raw byte through initrd creation and UTF-8 script encoding.
        files['env-raw'] = b'\xff'
        files['env-invalid-utf8'] = b'error:environment value is not valid UTF-8\n'
        script += '''/bin/busybox env -u SAKUST_ENV_ABSENT_TEST /envprobe SAKUST_ENV_ABSENT_TEST >actual || fail env-missing
/bin/busybox cmp actual env-missing || fail env-missing-output
/bin/busybox env SAKUST_ENV_EMPTY_TEST= /envprobe SAKUST_ENV_EMPTY_TEST >actual || fail env-empty
/bin/busybox cmp actual env-empty || fail env-empty-output
/bin/busybox env SAKUST_ENV_UNICODE_TEST='чай 🐈' /envprobe SAKUST_ENV_UNICODE_TEST >actual || fail env-unicode
/bin/busybox cmp actual env-unicode || fail env-unicode-output
/bin/busybox env BAD="$(/bin/busybox cat env-raw)" /envprobe BAD >actual || fail env-invalid-run
/bin/busybox cmp actual env-invalid-utf8 || fail env-invalid-output
echo 'PASS std.env missing, empty, Unicode, sliced name and invalid UTF-8'
'''
        files['input.csv'] = '\ufeff"group",amount\r\n"x,y",42\nёж,-9\r"x,y",-11\n"a\r\nb",+7\n"a\nb",1'.encode()
        files['want.csv'] = 'group,amount\n"x,y",31\nёж,-9\n"a\r\nb",7\n"a\nb",1\n'.encode()
        files['bad.csv'] = files['input.csv'] + b'\r\n"missing\nquote'
        files['want.error'] = b'record 7: unterminated CSV quote\n'
        files['want.groups'] = '"x,y"\n"ёж"\n"x,y"\n"a\\r\\nb"\n"a\\nb"\n'.encode()
        files['records'] = b'old\r\n' * 25000 + 'one\r\n\nёж'.encode()
        files['last'] = 'one\n\nёж\n'.encode()
        files['records.json'] = b'{"a/b":[null,{"~1":"\\ud83d\\udc31","n":1.200e400}]}'
        files['want.json'] = '{"~1":"🐱","n":1.200e400}\n'.encode()
        files['want.health'] = b'{"ok":true}'
        files['want.node'] = b'1.200e400'
        files['batch.jsonl'] = b''.join(b'{"v":%d.00}\n' % i for i in range(1031))
        files['values.jsonl'] = b''.join(b'%d.00\n' % i for i in range(1031))
        files['bad.jsonl'] = files['batch.jsonl'] + b'{}'
        files['отдел/ёж.jsonl'] = b'{"v":null}'
        files['отдел/01.jsonl'] = b'{"v":1.00}\r\n{"v":false}'
        files['want.merge'] = b'1.00\nfalse\nnull\n'
        files['records.jsonl'] = (ROOT / 'examples/metrics/records.jsonl').read_bytes()
        files['sample.wav'] = struct.pack('<4sI8sIHHIIHH4sI', b'RIFF', 40, b'WAVEfmt ', 16, 1, 2,
                                          48000, 192000, 4, 16, b'data', 4) + b'\0\xff\x90\x80'
        files['want.wav'] = b'channels=2 rate=48000 bits=16 frames=1\n'
        files['events'] = (ROOT / 'examples/ledger/events.jsonl').read_bytes()
        files['want.ledger'] = (ROOT / 'examples/ledger/expected.jsonl').read_bytes()
        files['pulse'] = struct.pack('<hhh', 12, -32768, 32767)
        files['want.pcm'] = b'32768\n'
        files['want.jsonl'] = (b'{"group":"east","count":1,"min":-2,"max":-2,"mean":-2}\n'
                               b'{"group":"west","count":2,"min":8.75,"max":13.25,"mean":11}\n')
        script += '''/csv <input.csv >actual || fail stdin
/bin/busybox cmp actual want.csv || fail totals
/csv input.csv >actual || fail file
/bin/busybox cmp actual want.csv || fail file-output
/csv bad.csv >actual 2>err
[ $? -eq 1 ] && [ ! -s actual ] || fail csv-error
/bin/busybox cmp err want.error || fail csv-record-number
echo 'PASS csv_totals stdin+file, distinct CRLF/LF keys and late failure'
/bin/busybox mkdir converted || fail mkdir-converted
/convert input.csv converted/data.jsonl || fail convert
/convert - converted/data.jsonl <bad.csv 2>err
[ $? -eq 1 ] || fail convert-error
/bin/busybox cmp err want.error || fail convert-record-number
/merge converted groups.ndjson /group || fail convert-merge
/bin/busybox cmp groups.ndjson want.groups || fail convert-groups
echo 'PASS csv_to_jsonl to jsonl_dir after a rejected replacement'
/tail 3 <records >actual || fail tail
/bin/busybox cmp actual last || fail last-lines
echo 'PASS tail_lines 25003 records exact-output'
/json /a~1b/1 <records.json >actual || fail json
/bin/busybox cmp actual want.json || fail json-output
/json /a~1b/01 <records.json >actual 2>err
[ $? -eq 1 ] && [ ! -s actual ] || fail json-error
echo 'PASS json_get pointer+Unicode+invalid-index exact-output'
/jsonl 3 /v <batch.jsonl >actual || fail jsonl
/bin/busybox cmp actual values.jsonl || fail jsonl-order
echo 'PASS jsonl_get 1031 records, parallel order and numeric spelling'
/snapshot batch.jsonl batch.jsonl /v || fail replace-in-place
/bin/busybox cmp batch.jsonl values.jsonl || fail snapshot-bytes
/snapshot bad.jsonl batch.jsonl /v 2>err
[ $? -eq 1 ] && /bin/busybox grep -q 'line 1032: pointer' err || fail late-error
/bin/busybox cmp batch.jsonl values.jsonl || fail snapshot-lost
echo 'PASS jsonl_file in-place replacement and failed publication'
/bin/busybox ln -s missing отдел/link.jsonl || fail link
/bin/busybox mkfifo отдел/pipe.jsonl || fail pipe
/merge отдел отдел/out.ndjson /v || fail merge
/bin/busybox cmp отдел/out.ndjson want.merge || fail merge-bytes
SAKUST_JSONL_INPUT=/отдел SAKUST_JSONL_OUTPUT=/scheduled.ndjson SAKUST_JSONL_POINTER=/v /merge --env || fail env-merge
/bin/busybox cmp scheduled.ndjson want.merge || fail env-merge-bytes
echo 'PASS jsonl_dir --env matches positional arguments'
echo '{}' >>отдел/ёж.jsonl
/merge отдел отдел/out.ndjson /v 2>err
[ $? -eq 1 ] && /bin/busybox grep -q 'ёж.jsonl' err || fail merge-error
/bin/busybox cmp отдел/out.ndjson want.merge || fail merge-lost
echo 'PASS jsonl_dir UTF-8 order, dangling link, FIFO and late failure'
/metrics <records.jsonl >actual || fail metrics
/bin/busybox cmp actual want.jsonl || fail statistics
echo 'PASS metrics local-package+sort+Float exact-output'
/wav sample.wav >actual || fail wav-file
/bin/busybox cmp actual want.wav || fail wav-out
/wav <sample.wav >actual || fail wav-pipe
/bin/busybox cmp actual want.wav || fail wav-stdin
echo 'PASS wav_info Bytes+PCM file+stdin exact-output'
/ledger <events >actual || fail ledger
/bin/busybox cmp actual want.ledger || fail ledger-out
/ledger --output actual 3 <events || fail ledger-file
/ledger --output actual 2 <events 2>err
[ $? -eq 1 ] && /bin/busybox cmp actual want.ledger || fail ledger-file-lost
echo 'PASS ledger replay exact-output'
/pcm <pulse >actual || fail pcm
/bin/busybox cmp actual want.pcm || fail pcm-out
echo 'PASS C11 adapter int16 minimum exact-output'
/clock >actual || fail clock
echo 'PASS UTC before epoch, wall clock round trip, deadline and worker delays'
/propagation >actual || fail propagation
/bin/busybox cmp actual want.propagation || fail propagation-out
echo 'PASS Result and Option propagation in parallel workers and indexed records'
/bin/busybox ip link set lo up || fail loopback
/bin/busybox mkfifo ready || fail fifo
/serve sample.wav 0 >ready &
server=$!
read -r url <ready || fail server-start
/bin/busybox wget -T 10 -q -O actual "$url/file" || fail server-get
wait "$server" || fail server-exit
/bin/busybox cmp actual sample.wav || fail server-body
echo 'PASS serve_file HTTP via guest loopback exact-output'
/api 0 2 2 >ready &
server=$!
read -r url <ready || fail api-start
/bin/busybox wget -T 10 -q -O health "$url/health" &
health=$!
/bin/busybox wget -T 10 -q -O node --post-file=records.json "$url/select?path=/a~1b/1/n" || fail api-select
wait "$health" || fail api-health
wait "$server" || fail api-exit
/bin/busybox cmp health want.health || fail api-health-body
/bin/busybox cmp node want.node || fail api-node-body
echo 'PASS json_api two workers GET + POST, JSON Pointer and numeric spelling'
'''
    files['init'] = (script + 'echo SAKUST_DONE\n/bin/busybox reboot -f\n').encode()
    ramdisk = work / 'initramfs.gz'
    ramdisk.write_bytes(initrd(files, tar if options.native_gcc else None))
    console = 'ttyAMA0' if arm else 'ttyS0'
    cmd = [qemu, '-machine', 'virt' if arm else 'pc', '-cpu', 'max', '-accel', 'tcg',
           '-m', '1536M' if options.native_gcc else '512M', '-nodefaults', '-no-reboot', '-display', 'none', '-serial', 'stdio',
           '-nic', 'none', '-kernel', kernel, '-initrd', ramdisk, '-append',
           f'console={console} quiet panic=1 rdinit=/init']
    if options.qemu and (options.qemu / 'share').is_dir():
        cmd.extend(['-L', options.qemu / 'share'])
    try:
        # The native guest compiles every example using a single emulated CPU.
        result = subprocess.run(cmd, capture_output=True, timeout=900 if options.native_gcc else 120)
    except subprocess.TimeoutExpired as error:
        print((error.stdout or b'').decode(errors='replace').replace('\r', ''), flush=True)
        raise
    log = result.stdout.decode(errors='replace').replace('\r', '')
    print(log, result.stderr.decode(errors='replace'), flush=True)
    if result.returncode or 'SAKUST_DONE\n' not in log or arch not in log or 'FAILED' in log:
        raise RuntimeError(f'{arch} guest failed (QEMU exit {result.returncode})')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('assets', type=Path, help='directory of pinned Alpine kernels and minirootfs archives')
    parser.add_argument('--qemu', type=Path, help='QEMU directory (default: PATH)')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--words', type=Path, help='test existing words-x64 and words-arm64 binaries only')
    mode.add_argument('--native-gcc', action='store_true', help='compile from source in x86_64 using assets/native/x86_64')
    parser.add_argument('--arch', choices=KERNELS)
    args = parser.parse_args()
    if args.native_gcc:
        if args.arch == 'aarch64':
            parser.error('--native-gcc requires x86_64')
        args.arch = 'x86_64'
    for architecture in ([args.arch] if args.arch else KERNELS):
        with tempfile.TemporaryDirectory(prefix='sakust-linux-') as temp:
            check(args, architecture, Path(temp))
