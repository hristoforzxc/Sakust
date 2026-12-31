from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .library import Library

from . import ast
from .array_fusion import additive_range, group_reduction, join_bindings, pipeline
from .byte_fold import byte_fold, byte_loop, byte_test
from .byte_map import (BytePlans, byte_map, filter_band, filter_set, filter_shuffles,
                       filter_translation, normalized_band, product_plan, translation)
from .checker import ARRAY_BUILTIN_NAMES, MAP_BUILTIN_NAMES, CheckedProgram, map_types
from .heap_effects import collecting_functions, effects
from .integer_ranges import proven_operations
from .integers import INTEGERS, NARROW, NARROW_C_TYPES
from .stdlib import NATIVE_MODULES
from .text_loops import concatenation, group_source, growth_index, is_join, text_fold, text_loop, text_mapper


LOOP_UNROLL_FACTOR = 4
RUNTIME = Path(__file__).with_name("runtime")
SCALAR_TYPES = INTEGERS | {'Float', 'Bool'}


@dataclass(frozen=True)
class GroupView:
    """Captured operands of an already validated immutable collection."""

    kind: str
    source: str
    extra: str | None = None
    records: str | None = None

    def measure(self, field: str) -> str:
        if self.records:
            return self.records if field == 'count' else f'{self.source}.length'
        return f'{self.sizes}.{field}'

    @property
    def sizes(self) -> str:
        if self.kind == 'split':
            return f'sk_measure_fields({self.source}, {self.extra})'
        return f'sk_measure_groups({self.source}, {self.iterator})'

    @property
    def iterator(self) -> str:
        return 'sk_next_line' if self.kind == 'lines' else 'sk_next_word'

    def cursor(self, slot: str, item: str) -> tuple[str, str]:
        if self.kind == 'split':
            return (f'sk_field_cursor {slot} = {{0}};',
                    f'sk_next_field({self.source}, {self.extra}, &{slot}, &{item})')
        if self.kind == 'lines':
            return (f'sk_line_cursor {slot} = sk_start_lines({self.source}, false);',
                    f'sk_next_batch_line({self.source}, &{slot}, &{item})')
        return f'size_t {slot} = 0;', f'sk_next_word({self.source}, &{slot}, &{item})'


