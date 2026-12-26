import {EditorState, StateEffect, StateField} from '@codemirror/state';
import {Decoration, EditorView, highlightActiveLine, highlightActiveLineGutter, keymap, lineNumbers, showTooltip, ViewPlugin} from '@codemirror/view';
import {bracketMatching, HighlightStyle, indentOnInput, indentUnit, StreamLanguage, syntaxHighlighting, syntaxTree} from '@codemirror/language';
import {defaultKeymap, history, historyKeymap, isolateHistory} from '@codemirror/commands';
import {autocompletion, closeBrackets, closeBracketsKeymap, completionKeymap} from '@codemirror/autocomplete';
import {search, searchKeymap} from '@codemirror/search';
import {tags} from '@lezer/highlight';
import {frontend} from './compiler.js';

const keywords = new Set('func pub import let var return if else while for in break continue struct enum match extern defer'.split(' '));
// Each f-string frame is either literal text (-1) or the nesting depth of
// braces inside an expression. A malformed literal ends at the next line.
const language = StreamLanguage.define({
    name: 'sakust',
    startState: () => ({comment: false, raw: false, depth: 0, frames: []}),
    copyState: state => ({...state, frames: state.frames.slice()}),
    token(stream, state) {
        if (state.raw) {
            state.raw = !stream.match(/^.*?"""/);
            if (state.raw) stream.skipToEnd();
            return 'string';
        }
        const frames = state.frames;
        if (stream.sol() && frames.length) {
            frames.length = 0;
            state.comment = false;
        }
        const top = frames.length - 1;
        if (!state.comment && frames[top] === -1) {
            if (stream.match(/^(?:[^{}"\\]|\\.|\{\{|\}\})+/)) return 'string';
            const ch = stream.next();
            if (ch === '{') { frames[top] = 0; return 'specialBrace'; }
            if (ch === '"') frames.pop();
            return 'string';
        }
        if (state.comment || stream.match('/*')) {
            state.comment = !stream.match(/^.*?\*\//);
            if (state.comment) stream.skipToEnd();
            return 'comment';
        }
        if (stream.eatSpace()) return null;
        if (stream.match('//')) { stream.skipToEnd(); return 'comment'; }
        if (stream.match('"""')) { state.raw = true; return 'string'; }
        if (stream.match('f"')) { frames.push(-1); return 'string'; }
        if (stream.match(/^"(?:[^"\\]|\\.)*"?/)) return 'string';
        if (stream.match(/^\d+(?:\.\d+)?(?:[Ee][+-]?\d+)?/)) return 'number';
        if (stream.match(/^[A-Za-z_]\w*/)) {
            const word = stream.current();
            if (keywords.has(word)) return 'keyword';
            if (/^(true|false)$/.test(word)) return 'bool';
            if (/^[A-Z]/.test(word)) return 'typeName';
            return stream.match(/^\s*\(/, false) ? 'callName' : 'variableName';
        }
        const ch = stream.next();
        if (frames.length) {
            if (ch === '{') frames[top]++;
            if (ch === '}' && frames[top]-- === 0) return 'specialBrace';
        } else if ('{[('.includes(ch)) state.depth++;
        else if ('}])'.includes(ch)) state.depth = Math.max(0, state.depth - 1);
        return null;
    },
    indent(state, after, context) {
        if (state.comment || state.raw) return null;
        return Math.max(0, state.depth - Number(/^\s*[}\])]/.test(after))) * context.unit;
    },
    tokenTable: {callName: tags.function(tags.variableName), specialBrace: tags.special(tags.brace)},
    languageData: {
        commentTokens: {line: '//', block: {open: '/*', close: '*/'}},
        closeBrackets: {brackets: ['(', '[', '{', '"']},
        indentOnInput: /^\s*[}\])]$/,
    },
});
const style = HighlightStyle.define([
    {tag: [tags.keyword, tags.special(tags.brace)], class: 'tok-keyword'},
    {tag: tags.function(tags.variableName), class: 'tok-call'},
    {tag: tags.typeName, class: 'tok-type'}, {tag: tags.string, class: 'tok-string'},
    {tag: [tags.number, tags.bool], class: 'tok-number'}, {tag: tags.comment, class: 'tok-comment'},
]);
const kinds = {3: 'function', 5: 'property', 6: 'variable', 13: 'enum', 14: 'keyword', 20: 'constant', 22: 'class'};
// CodeMirror indexes UTF-16 units. SourceFile counts Unicode code points
// and the compiler strips an optional UTF-8 BOM from the source file.
function cursorRequest(mode, doc, pos) {
    const raw = doc.toString();
    const text = raw.replace(/^\uFEFF/, '');
    const offset = Array.from(raw.slice(raw.length - text.length, pos)).length;
    return frontend.request({mode, text, offset});
}
async function complete(context) {
    const word = context.matchBefore(/[a-zA-Z_]\w*/);
    const from = word?.from ?? context.pos;
    const {doc} = context.state;
    if (!context.explicit && (!frontend.ready || (!word && !/[.:]/.test(doc.sliceString(Math.max(0, from - 1), from))))) return null;
    if (/comment|string/i.test(syntaxTree(context.state).resolveInner(context.pos, -1).name)) return null;
    if (doc.length > 65536) return null;
    try {
        const result = await cursorRequest('complete', doc, context.pos);
        if (context.aborted || !result.items?.length) return null;
        return {from, options: result.items.map(({label, detail, kind}) => ({label, detail, type: kinds[kind]})),
            validFor: /^\w*$/};
    } catch { return null; } // Completion is optional. Explicit compilation reports loading errors.
}

