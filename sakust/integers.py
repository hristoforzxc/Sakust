"""Shared ranges for integer types whose storage is smaller than Int."""

NARROW = {
    f'{sign}{bits}': (-(1 << (bits - 1)), (1 << (bits - 1)) - 1) if sign == 'I' else (0, (1 << bits) - 1)
    for bits in (8, 16, 32) for sign in ('U', 'I')
}
INTEGERS = frozenset(('Int', *NARROW))
