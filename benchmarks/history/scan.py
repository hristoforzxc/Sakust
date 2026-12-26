"""Streaming Python comparison, bounded lines and strict field validation."""

import sys


LIMIT = 1_048_576


def positive(value):
    digits = value.removeprefix('+')
    if not digits.isascii() or not digits.isdecimal():
        raise ValueError('expected a decimal identifier')
    result = int(digits.lstrip('0') or '0')
    if not 0 < result <= 2**63 - 1:
        raise ValueError('identifier out of range')
    return result


def scan(path, query):
    rows = unread = hits = unread_hits = 0
    last = None
    with open(path, 'rb', buffering=65536) as file:
        while raw := file.readline(LIMIT + 2):
            if raw.endswith(b'\n'):
                raw = raw[:-1].removesuffix(b'\r')
            if len(raw) > LIMIT or b'\0' in raw:
                raise ValueError('invalid line')
            a, b, flag, body = raw.decode().split('\t', 3)
            chat, number = positive(a), positive(b)
            if flag not in ('0', '1'):
                raise ValueError('invalid unread flag')
            rows += 1
            unread += flag == '1'
            if query in body:
                hits += 1
                unread_hits += flag == '1'
                last = chat, number, body
    result = f'{rows}\t{unread}\t{hits}\t{unread_hits}\n'
    if last:
        result += f'{last[0]}\t{last[1]}\t{last[2]}\n'
    sys.stdout.buffer.write(result.encode())


if __name__ == '__main__':
    scan(*sys.argv[1:])
