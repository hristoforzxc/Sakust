"""Measure session churn and compare every byte of an ordered connection snapshot."""

from hashlib import sha256
from pathlib import Path
from struct import Struct
import subprocess

import byte_stream
from history_scan import ROOT, emitted
from process_sample import sample


SAK = ROOT / 'examples/presence.sak'
RUST = ROOT / 'benchmarks/presence/scan.rs'
CPP = RUST.with_suffix('.cpp')
EVENT, HEADER, ROW = Struct('<II'), Struct('<IIII'), Struct('<IQ')
RESET = (0, 0xffffffff)
CASES = ('rolling', 'scattered', 'reconnect', 'updates')
REQUIRED = ('Sakust', 'Rust release', 'Rust checked', 'C++17')
LIMIT = 16384


def events(count, case):
    """Use exactly the same connection and expiry pattern for both ID layouts."""
    if case not in CASES:
        raise ValueError(case)
    state = 0x7f1795b1
    for i in range(count):
        state = (state * 1664525 + 1013904223) & 0xffffffff
        amount = 1 + (state & 0xffff)
        if case in ('rolling', 'scattered'):
            if i < 8192:
                client = i
            elif i % 2:
                client = 8192 + (i - 8192) // 2
            else:
                client = (i - 8192) // 2
                amount = 0
            if case == 'scattered':
                # A permutation of 32-bit IDs, including in the low bits.
                client = (client * 2654435761 + 17062391) & 0xffffffff
                client ^= client >> 16
            yield client, amount
        else:
            # Reconnect mixes duplicate disconnects, new keys, updates and
            # service restarts. Updates keeps most sessions alive throughout.
            if case == 'reconnect' and i % 233333 == 233332:
                yield RESET
                continue
            client = (state >> 18) * 251953907 & 0xffffffff
            mask = 3 if case == 'reconnect' else 255
            yield client, 0 if (state >> 8) & mask == 0 else amount


def generate(path, count, case):
    raw = bytearray(count * EVENT.size)
    for i, (k, n) in enumerate(events(count, case)):
        EVENT.pack_into(raw, i * EVENT.size, k, n)
    path.write_bytes(raw)
    return raw, sha256(raw).hexdigest()


def oracle(raw, signature, key):
    if key not in CASES or len(raw) % 8:
        raise ValueError('invalid event log')
    sessions = {}
    removed = resets = peak = 0
    for k, amount in EVENT.iter_unpack(raw):
        if (k, amount) == RESET:
            sessions.clear()
            resets += 1
        elif amount == 0:
            removed += sessions.pop(k, None) is not None
        elif amount <= 1048576:
            sessions[k] = sessions.get(k, 0) + amount
            if len(sessions) > peak:
                peak = len(sessions)
                if peak > LIMIT:
                    raise ValueError('too many sessions')
        else:
            raise ValueError('invalid amount')
    count = len(raw) // 8
    output = HEADER.pack(count, removed, resets, len(sessions))
    output += b''.join(ROW.pack(k, n) for k, n in sessions.items())
    return (dict(rows=count, bytes=len(raw), sha256=signature, peak_sessions=peak, active=len(sessions),
                 removed=removed, resets=resets, output_bytes=len(output), output_sha256=sha256(output).hexdigest()), output)


def check_inputs(commands, folder):
    path = folder / 'edge.bin'
    maximum = (0xffffffff, 1048576)
    tests = [[], [maximum, (0, 1), maximum], [(5, 1), (5, 0), (5, 0), (6, 4), (5, 7)],
             [maximum, RESET, RESET, (0, 11), maximum, (0, 0), (0, 2)], [maximum] * 8193,
             [(i, 7) for i in range(LIMIT)], list(events(65543, 'reconnect'))]
    for stream in tests:
        raw = b''.join(EVENT.pack(*event) for event in stream)
        path.write_bytes(raw)
        _, expected = oracle(raw, sha256(raw).hexdigest(), CASES[0])
        for name, exe in commands.items():
            sample([exe, path], expected)
            if path.read_bytes() != raw:
                raise ValueError((name, 'input changed'))
    missing = folder / 'missing.bin'
    for raw in (b'?', b'\0' * 65543, EVENT.pack(1, 1048577), EVENT.pack(1, RESET[1]),
                b''.join(EVENT.pack(i, 1) for i in range(LIMIT + 1))):
        path.write_bytes(raw)
        for name, exe in commands.items():
            run = subprocess.run([exe, path], capture_output=True, timeout=15)
            if (run.returncode, run.stdout) != (1, b'') or path.read_bytes() != raw:
                raise ValueError((name, 'invalid input accepted', len(raw)))
    for args, code in [([], 2), ([path, 'extra'], 2), ([missing], 1)]:
        for name, exe in commands.items():
            run = subprocess.run([exe, *args], capture_output=True, timeout=15)
            if (run.returncode, run.stdout) != (code, b'') or missing.exists():
                raise ValueError((name, 'wrong argument handling'))


def units(folder, baseline):
    path = folder / 'generated.c'
    emitted(ROOT, path, SAK)
    code = path.read_text('ascii')
    return {'Sakust': code, 'Sakust clang': code}


def check_heap(name, key, info, heap):
    # Measure live bytes separately from cumulative reallocations. The session
    # pool is bounded even when a log cycles through millions of distinct IDs.
    if not (heap['peak_bytes'] >= info['output_bytes'] and heap['peak_bytes'] < 4 * 1024 * 1024 and
            heap['calls'] < 128 and heap['requested_bytes'] < 8 * 1024 * 1024):
        raise ValueError((name, key, 'unexpected session storage'))


def suite():
    return byte_stream.StreamSuite(
        schema='presence/1', sources=(SAK, RUST, CPP, Path(__file__).resolve()),
        required=REQUIRED, wide=(), previous=None, previous_c=None, previous_meter=None,
        cases=CASES, rust=RUST, cpp=CPP, units=units, generate=generate, oracle=oracle,
        arguments=lambda key, info: (), check_inputs=check_inputs, check_heap=check_heap,
        per_case=True, unit='events', default_rows=1048579, max_bytes=4194304)


if __name__ == '__main__':
    byte_stream.main(suite(), __doc__)
