"""Compile checked Sakust layouts into typed JSON readers and writers."""

from .integers import INTEGERS, NARROW

OPTION = 'std.option.Option<'
PRIMITIVES = INTEGERS | {'String', 'Bool', 'Float'}
# Expanding the inlined scalar readers and JSON appenders at every field
# can exhaust the native optimizer on wide schemas, especially with LTCG.
INLINE_FIELDS = 16


def record_types(root, layouts):
    """Follow array recursion once and reject types with no lossless mapping."""
    pending, seen = [root], set()
    while pending:
        kind = pending.pop()
        if kind in seen:
            continue
        seen.add(kind)
        if kind.startswith(OPTION):
            payload = kind[len(OPTION):-1]
            if payload.startswith(OPTION):
                raise ValueError('std.json_record cannot distinguish nested Option values')
            pending.append(payload)
        elif kind.startswith('Array<'):
            pending.append(kind[6:-1])
        elif kind not in PRIMITIVES:
            layout = layouts.get(kind)
            if not layout or layout.is_enum or layout.is_builtin or layout.module_path[:1] == ('std',):
                raise ValueError(f'std.json_record does not support {kind}')
            pending.extend(field.resolved_type for field in reversed(layout.fields))
        yield kind


class RecordEmitter:
    """One helper per operation and concrete type, shared by all entry points.

    No collection polls or callbacks inside a traversal. A decoded view always
    keeps its input owner. Only the fallback calls the ordinary document parser.
    """
    def __init__(self, c, functions):
        self.c = c
        self.helpers = {}
        self.fast = {}
        for fn in functions:
            if fn.module_path != ('std', 'json_record') or not fn.specialization_of:
                continue
            op, root = self.operation(fn)
            for kind in record_types(root, c.structs):
                if (op, kind) not in self.helpers:
                    self.helpers[op, kind] = f'sk_record_{op}_{len(self.helpers)}'
            layout = c.structs.get(root)
            if (op == 'decode' and layout and not layout.is_enum and 1 <= len(layout.fields) <= INLINE_FIELDS
                    and all(f.resolved_type in PRIMITIVES for f in layout.fields)):
                self.fast[root] = self.helpers[op, root] + '_ordered'

    @staticmethod
    def operation(fn):
        op = fn.specialization_of
        return op, fn.name[len(op) + 1:-1]

    def literal(self, s):
        return 'SK_LITERAL(' + self.c._c_string(s) + ')'

    def prototype(self, op, kind):
        name, t = self.helpers[op, kind], self.c._c_type(kind)
        if op == 'decode':
            return f'static sk_string {name}(const sk_json_Node *nodes, size_t at, {t} *value)'
        return f'static sk_string {name}(sk_record_sink *out, {t} const *value, unsigned depth)'

    def direct_prototype(self, kind):
        name = self.helpers['decode', kind] + '_read'
        return f'static bool {name}(sk_string s, size_t *at, {self.c._c_type(kind)} *value, unsigned depth)'

    def definitions(self):
        for args in self.helpers:
            yield self.prototype(*args) + ';'
        # Share the append/convert/error path across wide record fields.
        # Emit it only for the child types used by such layouts.
        outlined = {}
        for op, kind in self.helpers:
            layout = self.c.structs.get(kind)
            if op == 'encode' and layout and not layout.is_enum and len(layout.fields) > INLINE_FIELDS:
                for field in layout.fields:
                    outlined[field.resolved_type] = self.helpers[op, field.resolved_type]
        for kind, child in outlined.items():
            elem = self.c._c_type(kind)
            yield '#if defined(_MSC_VER)'
            yield '__declspec(noinline)'
            yield '#elif defined(__GNUC__) || defined(__clang__)'
            yield '__attribute__((noinline))'
            yield '#endif'
            yield f'static sk_string {child}_field(sk_record_sink *out, sk_string prefix, {elem} const *value,'
            yield '                                 unsigned depth, sk_string label) {'
            yield '    sk_record_append(out, prefix, false);'
            yield f'    sk_string error = {child}(out, value, depth);'
            yield '    return error.length ? sk_concat(label, error) : error;'
            yield '}'
        for op, kind in self.helpers:
            yield self.prototype(op, kind) + ' {'
            body = self.decode(kind) if op == 'decode' else self.encode(kind)
            for line in body:
                yield '    ' + line
            yield '    return SK_LITERAL("");'
            yield '}'
        yield '#ifndef SK_JSON_RECORD_NO_FAST'
        for op, kind in self.helpers:
            if op == 'decode':
                yield self.direct_prototype(kind) + ';'
        for op, kind in self.helpers:
            if op != 'decode':
                continue
            yield self.direct_prototype(kind) + ' {'
            for line in self.direct(kind):
                yield '    ' + line
            yield '}'
        for kind, name in self.fast.items():
            yield f'static bool {name}(sk_string s, {self.c._c_type(kind)} *value) {{'
            yield '    size_t pos = 0;'
            for i, field in enumerate(self.c.structs[kind].fields):
                prefix = (',' if i else '{') + '"' + field.name + '":'
                yield f'    if (!sk_record_take(s, &pos, {self.literal(prefix)})) return false;'
                t = field.resolved_type
                slot = 'value->sk_f_' + field.name
                if t in NARROW:
                    low, high = NARROW[t]
                    yield f'    int64_t n{i};'
                    yield f'    if (!sk_record_int(s, &pos, &n{i}) || n{i} < {low} || n{i} > {high}) return false;'
                    yield f'    {slot} = ({self.c._c_type(t)})n{i};'
                else:
                    yield f'    if (!sk_record_{t.lower()}(s, &pos, &{slot})) return false;'
            yield "    return s.length - pos == 1 && s.data[pos] == '}';"
            yield '}'
        yield '#endif'

    def direct(self, kind):
        """Parse checked fields in any order. Unknown fields use full validation."""
        yield 'sk_record_space(s, at);'
        if kind in PRIMITIVES:
            yield '(void)depth;'
            if kind in NARROW:
                low, high = NARROW[kind]
                yield 'int64_t n;'
                yield f'if (!sk_record_int(s, at, &n) || n < {low} || n > {high}) return false;'
                yield f'*value = ({self.c._c_type(kind)})n;'
                yield 'return true;'
            else:
                yield f'return sk_record_{kind.lower()}(s, at, value);'
        elif kind.startswith(OPTION):
            child = self.helpers['decode', kind[len(OPTION):-1]]
            yield 'if (sk_record_take(s, at, SK_LITERAL("null"))) { value->sk_tag = 0; return true; }'
            yield 'value->sk_tag = 1;'
            yield f'return {child}_read(s, at, &value->sk_data.sk_f_Some, depth);'
        elif kind.startswith('Array<'):
            t = kind[6:-1]
            elem, trace, child = self.c._c_type(t), self.c._tracer(t), self.helpers['decode', t]
            yield 'if (depth >= 64 || !sk_record_take(s, at, SK_LITERAL("["))) return false;'
            yield f'*value = sk_array_allocate(sizeof({elem}), {trace}, 0);'
            yield 'sk_record_space(s, at);'
            yield 'if (sk_record_take(s, at, SK_LITERAL("]"))) return true;'
            yield 'for (;;) {'
            yield f'    {elem} item = {{0}};'
            yield f'    if (!{child}_read(s, at, &item, depth + 1)) return false;'
            yield '    sk_array_push(*value, &item, sizeof(item));'
            yield '    sk_record_space(s, at);'
            yield '    if (sk_record_take(s, at, SK_LITERAL("]"))) return true;'
            yield '    if (!sk_record_take(s, at, SK_LITERAL(","))) return false;'
            yield '}'
        else:
            fields = self.c.structs[kind].fields
            if len(fields) > 64:
                yield '(void)value; (void)depth; return false;'
                return
            yield 'if (depth >= 64 || !sk_record_take(s, at, SK_LITERAL("{"))) return false;'
            yield 'sk_record_space(s, at);'
            if not fields:
                yield 'value->sk_empty = 0;'
                yield 'return sk_record_take(s, at, SK_LITERAL("}"));'
                return
            required = 0
            for i, field in enumerate(fields):
                if field.resolved_type.startswith(OPTION):
                    yield f'value->sk_f_{field.name}.sk_tag = 0;'
                else:
                    required |= 1 << i
            yield 'uint64_t seen = 0;'
            yield 'if (!sk_record_take(s, at, SK_LITERAL("}"))) for (;;) {'
            yield '    sk_string key;'
            yield '    if (!sk_record_string(s, at, &key)) return false;'
            yield '    sk_record_space(s, at);'
            yield '    if (!sk_record_take(s, at, SK_LITERAL(":"))) return false;'
            for i, f in enumerate(fields):
                child = self.helpers['decode', f.resolved_type]
                prefix = 'else ' if i else ''
                bit = f'UINT64_C({1 << i})'
                yield f'    {prefix}if (sk_equal(key, {self.literal(f.name)})) {{'
                yield f'        if ((seen & {bit}) || !{child}_read(s, at, &value->sk_f_{f.name}, depth + 1)) return false;'
                yield f'        seen |= {bit};'
                yield '    }'
            yield '    else return false;'
            yield '    sk_record_space(s, at);'
            yield '    if (sk_record_take(s, at, SK_LITERAL("}"))) break;'
            yield '    if (!sk_record_take(s, at, SK_LITERAL(","))) return false;'
            yield '    sk_record_space(s, at);'
            yield '}'
            yield f'return (seen & UINT64_C({required})) == UINT64_C({required});'

    def decode(self, kind):
        if kind.startswith(OPTION):
            child = self.helpers['decode', kind[len(OPTION):-1]]
            yield 'if (at == SIZE_MAX || sk_equal(nodes[at].sk_f_tag, SK_LITERAL("null"))) {'
            yield '    value->sk_tag = 0;'
            yield '} else {'
            yield '    value->sk_tag = 1;'
            yield f'    return {child}(nodes, at, &value->sk_data.sk_f_Some);'
            yield '}'
            return
        tag = ('number' if kind in INTEGERS or kind == 'Float' else kind.lower() if kind in PRIMITIVES
               else 'array' if kind.startswith('Array<') else 'object')
        yield 'if (at == SIZE_MAX) return SK_LITERAL("missing");'
        yield 'const sk_json_Node *node = nodes + at;'
        yield f'if (!sk_equal(node->sk_f_tag, SK_LITERAL("{tag}")))'
        yield f'    return sk_concat(SK_LITERAL("expected {tag}, got "), node->sk_f_tag);'
        if kind == 'String':
            yield '*value = node->sk_f_data;'
        elif kind == 'Bool':
            yield '*value = sk_equal(node->sk_f_data, SK_LITERAL("true"));'
        elif kind in INTEGERS or kind == 'Float':
            number = 'float' if kind == 'Float' else 'int'
            yield f'sk_{number}_result n = sk_try_parse_{number}(node->sk_f_data);'
            yield 'if (!n.sk_f_ok) return n.sk_f_error;'
            if kind in NARROW:
                low, high = NARROW[kind]
                yield f'if (n.sk_f_value < {low} || n.sk_f_value > {high}) return SK_LITERAL("outside {kind} range");'
            yield f'*value = ({self.c._c_type(kind)})n.sk_f_value;'
        elif kind.startswith('Array<'):
            t = kind[6:-1]
            elem, trace, child = self.c._c_type(t), self.c._tracer(t), self.helpers['decode', t]
            yield 'size_t end = (size_t)node->sk_f_next, count = 0;'
            yield 'for (size_t i = at + 1; i < end; i = (size_t)nodes[i].sk_f_next) ++count;'
            yield f'sk_array *a = sk_array_allocate(sizeof({elem}), {trace}, count);'
            yield f'{elem} *items = ({elem} *)a->data;'
            yield 'size_t index = 0;'
            yield 'for (size_t i = at + 1; i < end; i = (size_t)nodes[i].sk_f_next) {'
            yield f'    sk_string error = {child}(nodes, i, &items[index]);'
            yield '    if (error.length) return sk_record_element(index, error);'
            yield '    ++index;'
            yield '}'
            yield '*value = a;'
        else:
            fields = self.c.structs[kind].fields
            if not fields:
                yield 'value->sk_empty = 0;'
            for f in fields:
                child = self.helpers['decode', f.resolved_type]
                label = self.literal(f'field "{f.name}": ')
                yield '{'
                yield f'    size_t pos = sk_record_member(nodes, at, {self.literal(f.name)});'
                yield f'    sk_string error = {child}(nodes, pos, &value->sk_f_{f.name});'
                yield f'    if (error.length) return sk_concat({label}, error);'
                yield '}'

    def encode(self, kind):
        if kind in PRIMITIVES:
            yield '(void)depth;'
        elif not kind.startswith(OPTION):
            yield 'if (depth >= 64) return SK_LITERAL("maximum nesting depth is 64");'
        if kind == 'String':
            yield 'sk_record_append(out, *value, true);'
        elif kind == 'Bool':
            yield 'sk_record_append(out, sk_str_bool(*value), false);'
        elif kind in INTEGERS:
            yield 'sk_number_buffer buf;'
            yield 'sk_record_append(out, sk_format_int(&buf, *value), false);'
        elif kind == 'Float':
            yield 'sk_number_buffer buf;'
            yield 'sk_string decimal = sk_json_decimal(&buf, *value);'
            yield 'if (!decimal.length) return SK_LITERAL("non-finite or invalid JSON number");'
            yield 'sk_record_append(out, decimal, false);'
        elif kind.startswith(OPTION):
            child = self.helpers['encode', kind[len(OPTION):-1]]
            yield f'if (value->sk_tag) return {child}(out, &value->sk_data.sk_f_Some, depth);'
            yield 'sk_record_append(out, SK_LITERAL("null"), false);'
        elif kind.startswith('Array<'):
            t = kind[6:-1]
            elem, child = self.c._c_type(t), self.helpers['encode', t]
            yield f'sk_array_check_element_size(*value, sizeof({elem}));'
            yield f'{elem} const *items = ({elem} const *)(*value)->data;'
            yield 'sk_record_append(out, SK_LITERAL("["), false);'
            yield 'for (size_t i = 0; i < (*value)->length; ++i) {'
            yield '    if (i) sk_record_append(out, SK_LITERAL(","), false);'
            yield f'    sk_string error = {child}(out, &items[i], depth + 1);'
            yield '    if (error.length) return sk_record_element(i, error);'
            yield '}'
            yield 'sk_record_append(out, SK_LITERAL("]"), false);'
        else:
            fields = self.c.structs[kind].fields
            if not fields:
                yield '(void)value;'
                yield 'sk_record_append(out, SK_LITERAL("{"), false);'
            for i, f in enumerate(fields):
                child = self.helpers['encode', f.resolved_type]
                prefix = (',' if i else '{') + '"' + f.name + '":'
                label = self.literal(f'field "{f.name}": ')
                yield '{'
                if len(fields) > INLINE_FIELDS:
                    yield f'    sk_string error = {child}_field(out, {self.literal(prefix)}, &value->sk_f_{f.name}, depth + 1, {label});'
                    yield '    if (error.length) return error;'
                else:
                    yield f'    sk_record_append(out, {self.literal(prefix)}, false);'
                    yield f'    sk_string error = {child}(out, &value->sk_f_{f.name}, depth + 1);'
                    yield f'    if (error.length) return sk_concat({label}, error);'
                yield '}'
            yield 'sk_record_append(out, SK_LITERAL("}"), false);'

    def wrapper(self, fn):
        op, kind = self.operation(fn)
        name = self.helpers[op, kind]
        yield f'{self.c._c_type(fn.resolved_return_type)} result = {{0}};'
        if op == 'decode':
            yield '#ifndef SK_JSON_RECORD_NO_FAST'
            yield 'sk_header *saved = sk_gc.objects;'
            yield 'size_t used = sk_record_checkpoint(saved);'
            if kind in self.fast:
                yield f'if ({self.fast[kind]}(sk_v_source, &result.sk_data.sk_f_Ok)) return result;'
                yield 'sk_record_rollback(saved, used);'
            yield 'size_t pos = 0;'
            yield f'if ({name}_read(sk_v_source, &pos, &result.sk_data.sk_f_Ok, 0)) {{'
            yield '    sk_record_space(sk_v_source, &pos);'
            yield '    if (pos == sk_v_source.length) return result;'
            yield '}'
            yield 'sk_record_rollback(saved, used);'
            yield '#endif'
            parse = self.c._function_symbol(('std', 'json'), 'parse')
            yield f'sk_json_Result doc = {parse}(sk_parent, sk_v_source);'
            yield 'sk_string error = !doc.sk_f_ok ? sk_record_syntax(doc) :'
            yield f'    {name}((const sk_json_Node *)doc.sk_f_value.sk_f_tree->data, 0, &result.sk_data.sk_f_Ok);'
        else:
            yield 'sk_record_sink out = {0};'
            yield f'sk_string error = {name}(&out, &sk_v_value, 0);'
            yield 'if (!error.length) {'
            yield '    sk_buffer *buf = sk_text_buffer(out.pos);'
            yield '    out.data = buf->data;'
            yield '    out.capacity = out.pos;'
            yield '    out.pos = 0;'
            yield f'    error = {name}(&out, &sk_v_value, 0);'
            yield '    if (!error.length) result.sk_data.sk_f_Ok = sk_publish(buf, out.pos, out.capacity);'
            yield '}'
        yield 'if (error.length) {'
        yield '    result.sk_tag = 1;'
        yield '    result.sk_data.sk_f_Err = error;'
        yield '}'
        yield 'return result;'
