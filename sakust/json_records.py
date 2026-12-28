"""Compile checked Sakust layouts into typed JSON readers and writers."""

import json

from .checker import _type_parts
from .integers import INTEGERS, NARROW

OPTION = 'std.option.Option<'
EITHER = 'std.json_record.Either<'
NUMBER = 'std.json_record.Number'
JOINED = 'std.json_record.Joined<'
PRIMITIVES = INTEGERS | {'String', 'Bool', 'Float'}
# Expanding the inlined scalar readers and JSON appenders at every field
# can exhaust the native optimizer on wide schemas, especially with LTCG.
INLINE_FIELDS = 16


STARTS = {
    'string': 'c == 34', 'object': "c == '{'", 'array': "c == '['", 'null': "c == 'n'",
    'bool': "(c == 't' || c == 'f')", 'number': "(c == '-' || (c >= '0' && c <= '9'))",
}


def member_prefix(field, i):
    # Keep external names out of C identifiers. Encode JSON escapes once,
    # then let the ordinary string literal writer quote the resulting bytes.
    key = json.dumps(field.wire_names[0], ensure_ascii=False)
    return (',' if i else '{') + key + ':'


def json_kinds(kind):
    """Possible leading JSON kinds. Union dispatch cannot depend on declaration order."""
    if kind.startswith(JOINED):
        return {'array', 'string'}
    if kind.startswith(EITHER):
        a, b = _type_parts(kind)[1]
        return json_kinds(a) | json_kinds(b)
    if kind.startswith(OPTION):
        return {'null'} | json_kinds(kind[len(OPTION):-1])
    if kind in INTEGERS or kind in ('Float', NUMBER):
        return {'number'}
    if kind in PRIMITIVES:
        return {kind.lower()}
    return {'array' if kind.startswith('Array<') else 'object'}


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
            if 'null' in json_kinds(payload):
                raise ValueError('std.json_record cannot distinguish nested Option values')
            pending.append(payload)
        elif kind.startswith(JOINED):
            element = kind[len(JOINED):-1]
            layout = layouts.get(element)
            if element != 'String' and (not layout or layout.is_enum or layout.is_builtin
                                        or layout.module_path[:1] == ('std',) or len(layout.fields) != 1
                                        or layout.fields[0].resolved_type != 'String'):
                raise ValueError('std.json_record.Joined requires String or a struct with a single String field')
            pending.append(element)
        elif kind.startswith(EITHER):
            a, b = _type_parts(kind)[1]
            overlap = json_kinds(a) & json_kinds(b)
            if overlap:
                raise ValueError('std.json_record.Either requires disjoint JSON kinds, both accept '
                                 + ', '.join(sorted(overlap)))
            pending.extend((b, a))
        elif kind.startswith('Array<'):
            pending.append(kind[6:-1])
        elif kind != NUMBER and kind not in PRIMITIVES:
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
            if (op == 'decode' and root != NUMBER and not root.startswith(JOINED) and layout and not layout.is_enum and 1 <= len(layout.fields) <= INLINE_FIELDS
                    and all(f.resolved_type in PRIMITIVES for f in layout.fields)):
                self.fast[root] = self.helpers[op, root] + '_ordered'

    @staticmethod
    def operation(fn):
        op = fn.specialization_of
        return ('decode' if op == 'inspect' else op), fn.name[len(op) + 1:-1]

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
                prefix = member_prefix(field, i)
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

    def either(self, kind, *, direct):
        if direct:
            yield 'if (*at == s.length) return false;'
            yield 'char c = s.data[*at];'
        else:
            yield 'if (at == SIZE_MAX) return SK_LITERAL("missing");'
            yield 'sk_string tag = nodes[at].sk_f_tag;'
        for i, t in enumerate(_type_parts(kind)[1]):
            child = self.helpers['decode', t]
            labels = sorted(json_kinds(t))
            if direct:
                test = ' || '.join(STARTS[tag] for tag in labels)
            else:
                test = ' || '.join(f'sk_equal(tag, {self.literal(tag)})' for tag in labels)
            slot = 'value->sk_data.sk_f_' + ('Second' if i else 'First')
            yield f'if ({test}) {{'
            yield f'    value->sk_tag = {i};'
            if direct:
                yield f'    return {child}_read(s, at, &{slot}, depth);'
            else:
                yield f'    return {child}(nodes, at, &{slot});'
            yield '}'
        if direct:
            yield 'return false;'
        else:
            expected = ' or '.join(sorted(json_kinds(kind)))
            yield f'return sk_concat(SK_LITERAL("expected {expected}, got "), tag);'

    def joined(self, kind, *, direct):
        """Normalize text runs without materializing every projected record."""
        fragment = kind[len(JOINED):-1]
        target = 'value->sk_f_value'
        if direct:
            yield 'if (*at == s.length) return false;'
            yield f'if (s.data[*at] == 34) return sk_record_string(s, at, &{target});'
            yield 'if (depth >= 64 || !sk_record_take(s, at, SK_LITERAL("["))) return false;'
            yield 'sk_record_space(s, at);'
            yield 'sk_record_parts parts; parts.count = 0; parts.more = NULL;'
            yield 'if (!sk_record_take(s, at, SK_LITERAL("]"))) for (;;) {'
            if fragment != 'String':
                field, = self.c.structs[fragment].fields
                child = self.helpers['decode', fragment]
                yield "    if (*at < s.length && s.data[*at] == '{') {"
                yield f'        {self.c._c_type(fragment)} entry;'
                yield f'        if (!{child}_read(s, at, &entry, depth + 1)) return false;'
                yield f'        sk_record_add_part(&parts, entry.sk_f_{field.name});'
                yield '    } else if (!sk_record_part_string(s, at, &parts)) return false;'
            else:
                yield '    if (!sk_record_part_string(s, at, &parts)) return false;'
            yield '    sk_record_space(s, at);'
            yield '    if (sk_record_take(s, at, SK_LITERAL("]"))) break;'
            yield '    if (!sk_record_take(s, at, SK_LITERAL(","))) return false;'
            yield '    sk_record_space(s, at);'
            yield '}'
            yield f'{target} = sk_record_join(&parts, s.owner && s.owner->kind == SK_TEXT && s.owner->bytes >= 16384);'
            yield 'return true;'
            return
        yield 'if (at == SIZE_MAX) return SK_LITERAL("missing");'
        yield 'const sk_json_Node *node = nodes + at;'
        yield 'if (sk_equal(node->sk_f_tag, SK_LITERAL("string"))) {'
        yield f'    {target} = node->sk_f_data;'
        yield '    return SK_LITERAL("");'
        yield '}'
        yield 'if (!sk_equal(node->sk_f_tag, SK_LITERAL("array")))'
        yield '    return sk_concat(SK_LITERAL("expected string or array, got "), node->sk_f_tag);'
        yield 'sk_record_parts parts; parts.count = 0; parts.more = NULL;'
        yield 'size_t index = 0, end = (size_t)node->sk_f_next;'
        yield 'for (size_t i = at + 1; i < end; i = (size_t)nodes[i].sk_f_next, ++index) {'
        yield '    sk_string text;'
        yield '    if (sk_equal(nodes[i].sk_f_tag, SK_LITERAL("string"))) text = nodes[i].sk_f_data;'
        if fragment != 'String':
            field, = self.c.structs[fragment].fields
            child = self.helpers['decode', fragment]
            yield '    else if (sk_equal(nodes[i].sk_f_tag, SK_LITERAL("object"))) {'
            yield f'        {self.c._c_type(fragment)} entry;'
            yield f'        sk_string error = {child}(nodes, i, &entry);'
            yield '        if (error.length) return sk_record_element(index, error);'
            yield f'        text = entry.sk_f_{field.name};'
            yield '    }'
        wanted = 'string' if fragment == 'String' else 'string or object'
        yield f'    else return sk_record_element(index, sk_concat(SK_LITERAL("expected {wanted}, got "), nodes[i].sk_f_tag));'
        yield '    sk_record_add_part(&parts, text);'
        yield '}'
        yield f'{target} = sk_record_join(&parts, false);'

    @staticmethod
    def key_probes(fields):
        """Dispatch compact, canonical spellings to the normal field handlers.

        Bound both the number and size of comparisons. Whitespace before
        the colon, alternate escapes, long keys and misses use the regular
        decoder. The initial switch is just a hint, even the opening quote
        must match before the input cursor can move.
        """
        names = [key for field in fields for key in field.wire_names]
        probes = {}
        if len(names) <= INLINE_FIELDS:
            for index, name in enumerate(names):
                token = json.dumps(name, ensure_ascii=False) + ':'
                raw = token.encode('utf-8')
                if len(raw) <= 30:
                    probes.setdefault(raw[1], []).append((index, token))
        return probes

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
        elif kind == NUMBER:
            yield '(void)depth;'
            yield 'sk_json_Token n = sk_json_number(s, (int64_t)*at);'
            yield 'if (n.sk_f_error.length) return false;'
            yield 'value->sk_f_raw = n.sk_f_data;'
            yield '*at = (size_t)n.sk_f_next;'
            yield 'return true;'
        elif kind.startswith(JOINED):
            yield from self.joined(kind, direct=True)
        elif kind.startswith(EITHER):
            yield from self.either(kind, direct=True)
        elif kind.startswith(OPTION):
            child = self.helpers['decode', kind[len(OPTION):-1]]
            yield 'if (sk_record_take(s, at, SK_LITERAL("null"))) { value->sk_tag = 0; return true; }'
            yield 'value->sk_tag = 1;'
            yield f'return {child}_read(s, at, &value->sk_data.sk_f_Some, depth);'
        elif kind.startswith('Array<'):
            t = kind[6:-1]
            elem, trace, child = self.c._c_type(t), self.c._tracer(t), self.helpers['decode', t]
            yield 'if (depth >= 64 || !sk_record_take(s, at, SK_LITERAL("["))) return false;'
            yield 'sk_record_space(s, at);'
            yield 'bool empty = sk_record_take(s, at, SK_LITERAL("]"));'
            yield f'*value = sk_array_allocate(sizeof({elem}), {trace}, empty ? 0 : (sizeof({elem}) <= 64 ? 2 : 1));'
            yield '(*value)->length = 0;'
            yield 'if (empty) return true;'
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
            if sum(len(f.wire_names) for f in fields) > 64:
                yield '(void)value; (void)depth; return false;'
                return
            yield 'if (depth >= 64 || !sk_record_take(s, at, SK_LITERAL("{"))) return false;'
            yield 'sk_record_space(s, at);'
            if not fields:
                yield 'value->sk_empty = 0;'
                yield 'return sk_record_take(s, at, SK_LITERAL("}"));'
                return
            # Each spelling needs its own duplicate check. A field is
            # present if any of its names occurred. Earlier names have
            # higher priority even if they occur later in the input.
            required, aliases, offset = 0, [], 0
            for field in fields:
                count = len(field.wire_names)
                if field.resolved_type.startswith(OPTION):
                    yield f'value->sk_f_{field.name}.sk_tag = 0;'
                elif count == 1:
                    required |= 1 << offset
                else:
                    aliases.append(((1 << count) - 1) << offset)
                offset += count
            yield 'uint64_t seen = 0;'
            yield 'sk_json_keys extra;'
            yield 'size_t extras = 0;'
            yield 'if (!sk_record_take(s, at, SK_LITERAL("}"))) for (;;) {'
            yield '    sk_string key;'
            probes = self.key_probes(fields)
            targets = set()
            if probes:
                yield '#ifndef SK_JSON_RECORD_NO_KEYS'
                yield '    if (s.length - *at >= 3) switch ((unsigned char)s.data[*at + 1]) {'
                for byte, entries in probes.items():
                    yield f'        case {byte}:'
                    for index, token in entries:
                        targets.add(index)
                        yield f'            if (sk_record_take(s, at, {self.literal(token)})) goto field_{index};'
                    yield '            break;'
                yield '    }'
                yield '#endif'
            yield '    if (!sk_record_string(s, at, &key)) return false;'
            yield '    sk_record_space(s, at);'
            yield '    if (!sk_record_take(s, at, SK_LITERAL(":"))) return false;'
            offset = 0
            for f in fields:
                child = self.helpers['decode', f.resolved_type]
                higher = 0
                for key in f.wire_names:
                    prefix = 'else ' if offset else ''
                    bit = f'UINT64_C({1 << offset})'
                    yield f'    {prefix}if (sk_equal(key, {self.literal(key)})) {{'
                    if offset in targets:
                        yield '#ifndef SK_JSON_RECORD_NO_KEYS'
                        yield f'    field_{offset}:'
                        yield '#endif'
                    yield f'        if (seen & {bit}) return false;'
                    lead = ''
                    if higher:
                        yield f'        if (seen & UINT64_C({higher})) {{'
                        yield '            if (!sk_record_skip(s, at, depth + 1)) return false;'
                        yield '        }'
                        lead = 'else '
                    yield f'        {lead}if (!{child}_read(s, at, &value->sk_f_{f.name}, depth + 1)) return false;'
                    yield f'        seen |= {bit};'
                    yield '    }'
                    higher |= 1 << offset
                    offset += 1
            # Known names and the extra set are disjoint, including escaped
            # spellings. Duplicate keys in either group are always errors.
            yield '    else {'
            yield '        if (!sk_json_unique(&extra, extras, key)) return false;'
            yield '        ++extras;'
            yield '        if (!sk_record_skip(s, at, depth + 1)) return false;'
            yield '    }'
            yield '    sk_record_space(s, at);'
            yield '    if (sk_record_take(s, at, SK_LITERAL("}"))) break;'
            yield '    if (!sk_record_take(s, at, SK_LITERAL(","))) return false;'
            yield '    sk_record_space(s, at);'
            yield '}'
            for mask in aliases:
                yield f'if (!(seen & UINT64_C({mask}))) return false;'
            yield f'return (seen & UINT64_C({required})) == UINT64_C({required});'

    def decode(self, kind):
        if kind.startswith(JOINED):
            yield from self.joined(kind, direct=False)
            return
        if kind.startswith(EITHER):
            yield from self.either(kind, direct=False)
            return
        if kind.startswith(OPTION):
            child = self.helpers['decode', kind[len(OPTION):-1]]
            yield 'if (at == SIZE_MAX || sk_equal(nodes[at].sk_f_tag, SK_LITERAL("null"))) {'
            yield '    value->sk_tag = 0;'
            yield '} else {'
            yield '    value->sk_tag = 1;'
            yield f'    return {child}(nodes, at, &value->sk_data.sk_f_Some);'
            yield '}'
            return
        tag, = json_kinds(kind)
        yield 'if (at == SIZE_MAX) return SK_LITERAL("missing");'
        yield 'const sk_json_Node *node = nodes + at;'
        yield f'if (!sk_equal(node->sk_f_tag, SK_LITERAL("{tag}")))'
        yield f'    return sk_concat(SK_LITERAL("expected {tag}, got "), node->sk_f_tag);'
        if kind == NUMBER:
            yield 'value->sk_f_raw = node->sk_f_data;'
        elif kind == 'String':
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
                yield f'    size_t pos = sk_record_member(nodes, at, {self.literal(f.wire_names[0])});'
                for key in f.wire_names[1:]:
                    yield f'    if (pos == SIZE_MAX) pos = sk_record_member(nodes, at, {self.literal(key)});'
                yield f'    sk_string error = {child}(nodes, pos, &value->sk_f_{f.name});'
                yield f'    if (error.length) return sk_concat({label}, error);'
                yield '}'

    def encode(self, kind):
        if kind.startswith(JOINED):
            yield '(void)depth;'
            yield 'sk_record_append(out, value->sk_f_value, true);'
            return
        if kind.startswith(EITHER):
            a, b = (self.helpers['encode', t] for t in _type_parts(kind)[1])
            yield f'if (value->sk_tag) return {b}(out, &value->sk_data.sk_f_Second, depth);'
            yield f'return {a}(out, &value->sk_data.sk_f_First, depth);'
            return
        if kind == NUMBER:
            # A caller can construct this struct directly. Require one whole
            # number, with no whitespace or second token, before emitting it.
            yield '(void)depth;'
            yield 'sk_json_Token n = sk_json_number(value->sk_f_raw, 0);'
            yield 'if (n.sk_f_error.length || (size_t)n.sk_f_next != value->sk_f_raw.length)'
            yield '    return SK_LITERAL("invalid JSON number");'
            yield 'sk_record_append(out, n.sk_f_data, false);'
            return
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
                prefix = member_prefix(f, i)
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

    def array_read(self, fn):
        """Try the current array element without polling or moving a failed cursor.

        Absent means prefix() may still find a complete buffered value. A
        failed decode of this exact span can proceed straight to raw().
        """
        kind = fn.name[len('buffered<'):-1]
        name = self.helpers['decode', kind]
        result = self.c._c_type(fn.resolved_return_type)
        yield f'{result} out = {{0}};'
        yield '#ifdef SK_JSON_STREAM_ARRAY'
        yield 'sk_record_slot slot;'
        yield 'if (sk_json_stream_array(&sk_v_state, &slot)) {'
        yield '    sk_record_mark saved = sk_record_checkpoint();'
        yield '    size_t pos = 0;'
        yield f'    if ({name}_read(slot.span, &pos, &out.sk_data.sk_f_Found.sk_f_part.sk_data.sk_f_Value, slot.depth) &&'
        yield '        sk_valid_text(slot.span.data, pos)) {'
        yield '        out.sk_data.sk_f_Found.sk_f_key = SK_LITERAL("");'
        yield '        out.sk_data.sk_f_Found.sk_f_offset = sk_add(slot.cursor->sk_f_base, (int64_t)slot.start);'
        yield '        slot.frame->sk_f_seen = true;'
        yield '        slot.cursor->sk_f_index = (int64_t)(slot.start + pos);'
        yield '        out.sk_tag = 2;'
        yield '    } else {'
        yield '        sk_record_rollback(saved);'
        yield '        out.sk_tag = 1;'
        yield '    }'
        yield '}'
        yield '#endif'
        yield 'return out;'

    def window(self, fn):
        """The stream also specializes inspect<T>, so share its direct reader.

        Until validation succeeds, byte spans are private to the decoder. No
        callbacks, GC polls or public strings are allowed between checkpoint
        and commit. The ordinary path owns diagnostics on any failure.
        """
        kind = fn.name[len('window<'):-1]
        name = self.helpers['decode', kind]
        yield f'{self.c._c_type(fn.resolved_return_type)} result = {{0}};'
        yield '#if !defined(SK_JSON_RECORD_NO_FAST) && !defined(SK_JSON_STREAM_NO_WINDOW)'
        yield 'if (sk_v_start < 0 || (uint64_t)sk_v_start >= sk_v_data.length || sk_v_limit < 1 ||'
        yield '    sk_v_depth < 0 || sk_v_depth > 64) return result;'
        yield 'size_t start = (size_t)sk_v_start, count = sk_v_data.length - start;'
        yield 'if ((uint64_t)sk_v_limit < count) count = (size_t)sk_v_limit;'
        yield 'sk_string span = sk_subview(sk_v_data, start, count);'
        yield 'sk_record_mark saved = sk_record_checkpoint();'
        yield 'size_t pos = 0;'
        yield f'if ({name}_read(span, &pos, &result.sk_data.sk_f_Read.sk_f_value, (unsigned)sk_v_depth) &&'
        yield '    sk_valid_text(span.data, pos)) {'
        yield '    result.sk_data.sk_f_Read.sk_f_next = (int64_t)(start + pos);'
        yield '    result.sk_tag = 1;'
        yield '} else {'
        yield '    sk_record_rollback(saved);'
        yield '}'
        yield '#endif'
        yield 'return result;'

    def wrapper(self, fn):
        op, kind = self.operation(fn)
        name = self.helpers[op, kind]
        inspect = fn.specialization_of == 'inspect'
        dst = 'result.sk_data.sk_f_Decoded' if inspect else 'result.sk_data.sk_f_Ok'
        yield f'{self.c._c_type(fn.resolved_return_type)} result = {{0}};'
        if op == 'decode':
            yield '#ifndef SK_JSON_RECORD_NO_FAST'
            yield 'sk_record_mark saved = sk_record_checkpoint();'
            if kind in self.fast:
                yield f'if ({self.fast[kind]}(sk_v_source, &{dst})) return result;'
                yield 'sk_record_rollback(saved);'
            yield 'size_t pos = 0;'
            yield f'if ({name}_read(sk_v_source, &pos, &{dst}, 0)) {{'
            yield '    sk_record_space(sk_v_source, &pos);'
            yield '    if (pos == sk_v_source.length) return result;'
            yield '}'
            yield 'sk_record_rollback(saved);'
            yield '#endif'
            parse = self.c._function_symbol(('std', 'json'), 'parse')
            yield f'sk_json_Result doc = {parse}(sk_parent, sk_v_source);'
            read = f'{name}((const sk_json_Node *)doc.sk_f_value.sk_f_tree->data, 0, &{dst})'
            if inspect:
                yield 'if (!doc.sk_f_ok) {'
                yield '    result.sk_tag = 2;'
                yield '    result.sk_data.sk_f_Invalid = doc;'
                yield '    return result;'
                yield '}'
                yield f'sk_string error = {read};'
                yield 'if (error.length) {'
                yield '    result.sk_tag = 1;'
                yield '    result.sk_data.sk_f_Other.sk_f_value = doc.sk_f_value;'
                yield '    result.sk_data.sk_f_Other.sk_f_reason = error;'
                yield '}'
                yield 'return result;'
                return
            yield f'sk_string error = !doc.sk_f_ok ? sk_record_syntax(doc) : {read};'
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
