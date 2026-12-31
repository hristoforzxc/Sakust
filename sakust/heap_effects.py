"""Identify where repeated execution can introduce new managed objects."""

from . import ast
from .stdlib import NATIVE_MODULES


ALLOCATING_BUILTINS = frozenset({
    'read_text', 'try_read_text', 'read_stdin', 'try_read_stdin', 'try_read_line', 'try_read_line_limit',
    'join', 'split', 'words', 'lines', 'replace', 'str', 'utf8_char', 'copy_text', 'float_text',
    'bytes_from', 'byte_array', 'take_bytes', 'copy_bytes', 'read_bytes', 'try_read_bytes',
    'read_stdin_bytes', 'try_read_stdin_bytes', 'try_read_chunk', 'array_filled',
    'parallel_map', 'parallel_serve', 'parallel_accept', 'task_start',
})


# These calls operate on scalars and existing buffers without allocating managed objects.
NONALLOCATING_NATIVE = frozenset({
    *((('std', 'bits'), name) for name in (
        'and', 'or', 'xor', 'not', 'shl', 'shr', 'sar', 'rotl', 'rotr', 'popcount',
        'leading_zeros', 'trailing_zeros', 'pack32', 'high32', 'low32',
    )),
    *((('std', 'binary'), prefix + name) for prefix in ('', 'get_', 'put_') for name in (
        'u16le', 'u16be', 'u32le', 'u32be', 'i16le', 'i16be', 'i32le', 'i32be', 'i64le', 'i64be',
    )),
    (('std', 'binary'), 'try_put_frame_be'), (('std', 'binary'), 'try_put_frame_le'),
    *((('std', 'selector'), name) for name in ('create', 'close', 'update', 'remove', 'wait_into')),
    *((('std', 'tcp'), name) for name in (
        'listen', 'stop', 'close', 'shutdown_write', 'no_delay', 'read_into', 'read_exact_into',
        'write', 'write_from', 'writev', 'wait_into',
    )),
    *((('std', 'fs'), name) for name in ('read_into', 'write_from', 'write')),
    (('std', 'json'), 'remember_tree'),
    (('std', 'json_stream'), 'scan'), (('std', 'json_stream'), 'retire'),
    (('std', 'search'), 'byte'), (('std', 'search'), 'find_bytes'),
    (('std', 'scan'), 'integer'), (('std', 'scan'), 'integer_field'),
})


def effects(node, *, repeated=False, elided=frozenset()):
    """Yield None for allocation or a concrete call target for a possible one."""
    # Return expressions execute at most once per call. Count them for the
    # function's roots, but never as a reason to poll on every loop iteration.
    for node in ast.walk(node, skip_returns=repeated):
        if isinstance(node, (ast.ArrayExpr, ast.MapExpr, ast.InterpolatedExpr)):
            yield None
        elif isinstance(node, ast.BinaryExpr) and node.inferred_type in ('String', 'Bytes'):
            yield None
        elif isinstance(node, ast.CallExpr):
            # Only the producer itself disappeared. The traversal still visits
            # its source and all nested arguments and lambda bodies.
            if id(node) in elided:
                continue
            if node.array_callback is not None or node.array_lambda is not None:
                if node.name in ('array_map', 'array_filter'):
                    yield None  # map and filter allocate a fresh array
                # ast.walk visits the body of an inline lambda itself.
                if node.array_callback is not None:
                    yield node.array_callback
            elif node.resolved_name is not None:
                yield node.resolved_module_path, node.resolved_name
            elif node.name in ALLOCATING_BUILTINS:
                yield None


def collecting_functions(signatures, *, elided=frozenset()):
    # Reverse reachability also covers mutually recursive specializations.
    callers = {}
    for key, signature in signatures.items():
        if not signature.declaration.type_parameters:
            if (signature.declaration.body is None and key[0] in NATIVE_MODULES
                    and key not in NONALLOCATING_NATIVE):
                # Runtime calls can return managed arrays, strings and structs.
                callers.setdefault(None, set()).add(key)
            for target in effects(signature.declaration.body, elided=elided):
                callers.setdefault(target, set()).add(key)
    pending = [None]
    found = set()
    while pending:
        for caller in callers.get(pending.pop(), ()):
            if caller not in found:
                pending.append(caller)
                found.add(caller)
    return found
