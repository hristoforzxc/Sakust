import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import onig from 'vscode-oniguruma';
import tm from 'vscode-textmate';
import { highlight } from '../../../tools/book/highlight.mjs';
import { esc } from '../../../site/views.mjs';

await onig.loadWASM(readFileSync(new URL(import.meta.resolve('vscode-oniguruma/release/onig.wasm'))));
const raw = JSON.parse(readFileSync(new URL('../sakust.tmLanguage.json', import.meta.url), 'utf8'));
const registry = new tm.Registry({
    onigLib: Promise.resolve(onig),
    loadGrammar: async name => name === raw.scopeName ? raw : null,
});
const grammar = await registry.loadGrammar('source.sakust');
function tokens(line, previous = tm.INITIAL) {
    const result = grammar.tokenizeLine(line, previous);
    const scope = name => result.tokens.filter(t => t.scopes.at(-1) === name + '.sakust')
        .map(t => line.slice(t.startIndex, t.endIndex));
    return { scope, stack: result.ruleStack };
}

const sample = 'let s = f"ёж😀 {{copy}} {Point{label: "}", n: 7}.n /* } */ + 3} {f"€{price(2)}"} <&>";';
const { scope } = tokens(sample);
assert.deepEqual(scope('punctuation.section.interpolation.begin'), ['{', '{', '{']);
assert.deepEqual(scope('punctuation.section.interpolation.end'), ['}', '}', '}']);
assert.deepEqual(scope('constant.character.escape'), ['{{', '}}']);
assert.deepEqual(scope('constant.numeric'), ['7', '3', '2']);
assert.deepEqual(scope('entity.name.function'), ['price']);
assert.deepEqual(scope('storage.type.string'), ['f', 'f']);
assert.deepEqual(scope('invalid.illegal.brace'), []);
const escaped = 'f"\\n\\t\\r\\\\\\" {{{1}}} \\z }"';
assert.deepEqual(tokens(escaped).scope('constant.character.escape'), ['\\n', '\\t', '\\r', '\\\\', '\\"', '{{', '}}']);
assert.deepEqual(tokens(escaped).scope('invalid.illegal.escape'), ['\\z']);
assert.deepEqual(tokens(escaped).scope('invalid.illegal.brace'), ['}']);
const map = 'f"{lookup({"a": Cell{value: "{x}"}}, "a")} {true}"';
assert.deepEqual(tokens(map).scope('constant.language'), ['true']);
assert.deepEqual(tokens(map).scope('punctuation.section.interpolation.end'), ['}', '}']);
const plain = 'let off = "not {true}"; suffixf"{false}"; // f"{3}"';
assert.deepEqual(tokens(plain).scope('constant.language'), []);
assert.deepEqual(tokens(plain).scope('punctuation.section.interpolation.begin'), []);
const block = tokens('/* f"{false}"');
assert.deepEqual(tokens('true */ true', block.stack).scope('constant.language'), ['true']);
const incomplete = ['f"', 'f"{', 'f"{f"{Node{', 'f"{ /* comment', 'f"{ "unterminated', 'f"{ // comment'];
for (const line of incomplete) {
    const next = tokens('let ok = true;', tokens(line).stack);
    assert.deepEqual(next.scope('storage.modifier'), ['let'], line);
    assert.deepEqual(next.scope('constant.language'), ['true'], line);
}
registry.dispose();

// Copying highlighted examples must preserve every byte of the source.
for (const prefix of ['tok-', '']) {
    const render = text => highlight(text, esc, prefix);
    const span = (type, text) => '<span class="' + prefix + type + '">' + esc(text) + '</span>';
    for (const text of [sample, escaped, map, plain, '/* f"{true}"\n*/ 12', ...incomplete]) {
        const html = render(text);
        assert.equal(html.replace(/<span class="(?:tok-)?(?:type|number|string|comment|keyword)">|<\/span>/g, ''), esc(text));
    }
    const html = render(sample);
    assert.ok(html.includes(span('string', 'ёж😀 {{copy}} ')));
    assert.ok(html.includes(span('type', 'Point') + '{label: ' + span('string', '"}"')));
    assert.ok(html.includes(span('comment', '/* } */') + ' + ' + span('number', '3') + span('keyword', '}')));
    assert.ok(html.includes('price(' + span('number', '2') + ')' + span('keyword', '}')));
    assert.ok(render(map).includes(span('keyword', 'true')));
    assert.ok(!render(plain).includes(span('keyword', '{')));
    for (const line of incomplete) assert.ok(render(line + '\r\nlet ok = true;').includes(span('keyword', 'let')));
}
console.log('PASS Sakust interpolation in TextMate, the course website and the offline book');