const signature = StateEffect.define();
const signatureTip = StateField.define({
    create: () => null,
    update(value, tr) {
        if (tr.docChanged || tr.selection) value = null;
        for (const effect of tr.effects) if (effect.is(signature)) value = effect.value;
        return value;
    },
    provide: field => showTooltip.from(field),
});
function signatureNode({label, parameters}, active) {
    const dom = document.createElement('div');
    dom.className = 'cm-sak-signature';
    dom.setAttribute('role', 'status');
    const current = parameters[active]?.label;
    const start = current ? label.indexOf(current, label.indexOf('(') + 1) : -1;
    if (start < 0) dom.textContent = label;
    else {
        const mark = document.createElement('strong');
        mark.textContent = current;
        dom.append(label.slice(0, start), mark, label.slice(start + current.length));
    }
    return {dom};
}
const signatures = ViewPlugin.fromClass(class {
    constructor(view) {
        this.view = view;
        this.serial = 0;
    }
    cancel() {
        clearTimeout(this.timer);
        this.serial++;
        this.tracking = false;
    }
    destroy() { this.cancel(); }
    update(update) {
        if (!update.view.hasFocus) { this.cancel(); return; }
        if (!update.docChanged && !update.selectionSet) return;
        const {doc, selection} = update.state;
        const {head, empty} = selection.main;
        const trigger = update.docChanged && head && '(,'.includes(doc.sliceString(head - 1, head));
        if (empty && (this.tracking || trigger)) this.request(false);
        else this.cancel();
    }
    request(explicit) {
        this.cancel();
        const {view, serial} = this;
        const {doc, selection} = view.state;
        const {head, empty} = selection.main;
        if (!empty || doc.length > 65536) return false;
        this.tracking = true;
        this.timer = setTimeout(async () => {
            // Do not abort the shared compiler. Other requests may still need it.
            let help;
            try { ({help} = await cursorRequest('signature', doc, head)); }
            catch { /* Loading failures are reported by the explicit check command. */ }
            if (serial !== this.serial || !view.hasFocus || view.state.doc !== doc ||
                view.state.selection.main.head !== head) return;
            const info = help?.signatures[help.activeSignature];
            this.tracking = !!info;
            view.dispatch({effects: signature.of(info ? {pos: head, above: true,
                create: () => signatureNode(info, help.activeParameter)} : null)});
        }, explicit ? 0 : 120);
        return true;
    }
    dismiss() {
        if (!this.tracking && !this.view.state.field(signatureTip)) return false;
        this.cancel();
        this.view.dispatch({effects: signature.of(null)});
        return true;
    }
});

