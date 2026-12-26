"""Shared ranges for integer types whose storage is smaller than Int."""

NARROW = {
    f'{sign}{bits}': (-(1 << (bits - 1)), (1 << (bits - 1)) - 1) if sign == 'I' else (0, (1 << bits) - 1)
    for bits in (8, 16, 32) for sign in ('U', 'I')
}
INTEGERS = frozenset(('Int', *NARROW))
NARROW_C_TYPES = {t: ('u' if t[0] == 'U' else '') + 'int' + t[1:] + '_t' for t in NARROW}