class CEmitter:
    def __init__(self, checked: CheckedProgram):
        self.checked = checked
        self.sources = {m.module_path: m.source for m in checked.program.modules}
        self.tasks = ('std', 'task') in self.sources
        self.stdin_window = False
        self.lines: list[str] = []
        self.indent = 0
        self.temporary_count = 0
        self.constant_ints: dict[str, int] = {}
        self.structs = checked.struct_layouts
        self.transforms = {key: f'sk_transform_{i}' for i, key in enumerate(checked.parallel_workers)}
        self.handlers = {key: f'sk_handler_{i}' for i, key in enumerate(checked.server_handlers)}
        self.root: str | None = None
        self.deferred: list[tuple[ast.CallExpr, list[str]]] = []
        self.lambda_slots: dict[str, str] = {}
        self.loop_start = 0
        self.loop_depth = 0
        self.unused_roots: dict[str, tuple[str, int]] = {}
        self.struct_traces: dict[str, str] = {}
        self.struct_symbols = {
            name: f"sk_layout_{index}_{decl.name}" if "<" in name else self._struct_symbol(decl)
            for index, (name, decl) in enumerate(self.structs.items())
        }
        # Specialization names contain Sakust types, not C identifiers. Assign one
        # short symbol per checked instance, shared by prototypes, bodies and calls.
        self.specialization_symbols = {
            key: f"sk_inst_{index}_{signature.declaration.specialization_of}"
            for index, (key, signature) in enumerate(checked.signatures.items())
            if signature.declaration.specialization_of is not None
        }

    def _feature_macros(self) -> list[str]:
        # -include puts the FFI header ahead of generated.c. glibc selects
        # clock_gettime and fdopen declarations at the first system include.
        # Even stdlib.h or stdint.h can lock in glibc's feature set. A late
        # definition would enable POSIX file hints without declaring ftello.
        return ['#if !defined(_WIN32) && !defined(_POSIX_C_SOURCE) && !defined(EOF) && !defined(__GLIBC__)',
                '#define _POSIX_C_SOURCE 200809L', '#endif']

    def ffi_header(self) -> str:
        declarations = {}
        for func in self.checked.program.functions:
            if func.body is not None or func.module_path in NATIVE_MODULES:
                continue
            args = []
            for param in func.parameters:
                if param.resolved_type in ('String', 'Bytes'):
                    element = 'char' if param.resolved_type == 'String' else 'uint8_t'
                    args.extend([f'const {element} *', 'size_t'])
                else:
                    args.append(self._c_type(param.resolved_type))
            result = self._c_type(func.resolved_return_type)
            params = ', '.join(args) or 'void'
            declarations[func.name] = f'extern {result} sakust_ffi_{func.name}({params});'
        if not declarations:
            return ''
        return '\n'.join(['#ifndef SAKUST_FFI_H', '#define SAKUST_FFI_H', *self._feature_macros(), '#include <stdbool.h>',
                          '#include <stddef.h>', '#include <stdint.h>', *declarations.values(), '#endif', ''])

    def _plan_arrays(self) -> None:
        # Plan before computing the calling convention. Only allocations that
        # actually remain after fusion need parent roots and collection polls.
        self.intervals = {}
        self.loop_guards = {}
        self.fixed_arrays = {}
        self.proven = set()
        self.pipelines = {}
        self.queries = {}
        self.elided = set()
        calls = []
        signatures = self.checked.signatures.copy()
        for key, signature in self.checked.signatures.items():
            function = signature.declaration
            if function.type_parameters or function.body is None:
                continue
            function = join_bindings(function)
            if function is not signature.declaration:
                signatures[key] = replace(signature, declaration=function)
            storage = self.fixed_arrays[key] = set()
            self.proven.update(proven_operations(function, intervals=self.intervals, array_calls=calls,
                                                 loop_guards=self.loop_guards, fixed_storage=storage))
        self.checked = replace(self.checked, signatures=signatures)
        self.byte_plans = BytePlans(signatures)
        # Select byte queries on the final, joined tree. Reuse the same proof
        # when emitting code and when deciding which calls can collect. A poll
        # inside a query would keep the just-read block alive for another cycle.
        for call in calls:
            if isinstance(call, ast.ForEachStmt):
                self.elided.add(id(call.collection))
                continue
            if id(call) in self.elided:
                continue
            if (not call.module_path and call.resolved_name is None
                    and call.name in ('len', 'array_any', 'array_all')
                    and (query := self.byte_plans.query(call))):
                self.queries[id(call)] = query
                stop = query[0]
            elif plan := pipeline(call, self.proven):
                self.pipelines[id(call)] = plan
                stop = plan.source
                if group_source(stop):
                    self.elided.add(id(stop))
            else:
                continue
            # Preorder lets only the outer consumer claim a producer. Keep
            # the source and all its effects, even for constant answers.
            source = call.arguments[0]
            while source is not stop:
                self.elided.add(id(source))
                source = source.arguments[0]
        self.collectors = collecting_functions(signatures, elided=self.elided)
        self.inline_helpers, self.forwarders = self._inline_helpers(signatures)

    def _inline_helpers(self, signatures):
        # Keep expansions bounded. A single record result in a loop can avoid
        # a hidden ABI return slot. A guard may answer on the caller's stack
        # without ever entering the allocating function on its last path.
        records, guards, looping, indirect = set(), set(), set(), set()
        predicates = set()
        callers, calls = {}, {}
        for key, sig in signatures.items():
            fn = sig.declaration
            if fn.type_parameters or fn.body is None:
                continue
            size = 0
            targets = calls[key] = set()
            for node in ast.walk(fn.body):
                size += 1
                if isinstance(node, (ast.ForStmt, ast.ForEachStmt, ast.WhileStmt)):
                    looping.add(key)
                elif isinstance(node, ast.CallExpr):
                    if node.resolved_name is not None:
                        target = node.resolved_module_path, node.resolved_name
                        callers.setdefault(target, []).append(key)
                        targets.add(target)
                    for callback in (node.array_callback, node.parallel_worker):
                        if callback:
                            indirect.add(callback)
                            targets.add(callback)
            if key in looping or size > 192:
                continue
            # A short, leaf predicate over an indexed record can reuse the
            # enclosing caller's bounds checks and element loads.
            if (fn.resolved_return_type == 'Bool' and key not in self.collectors and not targets
                    and size <= 64 and len(fn.body.statements) == 1
                    and isinstance(fn.body.statements[0], ast.ReturnStmt)
                    and any(isinstance(node, ast.IndexExpr) for node in ast.walk(fn.body))):
                predicates.add(key)
            if fn.resolved_return_type in self.structs and key not in self.collectors:
                records.add(key)
            elif (key in self.collectors and size <= 128
                  and (fn.resolved_return_type in SCALAR_TYPES or fn.resolved_return_type in self.structs)
                  and fn.body.statements and isinstance(last := fn.body.statements[-1], ast.ReturnStmt)
                  and isinstance(tail := last.value, ast.CallExpr) and tail.resolved_name is not None):
                # The only possible allocation must be in the final call. Its
                # own entry poll sees the parent's roots plus the arguments.
                target = tail.resolved_module_path, tail.resolved_name
                allocating = [t for t in effects(fn.body, elided=self.elided) if t is None or t in self.collectors]
                if allocating == [target]:
                    guards.add(key)
        records = {key for key in records - indirect if len(callers.get(key, ())) == 1
                   and callers[key][0] in looping}
        guards = {key for key in guards - indirect if len(callers.get(key, ())) <= 3
                  and any(parent in looping for parent in callers.get(key, ()))}
        forwarders = set()
        for key in guards:
            # No nested forced expansions or recursive edges, including calls
            # through named callbacks and mutually recursive specializations.
            if not calls[key].isdisjoint(records | guards):
                continue
            seen, pending = set(), list(calls[key])
            while pending:
                target = pending.pop()
                if target == key:
                    break
                if target not in seen:
                    seen.add(target)
                    pending.extend(calls.get(target, ()))
            else:
                forwarders.add(key)
        predicates = {key for key in predicates - indirect if 1 <= len(callers.get(key, ())) <= 3}
        return records | forwarders | predicates, forwarders

    def emit(self, *, tests: tuple[ast.FunctionDecl, ...] = (), library: Library | None = None) -> str:
        self._plan_arrays()
        self.unused_roots.clear()
        self.temporary_count = 0
        self.needs_interpolation = False
        self.needs_text_growth = False
        self.needs_text_loop = False
        self.needs_groups = False
        self.needs_byte_fold = False
        self.needs_byte_test = False
        self.needs_byte_class = False
        self.integer_sorts: set[str] = set()
        self.needs_packed_map = False
        self.needs_join_map = False
        self.needs_byte_filter = False
        self.needs_byte_map = False
        self.needs_byte_product = False
        self.byte_tables = {}
        # A native host needs an independent, terminated byte store. Build it
        # once at a direct return site. Other uses keep the usual inline text
        # allocation. The owner remains traceable through defers and calls
        # made to the same function from Sakust.
        self.exported_snapshots: set[int] = set()
        if library and not library.wasm:
            for exp in library.exports:
                if exp.result != 'Bytes' or (exp.receiver and library.retains_views):
                    continue
                for node in ast.walk(exp.signature.declaration.body, skip_returns=True):
                    if isinstance(node, ast.ReturnStmt):
                        value = node.value
                        if exp.fallible and isinstance(value, ast.VariantExpr) and value.name == 'Ok':
                            value = value.payload
                        if isinstance(value, ast.CallExpr) and value.name == 'bytes_from':
                            self.exported_snapshots.add(id(value))
        self.integer_helpers: set[str] = set()
        self.large_literals: dict[bytes, str] = {}
        server = ('std', 'server') in self.sources
        tcp = ('std', 'tcp') in self.sources
        input_calls, output_calls = set(), set()
        file_chunks = False
        self.map_edits = self.map_counters = False
        for sig in self.checked.signatures.values():
            for node in ast.walk(sig.declaration.body):
                if ((isinstance(node, ast.AssignIndexStmt) and node.index.inferred_type in ('Int', 'U32', 'I32')
                     and self._accumulation(node)) or
                        (isinstance(node, ast.UpdateStmt) and self._counter_update(node.value))):
                    self.map_counters = True
                if not isinstance(node, ast.CallExpr):
                    continue
                if node.resolved_module_path == ('std', 'fs') and node.resolved_name in ('read', 'read_into'):
                    file_chunks = True
                if node.module_path or node.resolved_name is not None:
                    continue
                if node.name in ('try_read_line', 'try_read_line_limit', 'try_read_chunk'):
                    input_calls.add(node.name)
                elif node.name in ('print', 'write_stdout_bytes'):
                    output_calls.add(node.name)
                elif node.name == 'map_remove' or (node.name == 'clear' and node.arguments
                                                  and map_types(node.arguments[0].inferred_type or '')):
                    self.map_edits = True
        chunks = 'try_read_chunk' in input_calls
        owns_stdio = library is None and not self.ffi_header()
        self.stdin_window = owns_stdio and bool(input_calls)
        self.stdin_reuse = self.stdin_window and chunks
        # Only serial byte streams can append to the shared record buffer.
        # Tasks can exit the process while the main thread is still writing.
        byte_output = (owns_stdio and not self.checked.threaded and (file_chunks or chunks)
                       and 'write_stdout_bytes' in output_calls)
        line_output = self.stdin_window and not (self.tasks or self.handlers) and 'print' in output_calls
        self.buffer_output = byte_output or line_output
        self.lines = [
            *self._feature_macros(),
            "#define _CRT_SECURE_NO_WARNINGS",
            "#include <stdbool.h>",
            "#include <limits.h>",
            "#include <math.h>",
            "#include <stdarg.h>",
            "#include <stddef.h>",
            "#include <stdint.h>",
            "#include <stdio.h>",
            "#include <stdlib.h>",
            "#include <string.h>",
            "#ifdef _WIN32",
            "#include <fcntl.h>",
            "#include <io.h>",
            *(['#include <winsock2.h>'] if server or tcp else []),
            *(['#include <ws2tcpip.h>'] if tcp else []),
            "#include <windows.h>",
            "#endif",
            "#if defined(_MSC_VER) && !defined(__clang__)",
            "#include <intrin.h>",
            "#define SK_ADD_OVERFLOW(a,b,out) _add_overflow_i64(0,a,b,out)",
            "#define SK_SUB_OVERFLOW(a,b,out) _sub_overflow_i64(0,a,b,out)",
            "#define SK_MUL_OVERFLOW(a,b,out) _mul_overflow_i64(a,b,out)",
            "#else",
            "#define SK_ADD_OVERFLOW __builtin_add_overflow",
            "#define SK_SUB_OVERFLOW __builtin_sub_overflow",
            "#define SK_MUL_OVERFLOW __builtin_mul_overflow",
            "#endif",
            "",
            "static int64_t sk_program_argc = 0;",
            "",
            *(["#define SK_LIBRARY 1"] if library else []),
            *(["#define SK_PARALLEL 1"] if self.checked.threaded else []),
            *(['static unsigned sk_task_count;'] if self.tasks else []),
            *(['#define SK_TCP_WINDOWS 1'] if tcp else []),
            *(['#define SK_TCP_SELECTOR 1'] if ('std', 'selector') in self.sources else []),
            *(['#define SK_MAP_EDITS 1'] if self.map_edits else []),
            *(['#define SK_MAP_COUNTERS 1'] if self.map_counters or self.map_edits else []),
            *(['#define SK_FS_WINDOWS 1'] if ('std', 'fs') in self.sources else []),
            *(['#define SK_JSON_STREAM 1'] if ('std', 'json_stream') in self.sources else []),
            *(['#define SK_STDIN_REUSE 1'] if self.stdin_reuse else []),
            (RUNTIME / "heap.h").read_text(encoding="ascii"),
            *(['#define SK_BYTE_OUTPUT 1'] if byte_output else []),
            *([(RUNTIME / 'output.h').read_text(encoding='ascii')] if self.buffer_output else []),
            '#ifndef SK_FILE_OUTPUT',
            '#define sk_drain_output() true',
            '#define sk_sync_output() true',
            '#endif',
            *([library.header(types_only=True), (RUNTIME / 'library.h').read_text(encoding='ascii')] if library else [
                "static void sk_runtime_exit(void) {",
                "#ifdef SK_PARALLEL",
                "    // Global shutdown handlers must never race another worker.",
                "    if (sk_in_worker) { fflush(stderr); _Exit(70); }",
                *(['    if (sk_task_count) { fflush(stderr); _Exit(70); }'] if self.tasks else []),
                "#endif",
                "    exit(70);",
                "}",
                "",
                "static void sk_runtime_error(const char *message) {",
                '    (void)sk_sync_output();',
                '    fprintf(stderr, "Sakust runtime error: %s\\n", message);',
                "    sk_runtime_exit();",
                "}",
                "",
            ]),
            "SK_INLINE int64_t sk_add(int64_t left, int64_t right) {",
            "    int64_t result;",
            "    if (SK_ADD_OVERFLOW(left, right, &result)) {",
            '        sk_runtime_error("Int addition overflow");',
            "    }",
            "    return result;",
            "}",
            "",
            "static int64_t sk_neg(int64_t value) {",
            "    if (value == INT64_MIN) {",
            '        sk_runtime_error("Int negation overflow");',
            "    }",
            "    return -value;",
            "}",
            "",
            "SK_INLINE int64_t sk_sub(int64_t left, int64_t right) {",
            "    int64_t result;",
            "    if (SK_SUB_OVERFLOW(left, right, &result)) {",
            '        sk_runtime_error("Int subtraction overflow");',
            "    }",
            "    return result;",
            "}",
            "",
            "static int64_t sk_mul(int64_t left, int64_t right) {",
            "    int64_t result;",
            "    if (SK_MUL_OVERFLOW(left, right, &result)) {",
            '        sk_runtime_error("Int multiplication overflow");',
            "    }",
            "    return result;",
            "}",
            "",
            "static int64_t sk_div(int64_t left, int64_t right) {",
            "    if (right == 0) {",
            '        sk_runtime_error("division by zero");',
            "    }",
            "    if (left == INT64_MIN && right == -1) {",
            '        sk_runtime_error("Int division overflow");',
            "    }",
            "    return left / right;",
            "}",
            "",
            "static int64_t sk_rem(int64_t left, int64_t right) {",
            "    if (right == 0) {",
            '        sk_runtime_error("division by zero");',
            "    }",
            "    if (left == INT64_MIN && right == -1) {",
            "        return 0;",
            "    }",
            "    return left % right;",
            "}",
            "",
            "static void sk_print_int(int64_t value) {",
            '    if (!sk_drain_output()) sk_runtime_error("could not write standard output");',
            '    printf("%lld\\n", (long long)value);',
            "}",
            "",
            "static void sk_print_float(double value) {",
            '    if (!sk_drain_output()) sk_runtime_error("could not write standard output");',
            '    printf("%.15g\\n", value);',
            "}",
            "",
            "static void sk_print_bool(bool value) {",
            '    if (!sk_drain_output()) sk_runtime_error("could not write standard output");',
            '    printf("%s\\n", value ? "true" : "false");',
            "}",
            "",
            (RUNTIME / "array.h").read_text(encoding="ascii"),
            (RUNTIME / "text.h").read_text(encoding="ascii"),
            (RUNTIME / "map.h").read_text(encoding="ascii"),
            (RUNTIME / "collect.h").read_text(encoding="ascii"),
            "static sk_string *sk_program_argv = NULL;",
            "",
            "static int64_t sk_arg_count(void) {",
            "    return sk_program_argc;",
            "}",
            "",
            "static sk_string sk_arg_at(int64_t index) {",
            "    if (index < 0 || index >= sk_program_argc) {",
            '        sk_runtime_error("command-line argument index out of bounds");',
            "    }",
            "    return sk_program_argv[(size_t)index];",
            "}",
            "",
            "#ifdef _WIN32",
            "static sk_string sk_utf8_from_wide(const wchar_t *value) {",
            "    int length = WideCharToMultiByte(CP_UTF8, WC_ERR_INVALID_CHARS, value, -1, NULL, 0, NULL, NULL);",
            "    if (length == 0) {",
            '        sk_runtime_error("command-line argument is not valid UTF-16");',
            "    }",
            "    char *converted = (char *)malloc((size_t)length);",
            "    if (converted == NULL) {",
            '        sk_runtime_error("out of memory");',
            "    }",
            "    if (WideCharToMultiByte(CP_UTF8, WC_ERR_INVALID_CHARS, value, -1, converted, length, NULL, NULL) == 0) {",
            "        free(converted);",
            '        sk_runtime_error("could not convert command-line argument to UTF-8");',
            "    }",
            "    return sk_view(converted, (size_t)length - 1);",
            "}",
            "",
            "static wchar_t *sk_wide_from_utf8(sk_string value) {",
            "    if (!value.length || value.length > INT_MAX) return NULL;",
            "    int length = MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, value.data, (int)value.length, NULL, 0);",
            "    if (length == 0) return NULL;",
            "    wchar_t *converted = (wchar_t *)malloc(((size_t)length + 1) * sizeof(*converted));",
            "    if (converted == NULL) {",
            '        sk_runtime_error("out of memory");',
            "    }",
            "    if (MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, value.data, (int)value.length, converted, length) == 0) {",
            "        free(converted);",
            '        sk_runtime_error("could not convert file path to UTF-16");',
            "    }",
            "    converted[length] = 0;",
            "    return converted;",
            "}",
            "#endif",
            (RUNTIME / "platform.h").read_text(encoding="ascii"),
            "",
            "static int64_t sk_abs(int64_t value) {",
            "    if (value == INT64_MIN) {",
            '        sk_runtime_error("Int absolute value overflow");',
            "    }",
            "    return value < 0 ? -value : value;",
            "}",
            "",
            "static int64_t sk_min(int64_t left, int64_t right) {",
            "    return left < right ? left : right;",
            "}",
            "",
            "static int64_t sk_max(int64_t left, int64_t right) {",
            "    return left > right ? left : right;",
            "}",
            "",
            "static double sk_sqrt(double value) {",
            "    if (value < 0.0) {",
            '        sk_runtime_error("sqrt domain error");',
            "    }",
            "    return sqrt(value);",
            "}",
            "",
        ]
        self.lines.extend(self._struct_declarations())
        self.lines.extend(self._struct_tracers())
        self.lines.append(f'typedef {self._c_type("LineResult")} sk_line_result;')
        self.lines.append((RUNTIME / "lines.h").read_text(encoding="ascii"))
        if self.stdin_window:
            self.lines.append('#define SK_STDIN_WINDOW 1')
        if chunks:
            self.lines.append('#define SK_STDIN_CHUNKS 1')
        if chunks or self.stdin_window or ('std', 'fs') in self.sources:
            self.lines.append((RUNTIME / "window.h").read_text(encoding="ascii"))
        self.lines.append(f'typedef {self._c_type("IoResult")} sk_io_result_t;')
        self.lines.append(f'typedef {self._c_type("BytesResult")} sk_bytes_result;')
        self.lines.append((RUNTIME / "io.h").read_text(encoding="ascii"))
        self.lines.append(f'typedef {self._c_type("IntResult")} sk_int_result;')
        self.lines.append(f'typedef {self._c_type("FloatResult")} sk_float_result;')
        self.lines.append((RUNTIME / "parse.h").read_text(encoding="ascii"))
        if self.checked.threaded:
            if ('std', 'fs') in self.sources:
                self.lines.append('#define SK_WORKER_FS 1')
            self.lines.append((RUNTIME / 'threads.h').read_text(encoding='ascii'))
        for path in NATIVE_MODULES:
            if path in self.sources:
                self._emit_native_module(path)
        if self.transforms:
            self.lines.append((RUNTIME / 'parallel.h').read_text(encoding='ascii'))
        tcp_handlers = {key for key in self.handlers if self.checked.signatures[key].parameters[0] == 'std.tcp.Connection'}
        if self.handlers:
            self.lines.append((RUNTIME / 'admission.h').read_text(encoding='ascii'))
            if ('std', 'sqlite') in self.sources:
                self.lines.append('#define SK_SERVE_SQLITE 1')
            if tcp_handlers:
                self.lines.append((RUNTIME / 'accept.h').read_text(encoding='ascii'))
            if len(self.handlers) > len(tcp_handlers):
                self.lines.append((RUNTIME / 'serve.h').read_text(encoding='ascii'))
        header = self.ffi_header()
        if header:
            self.lines.append(header)
        runtime_end = len(self.lines)
        functions = [
            signature.declaration
            for signature in self.checked.signatures.values()
            if not signature.declaration.type_parameters
        ]
        for function in functions:
            self.lines.append(self._prototype(function) + ";")
        self.lines.append("")

        for key, wrapper in self.transforms.items():
            signature = self.checked.signatures[key]
            args = 'roots, item' if key in self.collectors else 'item'
            self.lines.extend([
                f'static void {wrapper}(const sk_root *roots, const void *src, void *dst) {{',
                '    (void)roots;',
                f'    {self._c_type(signature.parameters[0])} item;',
                '    memcpy(&item, src, sizeof(item));',
                # parallel_map also runs on the caller. Keep its open sockets
                # outside this callback and close all worker-owned handles.
                *(['    sk_tcp_registry saved = sk_tcp_enter();'] if tcp else []),
                f'    {self._c_type(signature.return_type)} result = {self._function_symbol(*key)}({args});',
                *(['    sk_tcp_leave(saved);'] if tcp else []),
                '    memcpy(dst, &result, sizeof(result));',
                '}', '',
            ])

        for key, wrapper in self.handlers.items():
            signature = self.checked.signatures[key]
            args = ['roots', 'request'] if key in self.collectors else ['request']
            if len(signature.parameters) == 2:
                args.append(f'*(const {self._c_type(signature.parameters[1])} *)context')
            invoke = f"{self._function_symbol(*key)}({', '.join(args)})"
            if key in tcp_handlers:
                self.lines.extend([
                    f'static int64_t {wrapper}(const sk_root *roots, sk_tcp_Connection request, const void *context) {{',
                    '    (void)roots;',
                    '    (void)context;',
                    f'    return {invoke};',
                    '}', '',
                ])
                continue
            self.lines.extend([
                f'static sk_server_Reply {wrapper}(const sk_root *roots, sk_server_Request request, const void *context) {{',
                '    (void)roots;',
                '    (void)context;',
                *([f'    sk_server_Reply result = {invoke};', '    sk_tcp_shutdown();', '    return result;']
                  if tcp else [f'    return {invoke};']),
                '}', '',
            ])

        self.records = None
        if ('std', 'json_record') in self.sources:
            from .json_records import RecordEmitter
            self.records = RecordEmitter(self, functions)
            self.lines.extend(self.records.definitions())

        for function in functions:
            self._emit_function(function)
            self.lines.append("")

        if library:
            self.lines.extend(library.wrappers(self))
        else:
            self._emit_main(tests)
        unused = {index for _, index in self.unused_roots.values()}
        lines = [line for i, line in enumerate(self.lines) if i not in unused]
        if self.large_literals:
            # Use static storage to avoid C literal length limits on MSVC.
            # Append the same trailing zero as a C string and exclude it from len.
            arrays = []
            for data, symbol in self.large_literals.items():
                arrays.append(f'static const unsigned char {symbol}[] = {{')
                for pos in range(0, len(data), 32):
                    arrays.append('    ' + ','.join(map(str, data[pos:pos + 32])) + ',')
                arrays.append('    0};')
            lines[runtime_end:runtime_end] = arrays
        if self.integer_helpers:
            lines[runtime_end:runtime_end] = self._integer_conversions()
        for table, symbol in self.byte_tables.items():
            data = ','.join(map(str, table))
            lines.insert(runtime_end, f'static const uint8_t {symbol}[{len(table)}] = {{{data}}};')
        if self.integer_sorts:
            header = (RUNTIME / 'integer_sort.h').read_text(encoding='ascii')
            for kind in sorted(self.integer_sorts):
                bits = 64 if kind == 'Int' else int(kind[1:])
                bias = '0' if kind.startswith('U') else f'(UINT64_C(1) << {bits - 1})'
                lines.insert(runtime_end, header.replace('SK_SORT_TYPE', self._c_type(kind))
                             .replace('SK_SORT_UNSIGNED', f'uint{bits}_t').replace('SK_SORT_BIAS', bias)
                             .replace('sk_ord_', f'sk_ord_{kind}_'))
        if self.needs_join_map:
            lines.insert(runtime_end, (RUNTIME / 'join_map.h').read_text(encoding='ascii'))
        if self.needs_packed_map:
            lines.insert(runtime_end, (RUNTIME / 'packed_map.h').read_text(encoding='ascii'))
        if self.needs_byte_filter:
            compact = (RUNTIME / 'byte_filter.h').read_text(encoding='ascii')
            lines.insert(runtime_end, compact.replace('/* SK_FILTER_SHUFFLES */', filter_shuffles()))
        if self.needs_byte_fold or self.needs_byte_map or self.needs_byte_filter:
            headers = ['cpu.h']
            if self.needs_byte_map:
                headers.append('byte_map.h')
            if self.needs_byte_product:
                headers.append('byte_product.h')
            if self.needs_byte_fold:
                headers.append('byte_fold.h')
            if self.needs_byte_test:
                headers.append('byte_test.h')
            if self.needs_byte_class:
                headers.append('byte_class.h')
            lines[runtime_end:runtime_end] = [(RUNTIME / name).read_text(encoding='ascii') for name in headers]
        if self.needs_text_loop:
            lines.insert(runtime_end, (RUNTIME / 'text_loop.h').read_text(encoding='ascii'))
        if self.needs_groups:
            lines.insert(runtime_end, (RUNTIME / 'text_groups.h').read_text(encoding='ascii'))
        if self.needs_text_growth:
            lines.insert(runtime_end, (RUNTIME / 'text_growth.h').read_text(encoding='ascii'))
        if self.needs_interpolation:
            lines.insert(runtime_end, (RUNTIME / 'interpolate.h').read_text(encoding='ascii'))
        if self.needs_text_growth:
            lines.insert(0, '#define SK_TEXT_GROWTH 1')
        return "\n".join(lines) + "\n"

    def _emit_main(self, tests: tuple[ast.FunctionDecl, ...]) -> None:
        self.lines.extend(
            [
                "#ifdef _WIN32",
                "int wmain(int argc, wchar_t **argv) {",
                "    _setmode(_fileno(stdout), _O_BINARY);",
                "    _setmode(_fileno(stdin), _O_BINARY);",
                "    _setmode(_fileno(stderr), _O_BINARY);",
                "#else",
                "int main(int argc, char **argv) {",
                "#endif",
                "    sk_program_argc = argc > 0 ? (int64_t)argc - 1 : 0;",
                "    if (sk_program_argc > 0) {",
                "        sk_program_argv = calloc((size_t)sk_program_argc, sizeof(*sk_program_argv));",
                "        if (sk_program_argv == NULL) {",
                '            sk_runtime_error("out of memory");',
                "        }",
                "        for (int64_t index = 0; index < sk_program_argc; ++index) {",
                "#ifdef _WIN32",
                "            sk_program_argv[index] = sk_utf8_from_wide(argv[(size_t)index + 1]);",
                "#else",
                "            const char *arg = argv[(size_t)index + 1];",
                "            size_t length = strlen(arg);",
                "            if (!sk_valid_utf8(arg, length)) sk_runtime_error(\"command-line argument is not valid UTF-8\");",
                "            sk_program_argv[index] = sk_view(arg, length);",
                "#endif",
                "        }",
                "    }",
            ]
        )
        if self.buffer_output:
            self.lines.extend(['#ifdef SK_FILE_OUTPUT', '    sk_output_regular = sk_fs_regular(stdout);', '#endif'])
        if self.stdin_window:
            self.lines.append('    const sk_root sk_input_roots = {' + self._program_roots() +
                              ', &sk_stdin_stream.window, sk_trace_string};')
        if tests:
            # Run one test per process; the harness's selector isn't a program argument.
            self.lines.extend([
                '    if (sk_program_argc != 1) sk_runtime_error("expected test index");',
                '    int64_t selected = sk_parse_int(sk_arg_at(0));',
                '    sk_free_program_arguments();',
                '    sk_program_argv = NULL;',
                '    sk_program_argc = 0;',
                '    switch (selected) {',
            ])
            for index, function in enumerate(tests):
                self.lines.append(f'    case {index}: {self._entry_call(function)}; break;')
            self.lines.extend(['    default: sk_runtime_error("invalid test index");', '    }'])
            result = '0'
        else:
            main = self.checked.signatures[((), "main")]
            main_call = self._entry_call(main.declaration)
            if main.return_type == "Int":
                self.lines.extend([
                    f"    int64_t status = {main_call};",
                    "    if (status < INT_MIN || status > INT_MAX) {",
                    '        sk_runtime_error("main result is outside the process exit-code range");',
                    "    }",
                ])
                result = '(int)status'
            else:
                self.lines.append(f"    {main_call};")
                result = '0'
        if ('std', 'tcp') in self.sources:
            self.lines.append('    sk_tcp_shutdown();')
        if self.transforms:
            self.lines.extend(['#ifndef __wasi__', '    sk_parallel_shutdown();', '#endif'])
        if self.tasks:
            self.lines.append('    sk_task_shutdown();')
        if self.buffer_output:
            self.lines.extend(['#ifdef SK_FILE_OUTPUT',
                               '    if (!sk_sync_output())',
                               '        sk_runtime_error("could not flush standard output");', '#endif'])
        if self.stdin_reuse:
            self.lines.append('    free(sk_stdin_stream.spare);')
        self.lines.extend(['    sk_collect_heap(NULL);', '    sk_free_program_arguments();',
                           f'    return {result};', '}'])

    def _emit_native_module(self, path: tuple[str, ...]) -> None:
        # Let the compiler own layout and tracing. Headers use readable aliases
        # and never encode a module's name mangling or a field's byte offset.
        for name, decl in self.structs.items():
            if decl.module_path != path or '<' in name:
                continue
            alias = f'sk_{path[-1]}_{decl.name}'
            self.lines.append(f'typedef {self._c_type(name)} {alias};')
            self.lines.append(f'#define {alias}_trace {self._tracer(name)}')
            if decl.is_enum:
                for tag, variant in enumerate(decl.fields):
                    self.lines.append(f'enum {{ {alias}_{variant.name} = {tag} }};')
        self.lines.append((RUNTIME / (path[-1] + '.h')).read_text(encoding='ascii'))

    def _program_roots(self) -> str:
        if self.tasks:
            return '&sk_task_roots'
        return '&sk_fs_roots' if ('std', 'fs') in self.sources else 'NULL'

    def _entry_call(self, function: ast.FunctionDecl) -> str:
        key = function.module_path, function.name
        roots = '&sk_input_roots' if self.stdin_window else self._program_roots()
        return f"{self._function_symbol(*key)}({roots if key in self.collectors else ''})"

    def _prototype(self, function: ast.FunctionDecl) -> str:
        parts = [self._parameter(parameter) for parameter in function.parameters]
        if (function.module_path, function.name) in self.collectors:
            parts.insert(0, "const sk_root *sk_parent")
        parameters = ", ".join(parts) or "void"
        native = function.body is None and function.module_path in NATIVE_MODULES
        inline = native or (function.module_path, function.name) in self.inline_helpers
        storage = 'SK_INLINE' if inline else 'static'
        return (
            f"{storage} {self._c_type(function.resolved_return_type)} "
            f"{self._function_symbol(function.module_path, function.name)}({parameters})"
        )

    def _function_symbol(self, module_path: tuple[str, ...], name: str) -> str:
        specialization = self.specialization_symbols.get((module_path, name))
        if specialization is not None:
            return specialization
        components = (*module_path, name)
        encoded = "".join(f"{len(component)}_{component}" for component in components)
        return f"sk_fn_{encoded}"

    def _parameter(self, parameter: ast.Parameter) -> str:
        return f"{self._c_type(parameter.resolved_type)} sk_v_{parameter.name}"

    def _emit_function(self, function: ast.FunctionDecl) -> None:
        self.constant_ints = {}
        self.fixed_storage = self.fixed_arrays.get((function.module_path, function.name), set())
        self.source = self.sources[function.module_path]
        # Runtime diagnostics must survive relocation without embedding the build host's
        # directories. Keep the logical module prefix to disambiguate equal basenames.
        filename = Path(self.source.path).name
        parts = function.module_path
        prefix = parts[:-1] if parts and filename == parts[-1] + '.sak' else parts
        self.source_label = '/'.join((*prefix, filename))
        self._line(self._prototype(function) + " {")
        self.indent += 1
        self.root = None
        if (function.module_path, function.name) in self.collectors:
            # The caller pins the owners of all immutable parameters.
            self.root = "sk_parent"
            if (function.module_path, function.name) not in self.forwarders:
                self._line("sk_gc_poll(sk_parent);")
        if (function.module_path == ('std', 'sort') and function.specialization_of in ('indices', 'sorted', 'sort')
                and (kind := function.parameters[0].resolved_type[6:-1]) in INTEGERS):
            self.integer_sorts.add(kind)
            values = 'sk_v_' + function.parameters[0].name
            operation = function.specialization_of
            self._line('#ifndef SK_SORT_GENERIC')
            if operation == 'indices':
                # The original stable merge remains available for longer arrays.
                self._line(f'if ({values}->length <= UINT32_MAX) return sk_ord_{kind}_run({values}, true, false);')
                self._line('#endif')
            elif operation == 'sorted':
                self._line(f'return sk_ord_{kind}_run({values}, false, true);')
                self._line('#else')
            else:
                self._line(f'(void)sk_ord_{kind}_run({values}, false, false);')
                self._line('#else')
            self.byte_plans.enter(function)
            self._scoped_statements(function.body)
            if operation != 'indices':
                self._line('#endif')
        elif function.module_path == ('std', 'json_stream') and function.specialization_of == 'buffered':
            for line in self.records.array_read(function):
                self._line(line)
        elif function.module_path == ('std', 'json_record') and function.specialization_of:
            for line in self.records.wrapper(function):
                self._line(line)
        elif function.module_path == ('std', 'json_stream') and function.specialization_of == 'window':
            for line in self.records.window(function):
                self._line(line)
        elif function.module_path == ('std', 'task') and function.specialization_of:
            name = function.specialization_of
            token = 'sk_v_job.sk_f_token.sk_f_id'
            if name == 'join':
                result = self._temporary(function.resolved_return_type, '{0}')
                value = result + '.sk_data.sk_f_Ok'
                self._task_result(result, function.resolved_return_type, f'sk_task_join({token}, &{value}, sizeof({value}))')
                self._line(f'return {result};')
            else:
                self._line(f'return sk_task_{name}({token});')
        elif function.body is None and function.module_path in NATIVE_MODULES:
            args = ', '.join('sk_v_' + p.name for p in function.parameters)
            prefix = '' if function.resolved_return_type == 'Unit' else 'return '
            self._line(f'{prefix}sk_{function.module_path[-1]}_{function.name}({args});')
        elif function.body is None:
            # Keep the regular call convention and left-to-right temporaries on
            # the Sakust side. Only the wrapper sees the unmanaged C prototype.
            args = []
            for param in function.parameters:
                local = 'sk_v_' + param.name
                if param.resolved_type in ('String', 'Bytes'):
                    cast = '(const uint8_t *)' if param.resolved_type == 'Bytes' else ''
                    args.extend([cast + local + '.data', local + '.length'])
                else:
                    args.append(local)
            prefix = '' if function.resolved_return_type == 'Unit' else 'return '
            self._line(f"{prefix}sakust_ffi_{function.name}({', '.join(args)});")
        else:
            self.byte_plans.enter(function)
            self._scoped_statements(function.body)
        if function.resolved_return_type == "Unit":
            self._line("return;")
        self.indent -= 1
        self._line("}")

    @staticmethod
    def _pinned_argument(arg: ast.Expr) -> bool:
        # By-value locals and parameters keep their owners pinned across the
        # entire call, including evaluation of later arguments. A view of a
        # view has the same owner. Stop at any indexed load: an alias could
        # overwrite that element, or the GC could move a retained short view.
        while True:
            if isinstance(arg, ast.FieldExpr):
                arg = arg.target
            elif (isinstance(arg, ast.CallExpr) and arg.resolved_name is None and not arg.module_path
                  and arg.name in ('slice', 'encode_utf8') and arg.inferred_type in ('String', 'Bytes')):
                arg = arg.arguments[0]
            else:
                return isinstance(arg, (ast.NameExpr, ast.StringExpr))

    def _capture(self, expression: ast.Expr, *, argument: bool = False) -> str:
        # Keep the producer's arguments alive during evaluation. Only the
        # result is needed across later safe points, possibly in another block.
        outer = self.root
        value = self._emit_expression(expression)
        self.root = outer
        # A direct call takes arguments by value. Materialize even borrowed
        # views in order, so errors and effects precede the next argument.
        # Defers and lambda slots can outlive or replace the original binding.
        pinned = argument and not self.lambda_slots and self._pinned_argument(expression)
        return self._temporary(expression.inferred_type, value, root=not pinned)

    def _emit_statement(self, statement: ast.Stmt) -> None:
        if isinstance(statement, ast.DeferStmt):
            # Retain only the evaluated arguments, not their intermediate roots.
            # Captures are distinct C locals even if an inner block shadows a name.
            call = statement.call
            saved = [self._capture(arg) for arg in self._value_arguments(call)]
            self.deferred.append((call, saved))
            return
        outer = self.root
        if guards := self.loop_guards.get(id(statement)):
            self._guarded_loop(statement, guards)
        else:
            self._emit_statement_body(statement)
        self.root = outer
        if isinstance(statement, ast.VarDeclStmt):
            self._root_slot(statement.resolved_type, f"sk_v_{statement.name}")

    def _guarded_loop(self, statement, guards):
        # A seed near either limit must take the original loop. Testing the
        # seed has no effects. Each path evaluates the source exactly once,
        # with its own roots, captured arguments and loop-local defers.
        checks, operations = [], set()
        for name, low, high, updates in guards:
            if low is not None:
                checks.append(f'sk_v_{name} >= {self._int_literal(low)}')
            if high is not None:
                checks.append(f'sk_v_{name} <= {self._int_literal(high)}')
            operations.update(updates)
        outer = self.root
        self._line('if (' + ' && '.join(checks) + ') {')
        self.indent += 1
        extra = operations - self.proven
        self.proven.update(extra)
        self._emit_statement_body(statement)
        self.proven.difference_update(extra)
        self.root = outer
        self.indent -= 1
        self._line('} else {')
        self.indent += 1
        self._emit_statement_body(statement)
        self.indent -= 1
        self._line('}')

    def _discard(self, expression: ast.Expr, value: str) -> None:
        # An operation such as pop can already have emitted the call and
        # returned a temporary. Explicitly consume unused results in C, even
        # in deferred cleanups. Evaluate inline expressions exactly once.
        self._line(f'{value};' if expression.inferred_type == 'Unit' else f'(void)({value});')

    def _cleanup(self, start: int) -> None:
        # The set of active calls is known at each exit. Do not pop on a jump:
        # a sibling branch may still need the same actions with a different root.
        outer = self.root
        for call, values in reversed(self.deferred[start:]):
            self._discard(call, self._call_with_values(call, values))
        self.root = outer

    def _scoped_statements(self, block: ast.BlockStmt, *, loop: bool = False) -> None:
        outer = self.root
        start = len(self.deferred)
        enclosing_loop = self.loop_start
        if loop:
            self.loop_start = start
            self.loop_depth += 1
        for child in block.statements:
            self._emit_statement(child)
        if block.statements and not isinstance(block.statements[-1], (ast.BreakStmt, ast.ContinueStmt, ast.ReturnStmt)):
            self._cleanup(start)
        del self.deferred[start:]
        self.loop_start = enclosing_loop
        if loop:
            self.loop_depth -= 1
        self.root = outer

    def _poll_loop(self, *nodes) -> None:
        if self.root and any(key is None or key in self.collectors
                             for key in effects(nodes, repeated=True, elided=self.elided)):
            self._line(f"sk_gc_poll({self._root_argument()});")

    def _emit_statement_body(self, statement: ast.Stmt) -> None:
        if isinstance(statement, ast.BlockStmt):
            self._emit_block(statement)
            self.constant_ints.clear()
            return

        if isinstance(statement, ast.VarDeclStmt):
            # The initializer still sees the outer binding when a name is shadowed.
            value = self._temporary(statement.resolved_type, self._emit_expression(statement.initializer))
            self._line(f"{self._c_type(statement.resolved_type)} sk_v_{statement.name} = {value};")
            if statement.name in self.fixed_storage:
                # Keep the array handle rooted normally. Only its backing
                # pointer is invariant, never an element or a borrowed view.
                item = self._c_type(statement.resolved_type[6:-1])
                self._line(f'sk_array_check_element_size(sk_v_{statement.name}, sizeof({item}));')
                self._line(f'unsigned char *const sk_storage_{statement.name} = sk_v_{statement.name}->data;')
            constant_value = self._constant_int_expression(statement.initializer)
            if constant_value is None:
                self.constant_ints.pop(statement.name, None)
            else:
                self.constant_ints[statement.name] = constant_value
            return

        if isinstance(statement, ast.AssignStmt):
            keep = growth_index(statement) if self.loop_depth else None
            if keep is not None:
                self.needs_text_growth = self.needs_interpolation = True
                parts, length = self._text_parts(statement.value)
                array = self._part_array(parts)
                value = f"sk_extend_parts({array}, {len(parts)}, {keep}, {length})"
            else:
                value = self._emit_expression(statement.value)
            self._line(f"sk_v_{statement.name} = {value};")
            constant_value = self._constant_int_expression(statement.value)
            if constant_value is None:
                self.constant_ints.pop(statement.name, None)
            else:
                self.constant_ints[statement.name] = constant_value
            return

        if isinstance(statement, ast.AssignIndexStmt):
            if not (statement.is_map and self._emit_map_accumulation(statement)):
                self._emit_store(f"sk_v_{statement.name}", statement.index, statement.value, statement.is_map,
                                 in_bounds=id(statement) in self.proven, name=statement.name)
            self.constant_ints.clear()
            return

        if isinstance(statement, ast.UpdateStmt):
            self._emit_update(statement.value)
            self.constant_ints.clear()
            return

        if isinstance(statement, ast.AssignNestedIndexStmt):
            cell = statement.target
            collection = self._temporary(cell.target.inferred_type, self._emit_expression(cell.target))
            self._emit_store(collection, cell.index, statement.value, map_types(cell.target.inferred_type) is not None)
            self.constant_ints.clear()
            return

        if isinstance(statement, ast.AssignFieldStmt):
            self._emit_field_store(statement.target, statement.value)
            self.constant_ints.clear()
            return

        if isinstance(statement, ast.ReturnStmt):
            result = ''
            if statement.value is not None:
                value = self._emit_expression(statement.value)
                if statement.value.inferred_type == 'Unit':
                    self._line(value + ';')
                else:
                    # Cleanup can mutate arguments or run a collection before return.
                    if self.deferred:
                        value = self._temporary(statement.value.inferred_type, value)
                    result = ' ' + value
            self._cleanup(0)
            self._line(f'return{result};')
            return

        if isinstance(statement, ast.ExprStmt):
            self._discard(statement.expression, self._emit_expression(statement.expression))
            return

        if isinstance(statement, ast.MatchStmt):
            self._emit_match(statement)
            return

        if isinstance(statement, ast.IfStmt):
            self.constant_ints.clear()
            outer = self.root
            condition = self._inline_condition(statement.condition) or self._emit_expression(statement.condition)
            self._line(f"if ({condition}) {{")
            self.root = outer
            self.indent += 1
            self._scoped_statements(statement.then_branch)
            self.indent -= 1
            if statement.else_branch is None:
                self._line("}")
                self.constant_ints.clear()
                return
            self._line("} else {")
            self.constant_ints.clear()
            self.indent += 1
            self._scoped_statements(statement.else_branch)
            self.indent -= 1
            self._line("}")
            self.constant_ints.clear()
            return

        if isinstance(statement, ast.WhileStmt):
            folded_loop = self._fold_constant_loop(statement)
            if folded_loop is not None:
                for name, value in folded_loop:
                    self._line(f"sk_v_{name} = {self._int_literal(value)};")
                    self.constant_ints[name] = value
                return

            self.constant_ints.clear()
            inline_condition = self._inline_condition(statement.condition)
            if inline_condition is not None:
                bulk_condition = self._bulk_loop_condition(statement)
                if bulk_condition is not None:
                    self._line(f"while ({bulk_condition}) {{")
                    self.indent += 1
                    self._emit_loop_body(statement.body, LOOP_UNROLL_FACTOR)
                    self.indent -= 1
                    self._line("}")
                    self._line(f"while ({inline_condition}) {{")
                    self.indent += 1
                    self._emit_loop_body(statement.body, 1)
                    self.indent -= 1
                    self._line("}")
                    self.constant_ints.clear()
                    return
                self._line(f"while ({inline_condition}) {{")
                self.indent += 1
                self._emit_loop_body(statement.body, 1)
                self.indent -= 1
                self._line("}")
                self.constant_ints.clear()
                return
            self._line("while (true) {")
            self.indent += 1
            self._poll_loop(statement.condition)
            outer = self.root
            condition = self._emit_expression(statement.condition)
            self._line(f"if (!({condition})) break;")
            self.root = outer
            self._emit_loop_body(statement.body, 1)
            self.indent -= 1
            self._line("}")
            self.constant_ints.clear()
            return

        if isinstance(statement, ast.ForEachStmt):
            self._emit_for_each(statement)
            return

        if isinstance(statement, ast.ForStmt):
            self.constant_ints.clear()
            outer = self.root
            start = self._temporary("Int", self._emit_expression(statement.start))
            end = self._temporary("Int", self._emit_expression(statement.end))
            self.root = outer
            folded = self._begin_text_loop(statement, start, end)
            self._line(
                f"for (int64_t sk_v_{statement.name} = {start}; "
                f"sk_v_{statement.name} < {end}; "
                # The induction variable is immutable and still below an Int upper bound.
                f"++sk_v_{statement.name}) {{"
            )
            self.indent += 1
            self._poll_loop(statement.body)
            self._emit_block(statement.body, loop=True)
            self.indent -= 1
            self._line("}")
            if folded:
                self._line('#endif')
            self.constant_ints.clear()
            return

        if isinstance(statement, ast.BreakStmt):
            self._cleanup(self.loop_start)
            self._line("break;")
            return

        if isinstance(statement, ast.ContinueStmt):
            self._cleanup(self.loop_start)
            self._line("continue;")
            return

        raise AssertionError(f"unhandled statement: {type(statement).__name__}")

    def _emit_match(self, statement: ast.MatchStmt) -> None:
        # Snapshot the subject once, even if an arm overwrites its source.
        # The snapshot roots its active payload until the arm's cleanup ends.
        value = self._capture(statement.value)
        for i, arm in enumerate(statement.arms):
            self.constant_ints.clear()
            # A C switch would capture a break meant for an enclosing loop.
            # Exhaustiveness makes the final arm unconditional.
            prefix = '} else ' if i else ''
            if i + 1 < len(statement.arms):
                prefix += f'if ({value}.sk_tag == {arm.tag}) '
            self._line(prefix + '{')
            self.indent += 1
            if arm.binding is not None:
                self._line(f'{self._c_type(arm.payload_type)} sk_v_{arm.binding} = {value}.sk_data.sk_f_{arm.name};')
            self._scoped_statements(arm.body)
            self.indent -= 1
        self._line('}')
        self.constant_ints.clear()

    @staticmethod
    def _length_helper(type_name: str) -> str:
        if type_name in ("String", "Bytes"):
            return "sk_len"
        return "sk_map_len" if map_types(type_name) else "sk_array_len"

    def _array_transfer(self, target: str, index: str, value: str | dict[str, str], type_name: str, *,
                        store: bool, in_bounds: bool = False, name: str | None = None) -> None:
        """Use individual checked field copies for small, pointer-free records."""
        layout = self.structs.get(type_name)
        c_type = self._c_type(type_name)
        cached = in_bounds and name in self.fixed_storage
        data = f'sk_storage_{name}' if cached else f'{target}->data'
        if in_bounds and not cached:
            self._line(f"sk_array_check_element_size({target}, sizeof({c_type}));")
        # Load compact records in one copy. When the RHS is a literal, its
        # fields are already in separate locals. Packing them into a struct
        # first would force some C backends to re-read them from the stack.
        if (not layout or layout.is_enum or not 2 <= len(layout.fields) <= 4
                or any(f.resolved_type not in SCALAR_TYPES for f in layout.fields)
                or (isinstance(value, str) and all(f.resolved_type in NARROW for f in layout.fields))):
            if in_bounds:
                slot = f"{data} + (size_t){index} * sizeof({c_type})"
                dest, src = (slot, f"&{value}") if store else (f"&{value}", slot)
                self._line(f"memcpy({dest}, {src}, sizeof({c_type}));")
            elif store:
                self._line(f"sk_array_set({target}, {index}, &{value}, sizeof({value}));")
            else:
                self._line(f"sk_array_get({target}, {index}, &{value}, sizeof({c_type}));")
            return
        # The index and the complete RHS have already been evaluated. They can
        # have effects, including resizing this very array. Take the address
        # here, once, after all effects. Only private fixed arrays qualify
        # for the invariant base address above.
        addr = self._new_temp_name()
        qualifier = '' if store else 'const '
        if not in_bounds:
            self._line(f"sk_array_check_element_size({target}, sizeof({c_type}));")
        offset = f"(size_t){index}" if in_bounds else f"sk_array_index({target}, {index})"
        self._line(f"{qualifier}unsigned char *{addr} = {data} + {offset} * sizeof({c_type});")
        for field in layout.fields:
            member = f'sk_f_{field.name}'
            slot = f'{addr} + offsetof({c_type}, {member})'
            local = value[field.name] if isinstance(value, dict) else f'{value}.{member}'
            dest, src = (slot, '&' + local) if store else ('&' + local, slot)
            self._line(f"memcpy({dest}, {src}, sizeof({local}));")

    @staticmethod
    def _field_path(target: ast.FieldExpr) -> tuple[ast.Expr, str]:
        row = target
        members = []
        while isinstance(row, ast.FieldExpr):
            members.append(f'sk_f_{row.name}')
            row = row.target
        return row, '.'.join(reversed(members))

    def _element_address(self, row: ast.IndexExpr, path: str, owner: str, key: str, *, read: bool) -> str:
        # Resolve the physical address only after every operand has run.
        # A key or RHS can reallocate the table or replace its entire row.
        # The returned expression is consumed immediately, without a call
        # into user code, an allocation, or a collection in between.
        c_type = self._c_type(row.inferred_type)
        member = f" + offsetof({c_type}, {path})" if path else ""
        if map_types(row.target.inferred_type):
            index = f'sk_map_index({owner}, &{key})'
            owner += '->values'
        elif read and id(row) in self.proven:
            index = f'(size_t){key}'
            if isinstance(row.target, ast.NameExpr) and row.target.name in self.fixed_storage:
                return f'sk_storage_{row.target.name} + {index} * sizeof({c_type}){member}'
        else:
            index = f'sk_array_index({owner}, {key})'
        offset = self._new_temp_name()
        self._line(f'sk_array_check_element_size({owner}, sizeof({c_type}));')
        self._line(f'size_t {offset} = {index} * sizeof({c_type}){member};')
        return f'{owner}->data + {offset}'

    def _emit_field_load(self, target: ast.FieldExpr) -> str:
        """Snapshot only the selected member of an indexed record, including managed values."""
        row, path = self._field_path(target)
        if isinstance(row, ast.IndexExpr):
            layout = self.structs[row.inferred_type]
            # A tiny record of packed integers already fits a single load.
            if len(layout.fields) > 2 or any(f.resolved_type not in NARROW for f in layout.fields):
                owner = self._temporary(row.target.inferred_type, self._emit_expression(row.target))
                key = self._temporary(row.index.inferred_type, self._emit_expression(row.index))
                source = self._element_address(row, path, owner, key, read=True)
                item = self._new_temp_name()
                self._line(f'{self._c_type(target.inferred_type)} {item};')
                self._line(f'memcpy(&{item}, {source}, sizeof({item}));')
                self._root_slot(target.inferred_type, item)
                return item
        return f'({self._emit_expression(row)}).{path}'

    @staticmethod
    def _counter_update(operation: ast.BinaryExpr) -> bool:
        row = operation.left
        return (isinstance(row, ast.IndexExpr) and row.inferred_type == 'Int'
                and row.index.inferred_type in ('U32', 'I32', 'Int') and map_types(row.target.inferred_type) is not None
                and operation.operator in ('+', '-') and isinstance(operation.right, (ast.IntExpr, ast.NameExpr)))

    def _emit_update(self, operation: ast.BinaryExpr) -> None:
        """Snapshot the value once, but never retain a row pointer across a call."""
        target = operation.left
        row, path = self._field_path(target) if isinstance(target, ast.FieldExpr) else (target, '')
        kind = target.inferred_type
        if isinstance(row, ast.NameExpr):
            dest = f'{self._emit_expression(row)}.{path}'
            old = self._temporary(kind, dest)
            self._line(f'{dest} = {self._binary_with_left(operation, old)};')
            return
        assert isinstance(row, ast.IndexExpr)
        owner = self._temporary(row.target.inferred_type, self._emit_expression(row.target))
        key = self._temporary(row.index.inferred_type, self._emit_expression(row.index))
        if self._counter_update(operation):
            amount = self._emit_expression(operation.right)
            subtract = 'true' if operation.operator == '-' else 'false'
            wide = 'true' if row.index.inferred_type == 'Int' else 'false'
            self._line(f'sk_map_change({owner}, &{key}, {amount}, {subtract}, {wide});')
            return
        source = self._element_address(row, path, owner, key, read=True)
        old = self._new_temp_name()
        self._line(f'{self._c_type(kind)} {old};')
        self._line(f'memcpy(&{old}, {source}, sizeof({old}));')
        self._root_slot(kind, old)
        item = self._temporary(kind, self._binary_with_left(operation, old))
        # Scalar increments need just one map probe. A call, including one
        # in an index or a lambda, can remove a key, detach a collection or
        # resize either backing array. Revalidate against the saved owner.
        if any(isinstance(node, ast.CallExpr) for node in ast.walk(operation.right)):
            source = self._element_address(row, path, owner, key, read=False)
        self._line(f'memcpy({source}, &{item}, sizeof({item}));')

    def _emit_field_store(self, target: ast.FieldExpr, value: ast.Expr) -> None:
        """Capture the last collection and key, never an address across RHS effects."""
        row, path = self._field_path(target)
        if isinstance(row, ast.NameExpr):
            item = self._temporary(value.inferred_type, self._emit_expression(value))
            self._line(f"{self._emit_expression(target)} = {item};")
            return
        assert isinstance(row, ast.IndexExpr)
        owner = self._temporary(row.target.inferred_type, self._emit_expression(row.target))
        key = self._temporary(row.index.inferred_type, self._emit_expression(row.index))
        item = self._temporary(value.inferred_type, self._emit_expression(value))
        dest = self._element_address(row, path, owner, key, read=False)
        self._line(f'memcpy({dest}, &{item}, sizeof({item}));')

    def _emit_store(self, target: str, index: ast.Expr, value: ast.Expr, is_map: bool, *,
                    in_bounds: bool = False, name: str | None = None) -> None:
        key = self._temporary(index.inferred_type, self._emit_expression(index))
        if (not is_map and isinstance(value, ast.StructExpr) and 2 <= len(value.fields) <= 4
                and all(expr.inferred_type in SCALAR_TYPES for _, expr in value.fields)):
            # Capture in source order, then store in layout order. A later
            # expression may read the old row, resize the array, or fail.
            parts = {name: self._temporary(expr.inferred_type, self._emit_expression(expr))
                     for name, expr in value.fields}
            self._array_transfer(target, key, parts, value.inferred_type, store=True, in_bounds=in_bounds, name=name)
            return
        item = self._temporary(value.inferred_type, self._emit_expression(value))
        if is_map:
            self._line(f"sk_map_set({target}, &{key}, &{item}, sizeof({item}));")
        else:
            self._array_transfer(target, key, item, value.inferred_type, store=True, in_bounds=in_bounds, name=name)

    @staticmethod
    def _accumulation(statement: ast.Stmt) -> tuple[ast.Expr, ast.Expr] | None:
        """Match an update where the lookup cannot move past effects."""
        if not isinstance(statement, ast.AssignIndexStmt) or not statement.is_map:
            return None
        value = statement.value
        if not (isinstance(value, ast.BinaryExpr) and value.operator == "+" and value.inferred_type == "Int"
                and isinstance(value.right, (ast.IntExpr, ast.NameExpr))):
            return None
        read = value.left
        if not (isinstance(read, ast.CallExpr) and not read.module_path and read.name == "get_or"):
            return None
        table, key, fallback = read.arguments
        if not (isinstance(table, ast.NameExpr) and table.name == statement.name
                and isinstance(statement.index, ast.NameExpr) and isinstance(key, ast.NameExpr)
                and key.name == statement.index.name):
            return None
        return fallback, value.right

    def _emit_map_accumulation(self, statement: ast.AssignIndexStmt) -> bool:
        update = self._accumulation(statement)
        if update is None:
            return False
        fallback, delta = update
        # Even a hit must evaluate the default first. A call in delta, on the other
        # hand, may modify or grow the table *after* lookup, so use normal lowering.
        default = self._temporary("Int", self._emit_expression(fallback))
        amount = self._emit_expression(delta)
        key_type = statement.index.inferred_type
        helper = 'sk_map_add64' if key_type == 'Int' else (
            'sk_map_add32' if key_type in ('U32', 'I32') else 'sk_map_add_int')
        self._line(f"{helper}(sk_v_{statement.name}, &sk_v_{statement.index.name}, {default}, {amount});")
        return True

    def _emit_word_updates(self, statement: ast.ForEachStmt, text: str) -> bool:
        # Hash once while finding each token's end. Only stable Int operands can
        # be hoisted: calls in the default can mutate the map on every hit.
        if len(statement.body.statements) != 1:
            return False
        store = statement.body.statements[0]
        update = self._accumulation(store)
        if update is None or store.index.name != statement.name:
            return False
        if not all(isinstance(x, (ast.IntExpr, ast.NameExpr)) for x in update):
            return False
        default, amount = (self._emit_expression(x) for x in update)
        self._line(f"sk_map_add_words(sk_v_{store.name}, {text}, {default}, {amount});")
        return True

    def _capture_group(self, producer, kind: str) -> GroupView:
        # Validate the full layout before the seed, join separator or any
        # callback. The source and delimiter remain rooted across user calls.
        text = self._capture(producer.arguments[0])
        if kind == 'records':
            width = self._capture(producer.arguments[1])
            count = self._temporary('Int', f'sk_binary_count({text}, {width})')
            return GroupView(kind, text, width, count)
        self.needs_groups = True
        if kind == 'split':
            delimiter = self._capture(producer.arguments[1])
            self._line(f'sk_check_separator({delimiter});')
            return GroupView(kind, text, delimiter)
        return GroupView(kind, text)

    def _group_consumer(self, call: ast.CallExpr, *, measure_join=False) -> str | None:
        if not call.arguments or not (kind := group_source(call.arguments[0])):
            return None
        length = not call.module_path and call.resolved_name is None and call.name == 'len'
        if not length and not is_join(call):
            return None
        group = self._capture_group(call.arguments[0], kind)
        if length:
            return group.measure('count')
        self.needs_groups = True
        sep = self._capture(call.arguments[1])
        if kind == 'records':
            helper = 'sk_record_length' if measure_join else 'sk_join_records'
            return f'{helper}({group.source}, {group.records}, {sep})'
        if measure_join:
            return f'sk_group_length({group.sizes}, {sep})'
        if kind == 'split':
            return f'sk_replace({group.source}, {group.extra}, {sep})'
        return f'sk_join_groups({group.source}, {sep}, {group.iterator})'

    def _measure_join(self, call: ast.CallExpr) -> str:
        if grouped := self._group_consumer(call, measure_join=True):
            return grouped
        if mapped := self._mapped_join(call, measure=True):
            return mapped
        items = call.arguments[0]
        if isinstance(items, ast.ArrayExpr) and len(items.elements) <= 16:
            array = self._literal_argument(items)
        else:
            array = self._capture(items)
        # A separator callback may change an existing array. Measure after it.
        sep = self._capture(call.arguments[1])
        return f'sk_join_length({array}, {sep})'

    def _emit_for_each(self, statement: ast.ForEachStmt) -> None:
        self.constant_ints.clear()
        collection = statement.collection
        folded = False
        kind = collection.inferred_type
        pair = map_types(kind)
        indexed = pair is None and statement.value_name is not None
        name = f"sk_v_{statement.value_name if indexed else statement.name}"
        self._line("{")
        self.indent += 1
        if (isinstance(collection, ast.CallExpr) and collection.resolved_module_path == ('std', 'binary')
                and collection.resolved_name == 'records'):
            # The fresh array cannot escape. Root the source across evaluation
            # of the width, then walk only complete views. count * width is
            # exactly len(source), so no product in the loop can overflow.
            data, width = (self._capture(arg) for arg in collection.arguments)
            count = self._temporary('Int', f'sk_binary_count({data}, {width})')
            folded = self._begin_text_loop(statement, '0', count, data, width=width)
            # A validated record is never empty. Keep its width and owner
            # loop-invariant, and advance on continue as well. Captures of
            # the view copy all three fields before the cursor moves.
            self._line(f'sk_string {name} = {{{data}.data, (size_t){width}, {{{data}.owner}}}};')
            self._line(f'for (int64_t sk_i = 0; sk_i < {count}; ++sk_i, {name}.data += (size_t){width}) {{')
            self.indent += 1
            if indexed:
                self._line(f'int64_t sk_v_{statement.name} = sk_i;')
        elif (group := group_source(collection)) in ('lines', 'words', 'split'):
            # A fresh collection of immutable views need not allocate an array.
            self.needs_groups = True
            text = self._capture(collection.arguments[0])
            delimiter = None
            if group == 'split':
                delimiter = self._capture(collection.arguments[1])
                self._line(f'sk_check_separator({delimiter});')
                iterator = 'sk_next_field'
            elif group == 'lines':
                iterator = 'sk_next_line'
            else:
                if not indexed and self._emit_word_updates(statement, text):
                    self.indent -= 1
                    self._line("}")
                    return
                iterator = 'sk_next_word'
            folded = self._begin_text_loop(statement, '0', 'sk_groups.count', text,
                                           iterator=iterator, delimiter=delimiter)
            if group == 'lines':
                self._line(f'sk_line_cursor sk_cursor = sk_start_lines({text}, false);')
                advance = f'sk_next_batch_line({text}, &sk_cursor, &{name})'
            else:
                self._group_cursor(delimiter)
                args = f'{text}, {delimiter}' if delimiter else text
                advance = f'{iterator}({args}, &sk_cursor, &{name})'
            self._line(f"sk_string {name};")
            if indexed:
                # Count yielded views, not bytes. The for step also runs on continue.
                index = f"sk_v_{statement.name}"
                self._line(f"for (int64_t {index} = 0; {advance}; ++{index}) {{")
            else:
                self._line(f"while ({advance}) {{")
            self.indent += 1
        else:
            direct_bytes = id(collection) in self.elided
            if direct_bytes:
                collection = collection.arguments[0]
                kind = 'Bytes'
            source = self._temporary(kind, self._emit_expression(collection))
            if pair and self.map_edits:
                self._line(f'sk_map_cursor sk_cursor = {{0, 0, {source}->issued}};')
                self._line('int64_t sk_i;')
                self._line(f'while (sk_map_next({source}, &sk_cursor, &sk_i)) {{')
            else:
                if pair and self.map_counters and pair[0] in ('Int', 'U32', 'I32') and pair[1] == 'Int':
                    self._line(f'sk_map_observe({source});')
                end = self._temporary("Int", f"{self._length_helper(kind)}({source})")
                start = '0'
                folded = self._begin_text_loop(statement, start, end, source)
                if reduction := byte_loop(statement, self.proven):
                    variable, vector, interval = reduction
                    result = f'sk_v_{variable}'
                    start = self._additive_prefix(result, end, interval)
                    self._emit_byte_fold(source, kind, start, result, vector)
                self._line(f"for (int64_t sk_i = {start}; sk_i < {end}; ++sk_i) {{")
            self.indent += 1
            if indexed:
                self._line(f"int64_t sk_v_{statement.name} = sk_i;")
            if direct_bytes:
                self._line(f"uint8_t {name} = (uint8_t){source}.data[sk_i];")
            elif kind in ("String", "Bytes"):
                self._line(f"int64_t {name} = sk_byte_at({source}, sk_i);")
            else:
                entries = [(name, pair[0], f"{source}->keys")] if pair else [(name, kind[6:-1], source)]
                if pair and statement.value_name is not None:
                    entries.append((f"sk_v_{statement.value_name}", pair[1], f"{source}->values"))
                for variable, item_type, array in entries:
                    self._line(f"{self._c_type(item_type)} {variable};")
                    if id(statement) in self.proven:
                        self._array_transfer(array, 'sk_i', variable, item_type, store=False, in_bounds=True,
                                             name=collection.name)
                    else:
                        self._line(f"sk_array_get({array}, sk_i, &{variable}, sizeof({variable}));")
                    self._root_slot(item_type, variable)
        self._poll_loop(statement.body)
        self._emit_block(statement.body, loop=True)
        self.indent -= 1
        self._line("}")
        if folded:
            self._line('#endif')
        self.indent -= 1
        self._line("}")
        self.constant_ints.clear()

    def _fold_constant_loop(
        self, statement: ast.WhileStmt
    ) -> tuple[tuple[str, int], ...] | None:
        parity_fold = self._fold_constant_parity_loop(statement)
        if parity_fold is not None:
            return parity_fold

        condition = statement.condition
        if not isinstance(condition, ast.BinaryExpr) or condition.operator != "<":
            return None
        if not isinstance(condition.left, ast.NameExpr):
            return None
        if not isinstance(condition.right, ast.IntExpr):
            return None

        body = statement.body.statements
        if len(body) != 2:
            return None
        total_update, index_update = body
        if not isinstance(total_update, ast.AssignStmt) or not isinstance(index_update, ast.AssignStmt):
            return None
        index_name = condition.left.name
        if index_update.name != index_name or total_update.name == index_name:
            return None
        if not self._is_unit_increment(index_update.value, index_name):
            return None

        value = total_update.value
        if not (
            isinstance(value, ast.BinaryExpr)
            and value.operator == "+"
            and isinstance(value.left, ast.NameExpr)
            and value.left.name == total_update.name
            and isinstance(value.right, ast.NameExpr)
            and value.right.name == index_name
        ):
            return None

        initial_index = self.constant_ints.get(index_name)
        initial_total = self.constant_ints.get(total_update.name)
        if initial_index is None or initial_total is None:
            return None
        limit = condition.right.value
        if initial_index < 0 or initial_total < 0:
            return None

        iterations = max(limit - initial_index, 0)
        final_index = initial_index + iterations
        final_total = (
            initial_total
            + iterations * initial_index
            + iterations * (iterations - 1) // 2
        )
        if final_index > 2**63 - 1 or final_total > 2**63 - 1:
            return None
        return ((total_update.name, final_total), (index_name, final_index))

    def _fold_constant_parity_loop(
        self, statement: ast.WhileStmt
    ) -> tuple[tuple[str, int], ...] | None:
        condition = statement.condition
        if not (
            isinstance(condition, ast.BinaryExpr)
            and condition.operator == "<"
            and isinstance(condition.left, ast.NameExpr)
            and isinstance(condition.right, ast.IntExpr)
        ):
            return None
        body = statement.body.statements
        if len(body) != 2 or not isinstance(body[0], ast.IfStmt):
            return None
        branch = body[0]
        index_update = body[1]
        if not isinstance(index_update, ast.AssignStmt):
            return None
        index_name = condition.left.name
        if index_update.name != index_name or not self._is_unit_increment(
            index_update.value, index_name
        ):
            return None
        if not self._is_even_index_condition(branch.condition, index_name):
            return None
        if branch.else_branch is None:
            return None
        if len(branch.then_branch.statements) != 1 or len(branch.else_branch.statements) != 1:
            return None
        even_update = branch.then_branch.statements[0]
        odd_update = branch.else_branch.statements[0]
        if not isinstance(even_update, ast.AssignStmt) or not isinstance(odd_update, ast.AssignStmt):
            return None
        if even_update.name != odd_update.name or even_update.name == index_name:
            return None
        total_name = even_update.name
        if not self._is_accumulation(even_update.value, total_name, index_name, "+"):
            return None
        if not self._is_accumulation(odd_update.value, total_name, index_name, "-"):
            return None

        if self.constant_ints.get(index_name) != 0 or self.constant_ints.get(total_name) != 0:
            return None
        limit = condition.right.value
        if limit < 0:
            return None
        pairs = limit // 2
        final_total = pairs if limit % 2 else -pairs
        return ((total_name, final_total), (index_name, limit))

    @staticmethod
    def _is_even_index_condition(expression: ast.Expr, name: str) -> bool:
        return (
            isinstance(expression, ast.BinaryExpr)
            and expression.operator == "=="
            and isinstance(expression.left, ast.BinaryExpr)
            and expression.left.operator == "%"
            and isinstance(expression.left.left, ast.NameExpr)
            and expression.left.left.name == name
            and isinstance(expression.left.right, ast.IntExpr)
            and expression.left.right.value == 2
            and isinstance(expression.right, ast.IntExpr)
            and expression.right.value == 0
        )

    @staticmethod
    def _is_accumulation(
        expression: ast.Expr, total_name: str, index_name: str, operator: str
    ) -> bool:
        return (
            isinstance(expression, ast.BinaryExpr)
            and expression.operator == operator
            and isinstance(expression.left, ast.NameExpr)
            and expression.left.name == total_name
            and isinstance(expression.right, ast.NameExpr)
            and expression.right.name == index_name
        )

    @staticmethod
    def _is_unit_increment(expression: ast.Expr, name: str) -> bool:
        return (
            isinstance(expression, ast.BinaryExpr)
            and expression.operator == "+"
            and isinstance(expression.left, ast.NameExpr)
            and expression.left.name == name
            and isinstance(expression.right, ast.IntExpr)
            and expression.right.value == 1
        )

    def _constant_int_expression(self, expression: ast.Expr) -> int | None:
        # The closed-form loop folds only prove bounds for 64-bit Int.
        if expression.inferred_type != 'Int':
            return None
        if isinstance(expression, ast.IntExpr):
            return expression.value
        if isinstance(expression, ast.NameExpr):
            return self.constant_ints.get(expression.name)
        if isinstance(expression, ast.UnaryExpr) and expression.operator == "-":
            value = self._constant_int_expression(expression.operand)
            if value is None or value == -(2**63):
                return None
            return -value
        if not isinstance(expression, ast.BinaryExpr):
            return None
        left = self._constant_int_expression(expression.left)
        right = self._constant_int_expression(expression.right)
        if left is None or right is None:
            return None
        if expression.operator == "+":
            value = left + right
        elif expression.operator == "-":
            value = left - right
        elif expression.operator == "*":
            value = left * right
        elif expression.operator == "/":
            if right == 0 or (left == -(2**63) and right == -1):
                return None
            value = self._truncate_division(left, right)
        elif expression.operator == "%":
            if right == 0:
                return None
            value = left - self._truncate_division(left, right) * right
        else:
            return None
        if not -(2**63) <= value <= 2**63 - 1:
            return None
        return value

    @staticmethod
    def _truncate_division(left: int, right: int) -> int:
        quotient = abs(left) // abs(right)
        if (left < 0) != (right < 0):
            return -quotient
        return quotient

    @staticmethod
    def _int_literal(value: int) -> str:
        if value == -(2**63):
            return "(-INT64_C(9223372036854775807) - INT64_C(1))"
        return f"(-INT64_C({-value}))" if value < 0 else f"INT64_C({value})"

    def _emit_loop_body(self, body: ast.BlockStmt, repetitions: int) -> None:
        for _ in range(repetitions):
            self.constant_ints.clear()
            if repetitions > 1:
                self._line("{")
                self.indent += 1
            self._poll_loop(body)
            self._scoped_statements(body, loop=True)
            if repetitions > 1:
                self.indent -= 1
                self._line("}")
        self.constant_ints.clear()

    def _bulk_loop_condition(self, statement: ast.WhileStmt) -> str | None:
        if self._contains_loop_control(statement.body.statements):
            return None
        condition = statement.condition
        if not isinstance(condition, ast.BinaryExpr):
            return None
        if condition.left.inferred_type != 'Int' or condition.operator not in ("<", "<="):
            return None
        if not isinstance(condition.left, ast.NameExpr):
            return None
        if not isinstance(condition.right, ast.IntExpr):
            return None
        if not self._has_single_direct_unit_increment(statement.body, condition.left.name):
            return None

        margin = LOOP_UNROLL_FACTOR if condition.operator == "<" else LOOP_UNROLL_FACTOR - 1
        threshold = condition.right.value - margin
        if threshold < -(2**63):
            return None
        return f"(sk_v_{condition.left.name} <= {self._emit_expression(ast.IntExpr(condition.right.span, threshold))})"

    @staticmethod
    def _contains_loop_control(statements: list[ast.Stmt]) -> bool:
        for statement in statements:
            if isinstance(statement, (ast.BreakStmt, ast.ContinueStmt, ast.MatchStmt)):
                return True
            if isinstance(statement, ast.BlockStmt):
                if CEmitter._contains_loop_control(statement.statements):
                    return True
            elif isinstance(statement, ast.IfStmt):
                if CEmitter._contains_loop_control(statement.then_branch.statements):
                    return True
                if statement.else_branch is not None and CEmitter._contains_loop_control(
                    statement.else_branch.statements
                ):
                    return True
        return False

    @staticmethod
    def _has_single_direct_unit_increment(body: ast.BlockStmt, name: str) -> bool:
        direct_updates = [
            statement
            for statement in body.statements
            if isinstance(statement, ast.AssignStmt) and statement.name == name
        ]
        if len(direct_updates) != 1 or CEmitter._assignment_count(body.statements, name) != 1:
            return False
        value = direct_updates[0].value
        return (
            isinstance(value, ast.BinaryExpr)
            and value.operator == "+"
            and isinstance(value.left, ast.NameExpr)
            and value.left.name == name
            and isinstance(value.right, ast.IntExpr)
            and value.right.value == 1
        )

    @staticmethod
    def _assignment_count(statements: list[ast.Stmt], name: str) -> int:
        count = 0
        for statement in statements:
            if isinstance(statement, ast.AssignStmt):
                count += statement.name == name
            elif isinstance(statement, ast.BlockStmt):
                count += CEmitter._assignment_count(statement.statements, name)
            elif isinstance(statement, ast.MatchStmt):
                count += sum(CEmitter._assignment_count(arm.body.statements, name) for arm in statement.arms)
            elif isinstance(statement, ast.IfStmt):
                count += CEmitter._assignment_count(statement.then_branch.statements, name)
                if statement.else_branch is not None:
                    count += CEmitter._assignment_count(statement.else_branch.statements, name)
            elif isinstance(statement, (ast.WhileStmt, ast.ForStmt, ast.ForEachStmt)):
                count += CEmitter._assignment_count(statement.body.statements, name)
        return count

    def _inline_condition(self, expression: ast.Expr) -> str | None:
        if isinstance(expression, ast.NameExpr):
            return self.lambda_slots.get(expression.name, f"sk_v_{expression.name}")
        if isinstance(expression, ast.IntExpr):
            return self._emit_expression(expression)
        if isinstance(expression, ast.FloatExpr):
            return self._emit_expression(expression)
        if isinstance(expression, ast.BoolExpr):
            return self._emit_expression(expression)
        if isinstance(expression, ast.FieldExpr):
            value = self._inline_condition(expression.target)
            return None if value is None else f"({value}).sk_f_{expression.name}"
        if isinstance(expression, ast.BinaryExpr) and expression.operator in {
            "&&",
            "||",
            "==",
            "!=",
            "<",
            "<=",
            ">",
            ">=",
        }:
            left = self._inline_condition(expression.left)
            right = self._inline_condition(expression.right)
            if left is not None and right is not None:
                if expression.left.inferred_type in ("String", "Bytes"):
                    return self._string_comparison(expression.operator, left, right)
                return f"({left} {expression.operator} {right})"
        return None

    def _emit_block(self, block: ast.BlockStmt, *, loop: bool = False) -> None:
        self._line("{")
        self.indent += 1
        self._scoped_statements(block, loop=loop)
        self.indent -= 1
        self._line("}")

    @staticmethod
    def _string_comparison(operator: str, left: str, right: str) -> str:
        if operator in ("<", "<=", ">", ">="):
            return f"(sk_compare_text({left}, {right}) {operator} 0)"
        return f"{'!' if operator == '!=' else ''}sk_equal({left}, {right})"

    _concatenation = staticmethod(concatenation)

    @staticmethod
    def _formatted_text(node: ast.Expr) -> bool:
        return (isinstance(node, ast.InterpolatedExpr) or CEmitter._concatenation(node)
                or isinstance(node, ast.CallExpr) and node.name == 'str' and not node.module_path
                and node.resolved_name is None)

    def _borrow_text(self, node: ast.Expr) -> str:
        # The enclosing operation consumes the text before leaving this C
        # scope. Never use this for a result, user call, capture or defer.
        if self._formatted_text(node):
            return self._emit_parts(node, printing=False, borrowed=True)
        return self._emit_expression(node)

    def _group_cursor(self, delimiter: str | None) -> None:
        self._line('sk_field_cursor sk_cursor = {0};' if delimiter else 'size_t sk_cursor = 0;')

    def _begin_text_loop(self, statement, start: str, end: str, source: str | None = None,
                         *, iterator: str | None = None, width: str | None = None,
                         delimiter: str | None = None) -> bool:
        plan = text_loop(statement)
        if not plan:
            return False
        self.needs_text_loop = True
        # Keep the ordinary loop available as a differential test control.
        self._line('#if !defined(SK_NO_TEXT_LOOPS) && !defined(SK_NO_TEXT_GROWTH)')
        self._write_layout(plan, 'sk_v_' + plan.target, start, end, source, iterator=iterator,
                           width=width, delimiter=delimiter, loop_body=statement.body)
        self._line('#else')
        return True

    def _write_layout(self, plan, target, start, end, source, *, iterator=None, width=None, delimiter=None,
                      captures=None, loop_body=None, sep=None, measure=False):
        self.needs_text_loop = True
        trimmed = any(isinstance(part, ast.CallExpr) for part in plan.right)
        if trimmed:
            # trim(item) is an immutable slice. Count the retained bytes and
            # items together, then recalculate each slice while writing.
            self._line('size_t sk_trim_bytes = 0;')
            if iterator:
                self._line('sk_group_sizes sk_groups = {0};')
                self._line('{')
                self.indent += 1
                self._line('sk_string sk_part;')
                kind = 'split' if delimiter else 'lines' if iterator == 'sk_next_line' else 'words'
                init, step = GroupView(kind, source, delimiter).cursor('sk_iter', 'sk_part')
                self._line(init)
                self._line(f'while ({step}) {{')
                self.indent += 1
                self._line('sk_groups.bytes += sk_part.length;')
                self._line('++sk_groups.count;')
                self._line('sk_trim_bytes += sk_trim(sk_part).length;')
                self.indent -= 1
                self._line('}')
                self.indent -= 1
                self._line('}')
            else:
                self._line(f'for (int64_t sk_i = 0; sk_i < {end}; ++sk_i) {{')
                self.indent += 1
                self._line(f'sk_string sk_part = ((const sk_string *){source}->data)[sk_i];')
                self._line('sk_trim_bytes = sk_concat_length(sk_trim_bytes, sk_trim(sk_part).length);')
                self.indent -= 1
                self._line('}')
        elif delimiter:
            self._line(f'sk_group_sizes sk_groups = sk_measure_fields({source}, {delimiter});')
        elif iterator:
            self._line(f'sk_group_sizes sk_groups = sk_measure_groups({source}, {iterator});')
        self._line(f'if ({start} < {end}) {{')
        self.indent += 1
        if loop_body is not None:
            self._poll_loop(loop_body)
        self._line(f'uint64_t sk_count = (uint64_t){end} - (uint64_t){start};')
        values = {}
        for part in (*plan.left, *plan.right):
            if isinstance(part, ast.NameExpr) and part.name == plan.index:
                value = 'sk_digit'
            elif isinstance(part, ast.NameExpr) and part.name == plan.item:
                value = 'sk_item'
            elif isinstance(part, ast.CallExpr):
                value = 'sk_trimmed'
            elif captures and isinstance(part, ast.NameExpr):
                value = captures[part.name]
            else:
                value = self._emit_expression(part)
            values[id(part)] = value
        if 'sk_digit' in values.values():
            self._line(f'size_t sk_digits = sk_decimal_range({start}, {end});')
        if 'sk_item' in values.values():
            size = 'sk_groups.bytes' if iterator else f'{source}.length' if width else f'sk_item_bytes({source})'
            self._line(f'size_t sk_items = {size};')
        fields_with_lengths = {'sk_digit': 'sk_digits', 'sk_item': 'sk_items', 'sk_trimmed': 'sk_trim_bytes'}
        varying = {}
        for side, pieces in (('left', plan.left), ('right', plan.right)):
            fields = [values[id(part)] for part in pieces]
            fixed = [f for f in fields if f not in fields_with_lengths]
            stride = f'sk_{side}_width'
            self._line(f'size_t {stride} = 0;')
            for value in fixed:
                self._line(f'{stride} = sk_concat_length({stride}, {value}.length);')
            size = f'sk_{side}_size'
            self._line(f'size_t {size} = sk_text_product(sk_count, {stride});')
            for field, total in fields_with_lengths.items():
                count = fields.count(field)
                if count:
                    self._line(f'{size} = sk_concat_length({size}, sk_text_product({count}, {total}));')
            if len(fixed) < len(fields) or (side == 'right' and sep is not None):
                varying[side] = fields
        if sep is not None:
            self._line(f'sk_right_size = sk_concat_length(sk_right_size, sk_text_product(sk_count - 1, {sep}.length));')
        if measure:
            self._line('sk_check_text_size(sk_right_size);')
            self._line(f'{target} = (int64_t)sk_right_size;')
            self.indent -= 1
            self._line('}')
            return
        self._line('if (sk_left_size || sk_right_size) {')
        self.indent += 1
        self._line(f'size_t sk_total = sk_concat_length(sk_left_size, sk_concat_length({target}.length, sk_right_size));')
        self._line('sk_string sk_built;')
        self._line('char *sk_base = sk_text_destination(&sk_built, sk_total);')
        self._line('char *sk_left = sk_base + sk_left_size;')
        self._line(f'char *sk_right = sk_text_after(sk_left, {target});')
        for side, pieces in (('left', plan.left), ('right', plan.right)):
            if side in varying or not pieces:
                continue
            base = 'sk_base' if side == 'left' else 'sk_right'
            cursor = f'sk_{side}_at'
            self._line(f'char *{cursor} = {base};')
            for part in pieces:
                self._line(f'{cursor} = sk_text_after({cursor}, {values[id(part)]});')
            self._line(f'sk_text_repeat({base}, sk_{side}_width, sk_{side}_size);')
        if varying:
            reads_item = 'sk_item' in values.values() or trimmed
            lines = iterator == 'sk_next_line' and reads_item
            backwards = lines and 'left' in varying and 'right' not in varying
            if lines:
                direction = 'true' if backwards else 'false'
                self._line(f'sk_line_cursor sk_lines_at = sk_start_lines({source}, {direction});')
                if backwards:
                    self._line('sk_left = sk_base;')
            elif iterator and reads_item:
                self._group_cursor(delimiter)
            self._line('for (size_t sk_pos = 0; sk_pos < sk_count; ++sk_pos) {')
            self.indent += 1
            if 'sk_digit' in values.values():
                self._line('sk_number_buffer sk_number;')
                index = f'{end} - 1 - (int64_t)sk_pos' if backwards else f'{start} + (int64_t)sk_pos'
                self._line(f'sk_string sk_digit = sk_format_int(&sk_number, {index});')
            if reads_item:
                if lines:
                    read = 'sk_take_previous_line' if backwards else 'sk_take_line'
                    self._line(f'sk_string sk_item = {read}({source}, &sk_lines_at);')
                elif iterator:
                    self._line('sk_string sk_item;')
                    args = f'{source}, {delimiter}' if delimiter else source
                    self._line(f'if (!{iterator}({args}, &sk_cursor, &sk_item)) sk_runtime_error("invalid iterator");')
                elif width:
                    self._line(f'sk_string sk_item = sk_subview({source}, sk_pos * (size_t){width}, (size_t){width});')
                else:
                    self._line(f'sk_string sk_item = ((const sk_string *){source}->data)[sk_pos];')
            if trimmed:
                self._line('sk_string sk_trimmed = sk_trim(sk_item);')
            if sep is not None:
                self._line(f'if (sk_pos) sk_right = sk_text_after(sk_right, {sep});')
            left = varying.get('left', ())
            if backwards:
                for field in left:
                    self._line(f'sk_left = sk_text_after(sk_left, {field});')
            else:
                for field in reversed(left):
                    self._line(f'sk_left = sk_text_before(sk_left, {field});')
            for field in varying.get('right', ()):
                self._line(f'sk_right = sk_text_after(sk_right, {field});')
            self.indent -= 1
            self._line('}')
        self._line(f'{target} = sk_built;')
        self.indent -= 1
        self._line('}')
        self.indent -= 1
        self._line('}')
    def _render_layout(self, plan, call, source, group, captures, *, initial=None, sep=None, measure=False):
        # Captures use their saved C slots even under a nested shadowing lambda.
        saved = {}
        if fn := call.array_lambda:
            saved = {p.name: v for p, v in zip(fn.captures, captures, strict=True)}
        if measure:
            target = self._temporary('Int', '0')
        else:
            target = self._temporary(call.inferred_type if initial else call.inferred_type[6:-1],
                                     initial or 'SK_LITERAL("")')
        self._line('{')
        self.indent += 1
        if group and not group.records:
            iterator = 'sk_next_field' if group.kind == 'split' else group.iterator
            self._write_layout(plan, target, '0', 'sk_groups.count', source, iterator=iterator,
                               delimiter=group.extra, captures=saved, sep=sep, measure=measure)
        else:
            end = group.records if group else self._temporary('Int', f'sk_array_len({source})')
            self._write_layout(plan, target, '0', end, source, width=group.extra if group else None,
                               captures=saved, sep=sep, measure=measure)
        self.indent -= 1
        self._line('}')
        return target

    def _mapped_join(self, call, *, measure=False):
        plan = text_mapper(call, self.checked.signatures)
        if not plan:
            return None
        mapper, separator = call.arguments
        pipeline = self.pipelines.get(id(mapper))
        if pipeline and pipeline.producers:
            return None
        node = mapper.arguments[0]
        group = self._capture_group(node, kind) if (kind := group_source(node)) else None
        source = group.source if group else self._capture(node)
        captures = [self._capture(x) for x in self._value_arguments(mapper)[1:]]
        sep = self._capture(separator)
        return self._render_layout(plan, mapper, source, group, captures, sep=sep, measure=measure)

    def _text_parts(self, expression: ast.Expr) -> tuple[list[str], str]:
        # Capture the values from left to right. Check each original subtree
        # before evaluating its next sibling, including in a + (b + c).
        parts = []

        def combine(left: str, right: str) -> str:
            length = self._new_temp_name()
            self._line(f"size_t {length} = sk_concat_length({left}, {right});")
            return length

        def collect(node: ast.Expr) -> str:
            if isinstance(node, ast.InterpolatedExpr):
                length = collect(node.parts[0])
                for item in node.parts[1:]:
                    length = combine(length, collect(item))
                return length
            if self._concatenation(node):
                return combine(collect(node.left), collect(node.right))
            if (isinstance(node, ast.CallExpr) and node.name == "str" and not node.module_path
                    and node.resolved_name is None and self._format_kind(node.arguments[0].inferred_type) in ('int', 'float')):
                node = node.arguments[0]
            kind = self._format_kind(node.inferred_type)
            if kind in ('int', 'float'):
                buf = self._new_temp_name()
                self._line(f"sk_number_buffer {buf};")
                value = f"sk_format_{kind}(&{buf}, {self._emit_expression(node)})"
            elif node.inferred_type == 'Bool':
                value = f'sk_str_bool({self._emit_expression(node)})'
            else:
                value = self._emit_expression(node)
            part = self._temporary("String", value)
            parts.append(part)
            return f"{part}.length"

        length = collect(expression)
        return parts, length

    def _compare_parts(self, expression: ast.BinaryExpr) -> str:
        left, a = self._text_parts(expression.left)
        right, b = self._text_parts(expression.right)
        op = expression.operator
        if len(left) == len(right) == 1:
            return self._string_comparison(op, left[0], right[0])
        x = self._part_array(left)
        y = self._part_array(right)
        compare = f'sk_compare_parts({x}, {len(left)}, {y}, {len(right)})'
        if op in ('==', '!='):
            equal = f'({a} == {b} && {compare} == 0)'
            return equal if op == '==' else '!' + equal
        return f'({compare} {op} 0)'

    def _part_array(self, parts: list[str]) -> str:
        array = self._new_temp_name()
        self._line(f"sk_string {array}[] = {{{', '.join(parts)}}};")
        return array

    def _emit_parts(self, expression: ast.Expr, *, printing: bool, borrowed: bool = False) -> str:
        parts, length = self._text_parts(expression)
        if borrowed and len(parts) == 1:
            return parts[0]
        array = self._part_array(parts)
        if printing:
            return f"sk_print_parts({array}, {len(parts)}, {length})"
        self.needs_interpolation = True
        if borrowed:
            scratch = self._new_temp_name()
            self._line(f'sk_local_text {scratch};')
            return f'sk_format_local(&{scratch}, {array}, {len(parts)}, {length})'
        return f"sk_interpolate({array}, {len(parts)}, {length})"

    def _emit_propagation(self, expression: ast.PropagateExpr) -> str:
        # A call, index or nested ? is evaluated once. Keep its active payload
        # alive, but release the producer's argument roots before cleanup.
        value = self._capture(expression.operand)
        self._line(f'if ({value}.sk_tag == {expression.failure_tag}) {{')
        self.indent += 1
        outer = self.root
        # This branch never resumes the enclosing expression. Drop unfinished
        # calls (even a partially captured defer) and retain the caller, every
        # already registered capture and the outgoing value across cleanup.
        if self.root is not None:
            self.root = 'sk_parent'
            for call, saved in self.deferred:
                for arg, slot in zip(self._value_arguments(call), saved, strict=True):
                    self._root_slot(arg.inferred_type, slot)
        # The enclosing function can return a different success type, so its
        # tagged union may have a different size and alignment from the input.
        result = self._temporary(expression.return_type, '{0}')
        self._line(f'{result}.sk_tag = {expression.failure_tag};')
        if expression.failure_type is not None:
            self._line(f'{result}.sk_data.sk_f_Err = {value}.sk_data.sk_f_Err;')
        self._cleanup(0)
        self._line(f'return {result};')
        self.root = outer
        self.indent -= 1
        self._line('}')
        return f'{value}.sk_data.sk_f_{expression.success_name}'

    def _emit_if_expression(self, expression: ast.IfExpr) -> str:
        # Evaluate the condition once. Only use a C conditional when neither
        # arm requires statements or roots and promotions preserve its type.
        condition = self._inline_condition(expression.condition) or self._emit_expression(expression.condition)
        kind = expression.inferred_type
        if kind in SCALAR_TYPES:
            left = self._inline_condition(expression.then_value)
            right = self._inline_condition(expression.else_value)
            if left is not None and right is not None:
                return f'({condition} ? {left} : {right})'
        # The selected value must outlive branch-local temporaries, including
        # across a GC safe point in the next argument of an enclosing call.
        result = self._temporary(kind, '{0}')
        outer = self.root
        self._line(f'if ({condition}) {{')
        for index, branch in enumerate((expression.then_value, expression.else_value)):
            if index:
                self._line('} else {')
            self.indent += 1
            value = self._emit_expression(branch)
            self._line(f'{result} = {value};')
            self.root = outer
            self.indent -= 1
        self._line('}')
        return result

    def _binary_with_left(self, expression: ast.BinaryExpr, left: str) -> str:
        right = self._temporary(expression.right.inferred_type, self._emit_expression(expression.right))
        if id(expression) in self.proven:
            # The proof concerns this operator only. Both checked operands
            # above must still run, even for a multiplication by zero.
            if expression.inferred_type == 'Int':
                return f'({left} {expression.operator} {right})'
            result = f'(int64_t){left} {expression.operator} (int64_t){right}'
            return f'(({self._c_type(expression.inferred_type)})({result}))'
        if expression.inferred_type in NARROW:
            # Widen before the operator, including U16 * U16, which C may
            # promote to signed int. Narrow only after the range check.
            kind = expression.inferred_type
            op = expression.operator
            if op == '*' and kind == 'U32':
                return self._integer_call('mul_u32', f'{left}, {right}')
            if op in ('/', '%'):
                helper = 'sk_div' if op == '/' else 'sk_rem'
                value = f'{helper}({left}, {right})'
            else:
                value = f'(int64_t){left} {op} (int64_t){right}'
            return self._integer_call('to_' + kind.lower(), value)
        if expression.inferred_type == "Int" and expression.operator in ("+", "-", "*", "/", "%"):
            helper = {"+": "sk_add", "-": "sk_sub", "*": "sk_mul", "/": "sk_div", "%": "sk_rem"}
            return f"{helper[expression.operator]}({left}, {right})"
        if expression.left.inferred_type in ("String", "Bytes"):
            if expression.operator == "+":
                return f"sk_concat({left}, {right})"
            return self._string_comparison(expression.operator, left, right)
        return f"({left} {expression.operator} {right})"

    def _emit_expression(self, expression: ast.Expr, *, transient_bytes=False) -> str:
        if isinstance(expression, ast.IfExpr):
            return self._emit_if_expression(expression)
        if isinstance(expression, ast.PropagateExpr):
            return self._emit_propagation(expression)
        if isinstance(expression, ast.IntExpr):
            if expression.value == 2**63:
                return "(-INT64_C(9223372036854775807) - INT64_C(1))"
            return f"INT64_C({expression.value})"
        if isinstance(expression, ast.FloatExpr):
            return repr(expression.value)
        if isinstance(expression, ast.BoolExpr):
            return "true" if expression.value else "false"
        if isinstance(expression, ast.StringExpr):
            if len(expression.value) >= 256:
                data = expression.value.encode('utf-8')
                if len(data) >= 1024:
                    symbol = self.large_literals.setdefault(data, f'sk_literal_bytes_{len(self.large_literals)}')
                    return f'sk_view((const char *){symbol}, sizeof({symbol}) - 1)'
            return f"SK_LITERAL({self._c_string(expression.value)})"
        if isinstance(expression, ast.InterpolatedExpr):
            if len(expression.parts) == 1:
                part = expression.parts[0]
                return f'sk_str_{self._format_kind(part.inferred_type)}({self._emit_expression(part)})'
            return self._emit_parts(expression, printing=False)
        if isinstance(expression, ast.MapExpr):
            key_type, value_type = map_types(expression.inferred_type)
            key_kind = key_type[1:] if key_type in NARROW else key_type.upper()
            make = (f"sk_map_make(SK_KEY_{key_kind}, sizeof({self._c_type(value_type)}), "
                    f"{self._tracer(value_type)})")
            table = self._temporary(expression.inferred_type, make)
            for key, value in expression.entries:
                self._emit_store(table, key, value, True)
            return table
        if isinstance(expression, ast.ArrayExpr):
            array_type = expression.inferred_type
            if array_type is None:
                raise AssertionError("unresolved Array literal reached C generation")
            element_type = array_type[6:-1]
            element_c_type = self._c_type(element_type)
            values = [
                self._temporary(element_type, self._emit_expression(element))
                for element in expression.elements
            ]
            value_addresses = [f"(const void *)&{value}" for value in values]
            arguments = ", ".join(
                [f"sizeof({element_c_type})", self._tracer(element_type), str(len(values)), *value_addresses]
            )
            return f"sk_array_make({arguments})"
        if isinstance(expression, ast.VariantExpr):
            # Finish any allocating code before publishing a tag. There is no
            # safe point between initializing the tag and its union member.
            payload = expression.payload
            if payload is not None:
                data = self._temporary(payload.inferred_type, self._emit_expression(payload))
            value = self._temporary(expression.inferred_type, '{0}')
            self._line(f'{value}.sk_tag = {expression.tag};')
            if payload is not None:
                self._line(f'{value}.sk_data.sk_f_{expression.name} = {data};')
            return value
        if isinstance(expression, ast.StructExpr):
            if expression.inferred_type is None:
                raise AssertionError("unresolved struct literal reached C generation")
            value = self._temporary(expression.inferred_type, "{0}")
            for field_name, field_value in expression.fields:
                field = self._temporary(
                    field_value.inferred_type,
                    self._emit_expression(field_value),
                )
                self._line(f"{value}.sk_f_{field_name} = {field};")
            return value
        if isinstance(expression, ast.NameExpr):
            return self.lambda_slots.get(expression.name, f"sk_v_{expression.name}")
        if isinstance(expression, ast.UnaryExpr):
            if (
                expression.operator == "-"
                and isinstance(expression.operand, ast.IntExpr)
                and expression.operand.value == 2**63
            ):
                return "(-INT64_C(9223372036854775807) - INT64_C(1))"
            operand = self._emit_expression(expression.operand)
            if id(expression) in self.proven:
                return f'(({self._c_type(expression.inferred_type)})(-((int64_t)({operand}))))'
            if expression.operator == '-' and expression.inferred_type in NARROW:
                return self._integer_call('to_' + expression.inferred_type.lower(), f'-((int64_t)({operand}))')
            if expression.operator == "-" and expression.inferred_type == "Int":
                return f"sk_neg({operand})"
            return f"({expression.operator}{operand})"
        if isinstance(expression, ast.BinaryExpr):
            if expression.operator in ("&&", "||"):
                left = self._temporary("Bool", self._emit_expression(expression.left))
                result = self._temporary("Bool", left)
                condition = result if expression.operator == "&&" else f"!{result}"
                self._line(f"if ({condition}) {{")
                self.indent += 1
                outer = self.root
                right = self._emit_expression(expression.right)
                self._line(f"{result} = {right};")
                self.root = outer
                self.indent -= 1
                self._line("}")
                return result

            if self._concatenation(expression) and (self._formatted_text(expression.left)
                                                    or self._formatted_text(expression.right)):
                return self._emit_parts(expression, printing=False)
            if (expression.left.inferred_type in ('String', 'Bytes') and expression.inferred_type == 'Bool'
                    and (self._formatted_text(expression.left) or self._formatted_text(expression.right))):
                return self._compare_parts(expression)
            left = self._temporary(expression.left.inferred_type, self._emit_expression(expression.left))
            return self._binary_with_left(expression, left)
        if isinstance(expression, ast.IndexExpr):
            target = self._temporary(
                expression.target.inferred_type, self._emit_expression(expression.target)
            )
            index = self._temporary(expression.index.inferred_type, self._emit_expression(expression.index))
            value_type = expression.inferred_type
            if value_type is None:
                raise AssertionError("unresolved Array index reached C generation")
            # A successful indexed load writes the whole element. Neither
            # helper polls the collector or returns on a missing element.
            value = self._new_temp_name()
            c_type = self._c_type(value_type)
            self._line(f"{c_type} {value};")
            if map_types(expression.target.inferred_type):
                self._line(f"sk_map_get({target}, &{index}, &{value}, sizeof({c_type}));")
            else:
                self._array_transfer(target, index, value, value_type, store=False,
                                     in_bounds=id(expression) in self.proven,
                                     name=expression.target.name if isinstance(expression.target, ast.NameExpr) else None)
            self._root_slot(value_type, value)
            return value
        if isinstance(expression, ast.FieldExpr):
            return self._emit_field_load(expression)
        if isinstance(expression, ast.CallExpr):
            if not expression.module_path and expression.name in ("print", "str"):
                arg = expression.arguments[0]
                if expression.name == "print" and arg.inferred_type == "String":
                    if isinstance(arg, ast.InterpolatedExpr) or (isinstance(arg, ast.BinaryExpr) and arg.operator == "+"):
                        return self._emit_parts(arg, printing=True)
                    if isinstance(arg, ast.CallExpr) and not arg.module_path and arg.name == "str":
                        arg = arg.arguments[0]
                return f"sk_{expression.name}_{self._format_kind(arg.inferred_type)}({self._emit_expression(arg)})"
            if (not expression.module_path and expression.resolved_name is None and expression.name == 'len'
                    and is_join(expression.arguments[0])):
                return self._measure_join(expression.arguments[0])
            if (not expression.module_path and expression.resolved_name is None
                    and expression.name in ('len', 'array_any', 'array_all')
                    and (answer := self._byte_query(expression))):
                return answer
            if grouped := self._group_consumer(expression):
                return grouped
            if (expression.name == 'join' and not expression.module_path and expression.resolved_name is None
                    and isinstance(expression.arguments[0], ast.ArrayExpr)
                    and 2 <= len(items := expression.arguments[0].elements) <= 16
                    and any(self._json_quote(item) for item in items)):
                return self._emit_json_join(items, expression.arguments[1])
            if is_join(expression):
                if mapped := self._mapped_join(expression):
                    return mapped
                producer = expression.arguments[0]
                if (isinstance(producer, ast.CallExpr) and producer.name == 'array_map'
                        and (producer.array_lambda or producer.array_callback)):
                    plan = self.pipelines.get(id(producer))
                    if plan is None or all(op.name != 'array_filter' for op in plan.producers):
                        parts = self._emit_pipeline(producer, plan, joining=True)
                        separator = self._capture(expression.arguments[1])
                        return self._call_with_values(expression, [parts, separator])
            if (not expression.module_path and expression.resolved_name is None
                    and expression.name in ('len', 'byte_at') and self._formatted_text(expression.arguments[0])):
                parts, length = self._text_parts(expression.arguments[0])
                if expression.name == 'len':
                    return f'((int64_t){length})'
                index = self._capture(expression.arguments[1])
                if len(parts) == 1:
                    return f'sk_byte_at({parts[0]}, {index})'
                return f'sk_parts_byte_at({self._part_array(parts)}, {len(parts)}, {length}, {index})'
            if transfer := self._binary_transfer(expression, transient_bytes):
                return transfer
            if expression.inferred_type == 'Bytes' and (transform := self.byte_plans.transform(expression)):
                return self._emit_byte_transform(*transform, transient_bytes)
            if (expression.name == 'bytes_from' and not expression.module_path
                    and expression.resolved_name is None and isinstance(expression.arguments[0], ast.CallExpr)):
                producer = expression.arguments[0]
                if (producer.name == 'array_filter' and producer.array_lambda
                        and producer.array_lambda.captures
                        and (selected := self._captured_filter(producer, transient_bytes))):
                    return selected
                if (producer.name in ('array_map', 'array_filter')
                        and (producer.array_lambda or producer.array_callback)):
                    # Reserve at most one byte per input element. Grouped
                    # inputs without a fixed count still use the growing array.
                    plan = self.pipelines.get(id(producer))
                    if (plan is None or not group_source(plan.source) or producer.name == 'array_map'
                            and all(op.name != 'array_filter' for op in plan.producers)):
                        return self._emit_pipeline(producer, plan, packed=True)
            if plan := self.pipelines.get(id(expression)):
                return self._emit_pipeline(expression, plan)
            if (expression.resolved_module_path == ('std', 'sqlite')
                    and expression.resolved_name in ('execute', 'compare_next')
                    and isinstance(args := expression.arguments[1], ast.ArrayExpr) and len(args.elements) <= 16
                    and any(self._sqlite_constructor(item) for item in args.elements)):
                return self._sqlite_arguments(expression)
            values = []
            for i, arg in enumerate(self._value_arguments(expression)):
                if (isinstance(arg, ast.ArrayExpr) and len(arg.elements) <= 16
                        and self._borrows_literal(expression, i)):
                    values.append(self._literal_argument(arg))
                    continue
                if expression.resolved_name is not None:
                    values.append(self._capture(arg, argument=True))
                    continue
                immediate = (not expression.module_path and expression.resolved_name is None
                             and expression.name in ('write_stdout_bytes', 'len'))
                value = self._emit_expression(arg, transient_bytes=immediate)
                # Immediate array updates already have a checked, rooted variable.
                if i != 0 or expression.module_path or expression.name not in ('push', 'pop', 'reserve'):
                    value = self._temporary(arg.inferred_type, value)
                values.append(value)
            return self._call_with_values(expression, values)
        raise AssertionError(f"unhandled expression: {type(expression).__name__}")

    def _binary_transfer(self, call: ast.CallExpr, transient: bool) -> str | None:
        # Optimize the resolved standard functions only, with one source
        # argument. Deferred calls keep their ordinary, captured snapshots.
        if len(call.arguments) != 1:
            return None
        source = call.arguments[0]
        byte_array = call.name == 'byte_array' and not call.module_path and call.resolved_name is None
        if not byte_array:
            if call.resolved_module_path != ('std', 'binary'):
                return None
            op, _, kind = call.resolved_name.partition('_')
            if op not in ('decode', 'encode') or kind not in (
                    'i16le', 'i16be', 'u16le', 'u16be', 'i32le', 'i32be', 'u32le', 'u32be', 'i64le', 'i64be'):
                return None
            width = int(kind[1:3]) // 8
            little = 'true' if kind.endswith('le') else 'false'
            if op == 'encode':
                if not transient:
                    return None
                items = self._capture(source)
                self._line(f'sk_gc_poll({self._root_argument()});')
                return f'sk_binary_pack_array({items}, {width}, {little}, true)'
        if not (isinstance(source, ast.CallExpr) and not source.module_path and source.resolved_name is None
                and source.name in ('read_stdin_bytes', 'read_bytes')):
            return None
        if source.name == 'read_bytes':
            path = self._capture(source.arguments[0])
            read = f'sk_read_byte_array({path})'
        else:
            read = 'sk_read_stdin_array()'
        if byte_array:
            return read
        # Root the new handle at the safe point of the native decoder.
        fresh = self._temporary('Array<U8>', read)
        self._line(f'sk_gc_poll({self._root_argument()});')
        return f'sk_binary_unpack_read({fresh}, {width}, {little})'

    @staticmethod
    def _json_quote(node: ast.Expr) -> bool:
        return (isinstance(node, ast.CallExpr) and node.resolved_module_path == ('std', 'json')
                and node.resolved_name == 'quote')

    def _emit_json_join(self, items: list[ast.Expr], separator: ast.Expr) -> str:
        # Validate the size of each escaped field in source order. Keep the
        # original owners rooted across later arguments and write all fields
        # into a single allocation once the separator is available.
        array = self._new_temp_name()
        self._line(f'sk_json_part {array}[{len(items)}];')
        for i, item in enumerate(items):
            quoted = self._json_quote(item)
            node = item.arguments[0] if quoted else item
            outer = self.root
            if (isinstance(node, ast.CallExpr) and node.name == 'str' and not node.module_path
                    and node.resolved_name is None and self._format_kind(node.arguments[0].inferred_type) in ('int', 'float')):
                arg = node.arguments[0]
                buf = self._new_temp_name()
                self._line(f'sk_number_buffer {buf};')
                value = f'sk_format_{self._format_kind(arg.inferred_type)}(&{buf}, {self._emit_expression(arg)})'
            else:
                value = self._emit_expression(node)
            helper = 'sk_json_quoted_part' if quoted else 'sk_json_plain_part'
            self._line(f'{array}[{i}] = {helper}({value});')
            self.root = outer
            self._root_slot('String', f'{array}[{i}].text')
        sep = self._capture(separator)
        return f'sk_json_join({array}, {len(items)}, {sep})'

    @staticmethod
    def _sqlite_constructor(item):
        if isinstance(item, ast.CallExpr) and item.resolved_module_path == ('std', 'sqlite'):
            if item.resolved_name in ('integer', 'real', 'text', 'blob', 'null'):
                return item.resolved_name
        return None

    def _sqlite_arguments(self, call):
        # Evaluate the handle first. Do not look it up in the registry until
        # all arguments have run: an argument can close or restart the handle.
        handle = self._capture(call.arguments[0])
        items = call.arguments[1].elements
        data = self._new_temp_name()
        self._line(f'sk_sqlite_arg {data}[{len(items)}];')
        for i, item in enumerate(items):
            slot = f'{data}[{i}]'
            kind = self._sqlite_constructor(item)
            if kind is None:
                # User-defined constructors may return arbitrary Value tags.
                value = self._capture(item)
                self._line(f'{slot} = sk_sqlite_pack(&{value});')
                continue
            tag = 'FLOAT' if kind == 'real' else kind.upper()
            self._line(f'{slot}.type = SQLITE_{tag};')
            if kind == 'null':
                self._line(f'{slot}.value.i = 0;')
                continue
            node = item.arguments[0]
            outer = self.root
            value = self._borrow_text(node) if kind == 'text' else self._emit_expression(node)
            field = {'integer': 'i', 'real': 'f'}.get(kind, 's')
            self._line(f'{slot}.value.{field} = {value};')
            self.root = outer
            # A later parameter may collect the heap. Root the final view
            # directly, including when it points into a larger input window.
            self._root_slot(node.inferred_type, f'{slot}.value.{field}')
        # The ordinary native wrapper polls after evaluating its arguments.
        # Keep the same safe point even when bypassing the wrapper here.
        if (call.resolved_module_path, call.resolved_name) in self.collectors:
            self._line(f'sk_gc_poll({self._root_argument()});')
        return f'sk_sqlite_{call.resolved_name}_args({handle}, sk_sqlite_literals({data}, {len(items)}))'

    @staticmethod
    def _borrows_literal(call: ast.CallExpr, index: int) -> bool:
        # These immediate consumers never mutate the array, expose it in
        # their result or save its address. SQLite cursors copy bindings.
        # User functions, deferred calls and take_bytes must keep the usual
        # managed, growable storage even for an empty literal.
        if call.resolved_name is None:
            return index == 0 and not call.module_path and call.name in ('join', 'bytes_from')
        if call.resolved_module_path == ('std', 'binary'):
            return index == 0 and call.resolved_name == 'join'
        if call.resolved_module_path == ('std', 'sqlite_json'):
            return call.resolved_name == 'write_lines' and index in (2, 3)
        if call.resolved_module_path == ('std', 'sqlite'):
            return index == {'exec': 2, 'query': 2, 'cursor': 2, 'execute': 1, 'restart': 1,
                                 'compare_next': 1}.get(call.resolved_name)
        return False

    def _literal_argument(self, expr: ast.ArrayExpr) -> str:
        # Evaluate left to right and root each element across later arguments.
        # The view itself is stack storage and must never enter the GC roots.
        element = expr.inferred_type[6:-1]
        ctype = self._c_type(element)
        values = []
        for item in expr.elements:
            if (isinstance(item, ast.CallExpr) and item.resolved_module_path == ('std', 'sqlite')
                    and item.resolved_name == 'text' and self._formatted_text(item.arguments[0])):
                # Only the allow-listed SQLite adapters take Array<Value>.
                # Bindings that outlive the call are copied by SQLite.
                outer = self.root
                value = self._temporary('String', self._borrow_text(item.arguments[0]))
                result = self._call_with_values(item, [value])
                self.root = outer
                values.append(self._temporary(item.inferred_type, result))
            else:
                values.append(self._capture(item))
        slot = self._new_temp_name()
        self._line(f'sk_array {slot} = {{0}};')
        self._line(f'{slot}.element_size = sizeof({ctype});')
        if values:
            data = self._new_temp_name()
            self._line(f"{ctype} {data}[] = {{{', '.join(values)}}};")
            self._line(f'{slot}.data = (unsigned char *){data};')
            self._line(f'{slot}.length = {slot}.capacity = {len(values)};')
        return '&' + slot

    def _emit_pipeline(self, call, plan, *, packed=False, joining=False):
        # Evaluate the source once. Each lambda captures the lexical slots
        # at its own call, before the following stage's seed.
        node = plan.source if plan else call.arguments[0]
        kind = group_source(node) if plan else None
        group = self._capture_group(node, kind) if kind else None
        source = group.source if group else self._capture(node)
        stages = [(op, [self._capture(x) for x in op.array_lambda.captures])
                  for op in (plan.producers if plan else ())]
        values = [source, *(self._capture(x) for x in self._value_arguments(call)[1:])]
        return self._emit_array_operation(call, values, plan.source.inferred_type if plan else None,
                                          stages, group=group, packed=packed, joining=joining)

    @staticmethod
    def _value_arguments(call: ast.CallExpr) -> list[ast.Expr]:
        # Capture now, even if the loop runs during a later defer cleanup.
        if call.array_lambda:
            return [*call.arguments[:-1], *call.array_lambda.captures]
        return call.arguments[:-1] if call.parallel_worker or call.array_callback else call.arguments

    def _invoke_lambda(self, expr: ast.LambdaExpr, captures: list[str], args: list[str]) -> str:
        # Slots are unique C temporaries. Nested lambdas can shadow a parameter
        # or capture it without looking up the caller's C identifier at cleanup.
        outer = self.lambda_slots
        self.lambda_slots = {p.name: slot for p, slot in zip(expr.captures, captures, strict=True)}
        self.lambda_slots.update((p.name, slot) for p, slot in zip(expr.parameters, args, strict=True))
        try:
            return self._emit_expression(expr.body)
        finally:
            self.lambda_slots = outer

    def _additive_prefix(self, result, end, interval):
        # For every prefix, at most one term is added per source element.
        # Use unsigned subtraction to measure distance to both Int limits
        # even with a seed of INT64_MIN. Keep the original checked suffix.
        low, high = interval
        stop = self._temporary('Int', end)
        for step, room in ((high, f'(uint64_t)INT64_MAX - (uint64_t){result}'),
                           (-low, f'(uint64_t){result} - (uint64_t)INT64_MIN')):
            if step > 0:
                count = self._new_temp_name()
                self._line(f'uint64_t {count} = ({room}) / UINT64_C({step});')
                self._line(f'if ({count} < (uint64_t){stop}) {stop} = (int64_t){count};')
        return stop

    def _byte_data(self, source, source_type):
        self.needs_byte_fold = True
        if source_type in ('String', 'Bytes'):
            return f'(const unsigned char *){source}.data'
        self._line(f'sk_array_check_element_size({source}, sizeof(uint8_t));')
        return f'{source}->data'

    def _emit_byte_fold(self, source, source_type, stop, result, vector):
        data = self._byte_data(source, source_type)
        a, b = (('' if n >= 0 else '-') + f'INT64_C({abs(n)})' for n in (vector.scale, vector.offset))
        self._line(f'{result} = sk_byte_fold({data}, (size_t){stop}, {result}, '
                   f'{vector.low}, {vector.high}, {a}, {b});')

    def _byte_query(self, call):
        query = self.queries.get(id(call))
        if not query:
            arg = call.arguments[0]
            if (call.name == 'len' and isinstance(arg, ast.CallExpr) and arg.name == 'bytes_from'
                    and not arg.module_path and arg.resolved_name is None
                    and isinstance(filtering := arg.arguments[0], ast.CallExpr)
                    and filtering.name == 'array_filter' and filtering.array_lambda and filtering.array_lambda.captures):
                return self._captured_filter(filtering, False, measure=True)
            return None
        expr, keep = query
        source = self._capture(expr)
        end = self._temporary('Int', f'{self._length_helper(expr.inferred_type)}({source})')
        count = call.name == 'len'
        if keep is None:
            value = end
        elif not any(keep):
            value = '0'
        else:
            data = self._byte_data(source, expr.inferred_type)
            if band := filter_band(keep):
                lo, hi, inside = band
                if not count:
                    self.needs_byte_test = True
                    value = f'sk_byte_match({data}, (size_t){end}, {lo}, {hi}, {str(inside).lower()})'
                else:
                    value = self._temporary('Int', f'sk_byte_fold({data}, (size_t){end}, 0, {lo}, {hi}, 0, 1)')
                    if not inside:
                        value = f'({end} - {value})'
            else:
                self.needs_byte_class = True
                bits = self._byte_table(filter_set(keep))
                matches = self._byte_table(keep)
                value = f'sk_class_scan({data}, (size_t){end}, {bits}, {matches}, {str(not count).lower()})'
        if count:
            return value
        op = '==' if call.name == 'array_all' else '!='
        return f'({value} {op} 0)'

    def _captured_filter(self, call, transient, *, measure=False):
        plan = self.pipelines.get(id(call))
        if plan and plan.producers:
            return None
        expr = plan.source if plan else call.arguments[0]
        # Captures are lexical slots, never arbitrary expressions. The band
        # proof accepts only invariant integer names and total operations.
        slots = [self._emit_expression(x) for x in call.array_lambda.captures]
        test = byte_test(call, expr.inferred_type, (), slots, self.proven)
        if not test:
            return None
        limits, inside = test
        self.needs_byte_fold = True  # Clip captured bounds before adjusting strict limits.
        if measure:
            source = self._capture(expr)
            end = self._temporary('Int', f'{self._length_helper(expr.inferred_type)}({source})')
            count = self._temporary('Int', '0')
            self._emit_byte_fold(source, expr.inferred_type, end, count, limits)
            return count if inside else f'({end} - {count})'
        return self._emit_byte_filter(expr, self.byte_plans.owned(expr), None, None,
                                      (limits.low, limits.high, inside), transient)

    def _byte_table(self, data):
        return self.byte_tables.setdefault(data, f'sk_byte_table_{len(self.byte_tables)}')

    def _emit_byte_filter(self, expr, owned, table, keep, band, transient):
        self.needs_packed_map = self.needs_byte_filter = True
        source = self._capture(expr)
        end = self._temporary('Int', f'{self._length_helper(expr.inferred_type)}({source})')
        if owned == 'read':
            self._line(f'if ({end}) {source} = sk_private_read({source});')
        if expr.inferred_type == 'Bytes':
            data = f'(const uint8_t *){source}.data'
        else:
            self._line(f'sk_array_check_element_size({source}, sizeof(uint8_t));')
            data = f'{source}->data'
        if owned:
            dest = f'(uint8_t *){source}.data'
        else:
            result = self._temporary('Array<U8>', f'sk_packed_map({end})')
            dest = f'{result}->data'
        args = f'{dest}, {data}, (size_t){end}'
        if keep is None:
            form = ('copy', 0, 255, 0)
        elif band is None and (plan := normalized_band(table, keep)):
            band, form = plan
        else:
            form = filter_translation(table, keep)
        if form is None:
            invoke = f'sk_filter_table({args}, {self._byte_table(keep)}, {self._byte_table(table)})'
        else:
            if band is None:
                bits = self._byte_table(filter_set(keep))
                lo, hi, inside = 0, 255, True
            else:
                lo, hi, inside = band
                bits = 'NULL'
            op, start, stop, value = form
            mapping = self._new_temp_name()
            self._line(f'sk_filter_map {mapping} = {{SK_FILTER_{op.upper()}, {start}, {stop - start}, {value}}};')
            invoke = f'sk_filter_bytes({args}, {lo}, {hi}, {str(inside).lower()}, {bits}, {mapping})'
        used = self._new_temp_name()
        self._line(f'size_t {used} = {invoke};')
        if owned:
            # A synchronous write or length check cannot retain the view.
            if transient:
                return f'sk_subview({source}, 0, {used})'
            return f'sk_filtered_view({source}, {used})'
        return f'sk_filtered_result({result}, {used})'

    def _emit_byte_transform(self, expr, table, owned, keep, transient):
        if keep is not None:
            return self._emit_byte_filter(expr, owned, table, keep, filter_band(keep), transient)
        source = self._capture(expr)
        if owned and table == bytes(range(256)):
            if owned == 'read':
                self.needs_packed_map = True
                return f'sk_private_read({source})'
            return source
        end = self._temporary('Int', f'{self._length_helper(expr.inferred_type)}({source})')
        if owned:
            # A read of an empty file may return a literal. Never form a
            # writable pointer to it or pass it to a memory operation.
            self._line(f'if ({end}) {{')
            self.indent += 1
            if owned == 'read':
                # A chunk after a line read may be a view into an existing
                # immutable window. Reuse only complete reader allocations.
                self.needs_packed_map = True
                self._line(f'{source} = sk_private_read({source});')
            self._translate_bytes(table, source, 'Bytes', end, f'(unsigned char *){source}.data')
            self.indent -= 1
            self._line('}')
            return source
        self.needs_packed_map = True
        result = self._temporary('Array<U8>', f'sk_packed_map({end})')
        self._translate_bytes(table, source, expr.inferred_type, end, f'{result}->data')
        return f'sk_packed_result({result})'

    def _translate_bytes(self, table, source, source_type, end, dest):
        if source_type == 'Bytes':
            data = f'(const unsigned char *){source}.data'
        else:
            self._line(f'sk_array_check_element_size({source}, sizeof(uint8_t));')
            data = f'{source}->data'
        size = f'(size_t){end}'
        form = translation(table)
        if form is None:
            self.needs_byte_map = True
            if product := product_plan(table):
                square, factor, bias, reverse, flip, shift = product
                self.needs_byte_product = True
                self._line(f'sk_byte_product({dest}, {data}, {size}, {str(square).lower()}, {factor}, {bias}, '
                           f'{reverse}, {flip}, {shift});')
                return
            symbol = self._byte_table(table)
            self._line(f'sk_translate_table({dest}, {data}, {size}, {symbol});')
            return
        op, lo, hi, value = form
        if op == 'copy':
            self._line(f'if ({end}) memcpy({dest}, {data}, {size});')
        elif op == 'fill':
            self._line(f'if ({end}) memset({dest}, {value}, {size});')
        else:
            self.needs_byte_map = True
            xor = 'true' if op == 'xor' else 'false'
            self._line(f'sk_translate({dest}, {data}, {size}, {lo}, {hi - lo}, {value}, {xor});')

    def _emit_array_operation(self, call: ast.CallExpr, values: list[str], source_type: str | None = None,
                              stages=(), *, group=None, packed=False, joining=False) -> str:
        expr = call.array_lambda
        fused = source_type is not None
        source_type = source_type or call.arguments[0].inferred_type
        source = values[0]
        fold = call.name == 'array_fold'
        predicate = call.name in ('array_any', 'array_all')
        fixed = call.name == 'array_map' and not any(op.name == 'array_filter' for op, _ in stages)
        if fold and not stages and (layout := text_fold(call, self.checked.signatures)):
            return self._render_layout(layout, call, source, group, values[2:], initial=values[1])
        if group:
            if reduction := group_reduction(call, stages):
                # Terms are nonnegative, disjoint lengths. Every prefix lies
                # between seed and final value, so one checked op suffices.
                op, field = reduction
                return f'{op}({values[1]}, (int64_t){group.measure(field)})'
            if call.name == 'len' and all(op.name == 'array_map' for op, _ in stages):
                return group.measure('count')
            # Only a fixed-size output needs a sizing pass. Predicates can
            # finish on the first item even for arbitrarily long input.
            end = group.records
            if fixed and not end:
                end = self._temporary('Int', group.measure('count'))
        else:
            end = self._temporary('Int', f'{self._length_helper(source_type)}({source})')
        check_bytes = None
        table = None
        if fixed and not packed and call.inferred_type == 'Array<U8>':
            table = byte_map(call, source_type, stages, self.checked.signatures)
        if call.name == 'len':
            # Only total producers can have disappeared. Maps after the last
            # filter do not affect cardinality, including the all-map case.
            while stages and stages[-1][0].name == 'array_map':
                stages = stages[:-1]
            if not stages:
                return end
            result = self._temporary('Int', '0')
            if vector := byte_fold(call, source_type, stages, self.proven):
                self._emit_byte_fold(source, source_type, end, result, vector)
                return result
        elif fold:
            result = self._temporary(call.inferred_type, values[1])
        elif predicate:
            if test := byte_test(call, source_type, stages, values[1:], self.proven):
                vector, inside = test
                self.needs_byte_test = True
                data = self._byte_data(source, source_type)
                invert = '!' if call.name == 'array_all' else ''
                return (f'{invert}sk_byte_match({data}, (size_t){end}, {vector.low}, {vector.high}, '
                        f'{str(inside).lower()})')
            result = self._temporary('Bool', 'true' if call.name == 'array_all' else 'false')
        elif joining:
            assert fixed and call.inferred_type in ('Array<String>', 'Array<Bytes>')
            self.needs_join_map = True
            batch, result = self._new_temp_name(), self._new_temp_name()
            self._line(f'sk_join_batch {batch};')
            self._line(f'sk_array *{result} = sk_join_begin(&{batch}, {end});')
            self._root_trace(batch, 'sk_trace_join_batch')
        elif packed:
            assert end is not None and call.inferred_type in ('Array<Int>', 'Array<U8>')
            self.needs_packed_map = True
            result = self._temporary('Array<U8>', f'sk_packed_map({end})')
            if not fixed:
                self._line(f'{result}->length = 0;')
            span = self.intervals.get(id(expr.body)) if expr and call.name == 'array_map' else None
            if table is None and call.inferred_type == 'Array<Int>' and not (span and 0 <= span[0] <= span[1] <= 255):
                # bytes_from checks after the entire eager map, including all
                # callback effects and traps. Record invalid bits until then.
                check_bytes = self._new_temp_name()
                self._line(f'uint64_t {check_bytes} = 0;')
        else:
            output = call.inferred_type[6:-1]
            make = f"sk_array_make(sizeof({self._c_type(output)}), {self._tracer(output)}, 0)"
            result = self._temporary(call.inferred_type, make)
            if fixed:
                self._line(f"sk_array_reserve({result}, {end});")
        start = '0'
        interval = None if group else additive_range(call, self.proven, self.intervals)
        if interval is not None:
            stop = self._additive_prefix(result, end, interval)
            vector = byte_fold(call, source_type, stages, self.proven)
            if vector is not None:
                self._emit_byte_fold(source, source_type, stop, result, vector)
            else:
                operation = id(expr.body)
                self.proven.add(operation)
                try:
                    self._array_loop(call, values, source_type, stages, result, start, stop, fused=True)
                finally:
                    self.proven.remove(operation)
            start = stop
        if table is not None:
            self._translate_bytes(table, source, source_type, end, f'{result}->data')
        else:
            self._array_loop(call, values, source_type, stages, result, start, end, fused=fused,
                             fixed=fixed, packed=packed, check_bytes=check_bytes, group=group)
        if packed:
            if check_bytes:
                self._line(f'if ({check_bytes} > 255) sk_runtime_error("byte must be in 0..255");')
            if not fixed:
                return f'sk_filtered_result({result}, {result}->length)'
            return f'sk_packed_result({result})'
        if fixed and self._tracer(call.inferred_type[6:-1]) == 'NULL':
            self._line(f'{result}->length = (size_t){end};')
        return result

    def _array_loop(self, call, values, source_type, stages, result, start, end, *, fused,
                    fixed=False, packed=False, check_bytes=None, group=None):
        key = call.array_callback
        expr = call.array_lambda
        source = values[0]
        element = 'U8' if source_type == 'Bytes' else source_type[6:-1]
        fold = call.name == 'array_fold'
        predicate = call.name in ('array_any', 'array_all')
        # Outside a fused pipeline, re-read each checked slot. A callback may
        # reallocate the input through an alias, or drop its last reference to
        # the current item. Keep the copy live until the callback has returned.
        outer = self.root
        index = self._new_temp_name()
        if group and not group.records:
            item = self._new_temp_name()
            init, step = group.cursor(self._new_temp_name(), item)
            self._line(init)
            self._line(f'sk_string {item};')
        if group and end is None:
            self._line(f'while ({step}) {{')
        else:
            self._line(f"for (int64_t {index} = {start}; {index} < {end}; ++{index}) {{")
        self.indent += 1
        if expr and (not fused or group):
            # Named callbacks poll on function entry. Inline bodies allocating
            # transient objects need the same safe point between iterations.
            self._poll_loop(expr.body)
        if group:
            # The captured source pins the backing store of each yielded view.
            if group.records:
                width = f'(size_t){group.extra}'
                item = self._temporary(element, f'sk_subview({source}, (size_t){index} * {width}, {width})')
            elif end is not None:
                self._line(f'if (!{step}) sk_runtime_error("invalid iterator");')
        elif source_type == 'Bytes':
            item = self._temporary('U8', f'(uint8_t){source}.data[{index}]')
        else:
            item = self._temporary(element, '{0}')
            if fused:
                self._array_transfer(source, index, item, element, store=False, in_bounds=True)
            else:
                self._line(f"sk_array_get({source}, {index}, &{item}, sizeof({item}));")
        for op, captures in stages:
            body = self._invoke_lambda(op.array_lambda, captures, [item])
            if op.name == 'array_filter':
                self._line(f'if (!({body})) continue;')
            else:
                item = self._temporary(op.array_lambda.body.inferred_type, body)
        if call.name == 'len':
            # At most one increment per element. The source length is an Int.
            self._line(f'++{result};')
        else:
            args = [result, item] if fold else [item]
            if expr:
                invoke = self._invoke_lambda(expr, values[2 if fold else 1:], args)
            else:
                if key in self.collectors:
                    args.insert(0, self._root_argument())
                invoke = f"{self._function_symbol(*key)}({', '.join(args)})"
            if fold:
                self._line(f"{result} = {invoke};")
            elif predicate:
                self._line(f"{result} = {invoke};")
                stop = result if call.name == 'array_any' else '!' + result
                self._line(f"if ({stop}) break;")
            elif call.name == 'array_filter':
                if packed:
                    self._line(f'if (!({invoke})) continue;')
                    if check_bytes:
                        self._line(f'{check_bytes} |= (uint64_t){item};')
                    self._line(f'{result}->data[{result}->length++] = (uint8_t){item};')
                else:
                    self._line(f"if ({invoke}) sk_array_push({result}, &{item}, sizeof({item}));")
            else:
                value = self._temporary(call.inferred_type[6:-1], invoke)
                if packed:
                    if check_bytes:
                        self._line(f'{check_bytes} |= (uint64_t){value};')
                    slot = index if fixed else f'{result}->length++'
                    self._line(f'{result}->data[{slot}] = (uint8_t){value};')
                elif fixed:
                    # A private, exactly reserved destination cannot resize.
                    # Tracers must see each initialized prefix before the next
                    # callback can collect, but never the unwritten suffix.
                    self._line(f'memcpy({result}->data + (size_t){index} * sizeof({value}), '
                               f'&{value}, sizeof({value}));')
                    if self._tracer(call.inferred_type[6:-1]) != 'NULL':
                        self._line(f'{result}->length = (size_t){index} + 1;')
                else:
                    self._line(f"sk_array_push({result}, &{value}, sizeof({value}));")
        self.root = outer
        self.indent -= 1
        self._line("}")

    def _task_result(self, result: str, result_type: str, operation: str) -> None:
        # Both operations write Ok in place, or return a static error string.
        tags = {f.name: i for i, f in enumerate(self.structs[result_type].fields)}
        error = self._new_temp_name()
        self._line(f'sk_string {error} = {operation};')
        self._line(f"{result}.sk_tag = {error}.length ? {tags['Err']} : {tags['Ok']};")
        self._line(f'if ({error}.length) {result}.sk_data.sk_f_Err = {error};')

    def _call_with_values(self, call: ast.CallExpr, values: list[str]) -> str:
        if call.array_callback is not None or call.array_lambda is not None:
            return self._emit_array_operation(call, values)
        if call.parallel_worker is not None:
            key = call.parallel_worker
            if call.name in ('parallel_serve', 'parallel_accept'):
                fixed = 4 if call.name == 'parallel_accept' else 5
                context = '&' + values[fixed] if len(values) > fixed else 'NULL'
                return f"sk_{call.name}({', '.join(values[:fixed])}, {context}, {self.handlers[key]})"
            output = self.checked.signatures[key].return_type
            if call.name == 'task_start':
                result = self._temporary(call.inferred_type, '{0}')
                token = result + '.sk_data.sk_f_Ok.sk_f_token.sk_f_id'
                trace = self._tracer(call.arguments[0].inferred_type)
                self._task_result(result, call.inferred_type,
                                  f'sk_task_start(&{values[0]}, sizeof({values[0]}), {trace}, {self.transforms[key]}, '
                                  f'sizeof({self._c_type(output)}), {self._tracer(output)}, &{token})')
                return result
            return (f'sk_parallel_map({values[0]}, {values[1]}, {self.transforms[key]}, '
                    f'sizeof({self._c_type(output)}), {self._tracer(output)})')
        if call.resolved_name is not None:
            key = call.resolved_module_path, call.resolved_name
            if key in self.collectors:
                values = [self._root_argument(), *values]
            return f"{self._function_symbol(*key)}({', '.join(values)})"
        name = call.name
        if name in ('lines', 'words', 'split'):
            self.needs_groups = True
        if name.startswith(('to_', 'try_to_')) and name.rsplit('_', 1)[-1].upper() in NARROW:
            if id(call) in self.proven:
                return f'(({self._c_type(call.inferred_type)}){values[0]})'
            return self._integer_call(name, values[0])
        if name == 'to_int' and call.arguments[0].inferred_type in NARROW:
            return f'((int64_t){values[0]})'
        if name == 'try_read_chunk' and self.stdin_reuse:
            return f'sk_try_read_chunk({self._root_argument()}, {values[0]})'
        if name == 'array_filled':
            element = call.arguments[1].inferred_type
            return f'sk_array_filled({values[0]}, &{values[1]}, sizeof({values[1]}), {self._tracer(element)})'
        if name == 'append_from' and call.arguments[1].inferred_type == 'Bytes':
            return f"sk_append_bytes_from({', '.join(values)})"
        if name == 'copy_into' and call.arguments[2].inferred_type == 'Bytes':
            return f"sk_copy_bytes_into({', '.join(values)})"
        if name == 'bytes_from' and call.arguments[0].inferred_type == 'Array<U8>':
            helper = 'sk_lib_snapshot' if id(call) in self.exported_snapshots else 'sk_bytes_from_u8'
            return f'{helper}({values[0]})'
        if name in ('print', 'str'):
            return f'sk_{name}_{self._format_kind(call.arguments[0].inferred_type)}({values[0]})'
        if name == 'len':
            return f'{self._length_helper(call.arguments[0].inferred_type)}({values[0]})'
        if name in ('clear', 'reserve') and map_types(call.arguments[0].inferred_type):
            return f"sk_map_{name}({', '.join(values)})"
        if name in MAP_BUILTIN_NAMES:
            table, key, *fallback = values
            if name == 'map_remove':
                key_type = call.arguments[1].inferred_type
                helper = 'sk_map_remove64' if key_type == 'Int' else (
                    'sk_map_remove32' if key_type in ('U32', 'I32') else 'sk_map_remove')
                return f'{helper}({table}, &{key})'
            if not fallback:
                return f'sk_map_lookup({table}, &{key}, NULL, 0)'
            value = fallback[0]
            self._line(f'sk_map_lookup({table}, &{key}, &{value}, sizeof({value}));')
            return value
        if name in ('push', 'pop'):
            element = call.arguments[0].inferred_type[6:-1]
            value = values[1] if name == 'push' else self._temporary(element, '{0}')
            operation = f'sk_array_{name}({values[0]}, &{value}, sizeof({self._c_type(element)}))'
            if name == 'push':
                return operation
            self._line(operation + ';')
            return value
        if name == 'flush_stdout':
            return 'sk_flush_stdout()'
        if name == 'assert':
            line, column = self.source.location(call.name_span.start)
            values = [*values, self._c_string(f'{self.source_label}:{line}:{column}')]
        if name == 'slice' and call.inferred_type == 'Bytes':
            name = 'slice_bytes'
        elif name in ARRAY_BUILTIN_NAMES:
            name = 'array_' + name
        return f"sk_{name}({', '.join(values)})"

    @staticmethod
    def _c_string(value: str) -> str:
        encoded = value.encode("utf-8")
        if not encoded:
            return '""'
        return '"' + "".join(f"\\{byte:03o}" for byte in encoded) + '"'

    @staticmethod
    def _format_kind(kind: str) -> str:
        return 'int' if kind in INTEGERS else kind.lower()

    def _integer_call(self, name: str, arguments: str) -> str:
        self.integer_helpers.add(name)
        return f'sk_{name}({arguments})'

    def _integer_conversions(self) -> list[str]:
        lines = []
        for t, (low, high) in NARROW.items():
            name = t.lower()
            scalar = self._c_type(t)
            test = f'value < {self._int_literal(low)} || value > {self._int_literal(high)}'
            error = f'{t} value outside {low}..{high}'
            if 'to_' + name in self.integer_helpers:
                lines.extend([
                    f'SK_INLINE {scalar} sk_to_{name}(int64_t value) {{',
                    f'    if ({test}) sk_runtime_error("{error}");',
                    f'    return ({scalar})value;',
                    '}', '',
                ])
            if 'try_to_' + name not in self.integer_helpers:
                continue
            result = self._c_type(t + 'Result')
            lines.extend([
                f'static {result} sk_try_to_{name}(int64_t value) {{',
                f'    {result} result = {{false, 0, SK_LITERAL("")}};',
                f'    if ({test}) result.sk_f_error = SK_LITERAL("{error}");',
                f'    else {{ result.sk_f_ok = true; result.sk_f_value = ({scalar})value; }}',
                '    return result;',
                '}', '',
            ])
        if 'mul_u32' not in self.integer_helpers:
            return lines
        # Two U32 operands can have a product larger than INT64_MAX.
        lines.extend([
            'SK_INLINE uint32_t sk_mul_u32(uint32_t left, uint32_t right) {',
            '    uint64_t product = (uint64_t)left * right;',
            '    if (product > UINT32_MAX) sk_runtime_error("U32 multiplication overflow");',
            '    return (uint32_t)product;',
            '}', '',
        ])
        return lines

    def _c_type(self, type_name: str | None) -> str:
        if type_name in NARROW_C_TYPES:
            return NARROW_C_TYPES[type_name]
        mapping = {
            "Int": "int64_t",
            "Float": "double",
            "Bool": "bool",
            "String": "sk_string",
            "Bytes": "sk_string",
            "Unit": "void",
        }
        if type_name in mapping:
            return mapping[type_name]
        if type_name is not None and type_name.startswith("Array<") and type_name.endswith(">"):
            return "sk_array *"
        if map_types(type_name):
            return "sk_map *"
        if type_name not in self.struct_symbols:
            raise AssertionError(f"unresolved type: {type_name}")
        return self.struct_symbols[type_name]

    def _struct_declarations(self) -> list[str]:
        if not self.structs:
            return []

        lines: list[str] = []
        for symbol in self.struct_symbols.values():
            lines.append(f"typedef struct {symbol} {symbol};")
        lines.append("")

        for type_name, struct in self.structs.items():
            symbol = self.struct_symbols[type_name]
            lines.append(f"struct {symbol} {{")
            if struct.is_enum:
                lines.append('    uint32_t sk_tag;')
                payloads = [v for v in struct.fields if v.type_name is not None]
                if payloads:
                    lines.append('    union {')
                    for v in payloads:
                        lines.append(f'        {self._c_type(v.resolved_type)} sk_f_{v.name};')
                    lines.append('    } sk_data;')
            elif struct.fields:
                for field in struct.fields:
                    lines.append(f"    {self._c_type(field.resolved_type)} sk_f_{field.name};")
            else:
                lines.append("    uint8_t sk_empty;")
            lines.append("};")
        lines.append("")
        return lines

    def _tracer(self, type_name: str) -> str:
        if type_name in ("String", "Bytes"):
            return "sk_trace_string"
        if type_name.startswith("Array<"):
            return "sk_trace_array"
        if type_name.startswith("Map<"):
            return "sk_trace_map"
        return self.struct_traces.get(type_name, "NULL")

    def _struct_tracers(self) -> list[str]:
        lines = []
        # Layouts are already ordered by by-value containment. Collection
        # handles break recursion and carry their own element tracers.
        for name, struct in self.structs.items():
            fields = [(self._tracer(f.resolved_type), f.name) for f in struct.fields]
            if not any(trace != "NULL" for trace, _ in fields):
                continue
            symbol = self.struct_symbols[name]
            self.struct_traces[name] = f"sk_trace_{symbol}"
            lines.append(f"static void sk_trace_{symbol}(const void *slot) {{")
            lines.append(f"    const {symbol} *s = slot;")
            for tag, (trace, field) in enumerate(fields):
                if trace != "NULL":
                    if struct.is_enum:
                        lines.append(f'    if (s->sk_tag == {tag}) {trace}(&s->sk_data.sk_f_{field});')
                    else:
                        lines.append(f"    {trace}(&s->sk_f_{field});")
            lines.append("}")
        return lines

    def _root_slot(self, type_name: str, name: str) -> None:
        if self.root is not None:
            self._root_trace(name, self._tracer(type_name))

    def _root_trace(self, name: str, trace: str) -> None:
        if self.root is not None and trace != "NULL":
            link = self._new_temp_name()
            self.unused_roots[f"&{link}"] = self.root, len(self.lines)
            self._line(f"const sk_root {link} = {{{self.root}, &{name}, {trace}}};")
            self.root = f"&{link}"

    def _root_argument(self) -> str:
        # Keep only chains actually passed to a safe point. Record their slots
        # at declaration time so a later shadowing binding cannot hide them.
        assert self.root is not None
        link = self.root
        while link in self.unused_roots:
            link, _ = self.unused_roots.pop(link)
        return self.root

    @staticmethod
    def _struct_symbol(struct: ast.StructDecl) -> str:
        components = (*struct.module_path, struct.name)
        encoded = "".join(f"{len(component)}_{component}" for component in components)
        return f"sk_struct_{encoded}"

    def _line(self, text: str) -> None:
        self.lines.append("    " * self.indent + text)

    def _new_temp_name(self) -> str:
        name = f"sk_tmp_{self.temporary_count}"
        self.temporary_count += 1
        return name

    def _temporary(self, type_name: str | None, value: str, *, root: bool = True) -> str:
        name = self._new_temp_name()
        self._line(f"{self._c_type(type_name)} {name} = {value};")
        if root:
            self._root_slot(type_name, name)
        return name