const diagnostic = StateEffect.define();
const marks = StateField.define({
    create: () => Decoration.none,
    update(value, transaction) {
        if (transaction.docChanged) value = Decoration.none;
        for (const effect of transaction.effects) if (effect.is(diagnostic)) value = effect.value;
        return value;
    },
    provide: field => EditorView.decorations.from(field),
});
export function showDiagnostic(view, result) {
    const {doc} = view.state;
    const at = ([row, col]) => {
        const line = doc.line(row);
        const bom = Number(row === 1 && line.text.startsWith('\uFEFF'));
        return line.from + Array.from(line.text).slice(0, col - 1 + bom).join('').length;
    };
    if (!result.start || !/(^|\/)main\.sak$/.test(result.path)) return null;
    const from = at(result.start), to = Math.max(from, at(result.end));
    const ranges = [Decoration.line({class: 'cm-sak-error-line'}).range(doc.lineAt(from).from)];
    if (from < to) ranges.push(Decoration.mark({class: 'cm-sak-error', attributes: {title: result.message}}).range(from, to));
    view.dispatch({effects: diagnostic.of(Decoration.set(ranges, true))});
    const identifier = /^[A-Za-z_]\w*$/;
    const replacement = result.replacement;
    const canFix = typeof replacement === 'string' && identifier.test(replacement) && identifier.test(doc.sliceString(from, to));
    return {
        jump() {
            if (view.state.doc !== doc) return;
            view.dispatch({selection: {anchor: from, head: to}, effects: EditorView.scrollIntoView(from, {y: 'center'})});
            view.focus();
        },
        fix: canFix ? () => {
            if (view.state.doc !== doc) return false;
            view.dispatch({changes: {from, to, insert: replacement}, selection: {anchor: from + replacement.length},
                annotations: isolateHistory.of('full'), scrollIntoView: true});
            view.focus();
            return true;
        } : null,
    };
}
export function clearDiagnostic(view) {
    if (view.state.field(marks).size) view.dispatch({effects: diagnostic.of(Decoration.none)});
}

const phrases = EditorState.phrases.of({
    Find: 'Искать', Replace: 'Заменить на', next: 'Далее', previous: 'Назад', all: 'Все',
    'match case': 'С учётом регистра', regexp: 'Рег. выражение', 'by word': 'Слово целиком',
    replace: 'Заменить', 'replace all': 'Заменить всё', close: 'Закрыть', 'Go to line': 'К строке', go: 'Перейти',
    'current match': 'Совпадение', 'on line': 'в строке', 'No matching completions': 'Нет подсказок',
    'Completions': 'Подсказки', 'replaced $ matches': 'Заменено совпадений — $',
    'replaced match on line $': 'Заменено в строке $',
});

export function editorState(doc, onUpdate) {
    return EditorState.create({doc, extensions: [
        phrases, language, syntaxHighlighting(style), lineNumbers(), highlightActiveLineGutter(), highlightActiveLine(),
        history(), indentUnit.of('    '), EditorState.tabSize.of(4), bracketMatching(), indentOnInput(), closeBrackets(),
        autocompletion({override: [complete], activateOnTypingDelay: 220, defaultKeymap: false}),
        search({top: true}), marks, signatureTip, signatures,
        EditorView.focusChangeEffect.of((_, focused) => focused ? null : signature.of(null)),
        keymap.of([{key: 'Mod-Shift-Space', run: view => view.plugin(signatures).request(true)},
            {key: 'Escape', run: view => view.plugin(signatures).dismiss()},
            ...completionKeymap, ...closeBracketsKeymap, ...searchKeymap, ...historyKeymap, ...defaultKeymap]),
        EditorView.contentAttributes.of({'aria-label': 'Код программы на Sakust', spellcheck: 'false', autocapitalize: 'off',
            autocorrect: 'off', translate: 'no'}),
        EditorView.updateListener.of(onUpdate), EditorView.lineWrapping,
    ]});
}
