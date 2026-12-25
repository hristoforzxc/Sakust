import {EditorView} from '@codemirror/view';
import {isolateHistory} from '@codemirror/commands';
import {clearDiagnostic, editorState, showDiagnostic} from './language.js';
import {dispose, execute, frontend, translate} from './compiler.js';
import {fileText, getDraft, initial, registerFile, samples, updateDraft} from './drafts.js';

const el = name => document.getElementById('play-' + name);
const example = el('example'), input = el('input'), args = el('args'), run = el('run');
const status = el('status'), stdout = el('stdout'), stderr = el('stderr'), jump = el('jump'), fix = el('fix');
const stats = el('stats'), version = stats.textContent, origin = el('origin');
const feedback = el('feedback'), selection = el('selection'), tests = el('tests');
const utf8 = new TextEncoder();
const size = value => utf8.encode(value).byteLength;
const startText = 'Нажми «Запустить», чтобы увидеть вывод программы.';
const arrow = origin.querySelector('svg');
let sample, view, job, binary, opening, noticeTimer;

function say(message) {
    const notice = document.getElementById('notice');
    clearTimeout(noticeTimer);
    notice.textContent = message;
    noticeTimer = setTimeout(() => { notice.textContent = ''; }, 4000);
}
function report(message, state = 'idle') {
    status.dataset.state = state;
    status.textContent = message;
}
function resetResult() {
    binary = null;
    stats.textContent = version;
    stdout.textContent = stderr.textContent = feedback.textContent = selection.value = '';
    feedback.hidden = selection.hidden = true;
    el('errbox').hidden = stdout.hidden = el('copy').hidden = el('wasm').hidden = jump.hidden = fix.hidden = true;
    jump.onclick = fix.onclick = null;
    status.parentElement.scrollTop = 0;
    report(startText);
}
function output(out, err, label = 'stderr') {
    stdout.textContent = out;
    stdout.hidden = !out;
    stderr.textContent = err;
    el('errlabel').textContent = label;
    el('errbox').hidden = !err;
    el('copy').hidden = !out && !err;
}
function busy(value) {
    el('check').disabled = el('format').disabled = tests.disabled = value;
    run.classList.toggle('running', value);
    run.querySelector('span').textContent = value ? 'Остановить' : 'Запустить';
    run.title = value ? 'Остановить проверку, сборку или выполнение' : 'Собрать и выполнить программу';
}
function stop() {
    if (!job) return;
    job.abort();
    job = null;
    busy(false);
    report('Остановлено. Можно запустить снова.', 'stopped');
}
function values() {
    return {source: view.state.doc.toString(), input: input.value, args: args.value};
}
function count() {
    const bytes = size(input.value);
    el('count').textContent = bytes + ' / 8192 байт';
    input.setAttribute('aria-invalid', String(bytes > 8192));
    args.setAttribute('aria-invalid', String(!!argumentError()));
}
function argumentError() {
    if (args.value.includes('\0')) return 'Аргументы не могут содержать нулевой байт.';
    if (size(args.value) > 8192) return 'Сократи аргументы до 8192 байт в UTF-8.';
    if (args.value.split('\n').length > 128) return 'Допускается до 128 аргументов.';
}
function position(state) {
    const head = state.selection.main.head;
    const line = state.doc.lineAt(head);
    const col = Array.from(line.text.slice(0, head - line.from)).length + 1;
    el('position').textContent = 'Стр. ' + line.number + ' · Столб. ' + col;
}
function draftState(message) {
    const text = message || (sample.id === 'main' ? 'Новый файл' : 'Исходный пример');
    if (el('draft').textContent !== text) el('draft').textContent = text;
    el('draft').classList.toggle('warning', !!message && message !== 'Черновик сохранён');
}
function changed() {
    stop();
    resetResult();
    count();
    const value = values();
    draftState(updateDraft(sample, value));
    if (size(value.source) > 65536) report('Сократи программу до 64 КиБ в UTF-8.', 'error');
    else if (size(input.value) > 8192) report('Сократи ввод до 8192 байт в UTF-8.', 'error');
    else if (argumentError()) report(argumentError(), 'error');
}
function update(change) {
    if (change.docChanged || change.selectionSet) position(change.state);
    if (change.docChanged) changed();
}
function openSample(next, replaceHash = true) {
    stop();
    opening = null;
    sample = next;
    const draft = getDraft(sample);
    const state = editorState(draft.source, update);
    if (view) view.setState(state);
    else view = new EditorView({state, parent: el('editor')});
    view.scrollDOM.scrollTop = 0;
    const filename = sample.id === 'local' ? sample.label : sample.id.replace(/\.sak$/, '') + '.sak';
    el('name').textContent = el('name').title = filename;
    example.value = sample.id;
    example.title = sample.label;
    el('task').hidden = !sample.exercise;
    el('instructions').open = false;
    if (sample.exercise) {
        const {title, rule, inputs} = sample.exercise;
        el('task-title').textContent = title;
        el('rule').textContent = rule;
        tests.querySelector('span').textContent = 'Запустить тесты · ' + inputs.length;
    }
    input.value = draft.input;
    args.value = draft.args;
    el('args-box').open = !!draft.args;
    origin.href = sample.href || '01-start.html';
    origin.replaceChildren(sample.href ? (sample.href.startsWith('lab.') ? 'К заданию ' : 'К разбору программы ') : 'К первому уроку ', arrow);
    if (replaceHash) history.replaceState(null, '', '#sample-' + sample.id);
    position(state);
    count();
    draftState(draft.state);
    resetResult();
}
function fromHash() {
    const id = location.hash.startsWith('#sample-') && location.hash.slice(8);
    const next = samples.get(id);
    if (next && next !== sample) openSample(next, false);
    else if (!sample) openSample(samples.get('books'), false);
}
function listFile() {
    const file = samples.get('local');
    if (!file) return;
    example.querySelector('[value="local"]')?.remove();
    example.add(new Option(file.label, 'local'), 2);
}
listFile();
fromHash();
window.addEventListener('hashchange', fromHash);
example.onchange = () => openSample(samples.get(example.value));
for (const field of [input, args]) field.oninput = () => { clearDiagnostic(view); changed(); };
el('reset').onclick = () => {
    const original = initial(sample), draft = values();
    if (Object.keys(original).some(key => draft[key] !== original[key]) &&
        !confirm('Вернуть исходный код, ввод и аргументы? Текущий черновик будет заменён.')) return;
    updateDraft(sample, original);
    openSample(sample);
};

function diagnose(result) {
    const errors = {
        source: 'Ошибка в программе', length: 'Сократи программу до 64 КиБ в UTF-8.',
        'c-length': 'После преобразования программа слишком велика. Сократи код.',
        depth: 'Слишком много вложенных выражений. Раздели вычисление на несколько шагов.',
        module: 'Для модуля ' + result.name + ' запусти программу на компьютере.',
        parallel: 'Для многопоточной программы нужен компилятор на компьютере.',
        extern: 'Внешние функции доступны при запуске на компьютере.',
        unsupported: 'В браузере недоступны системные функции ' + (result.imports ?? []).join(', ') + '.',
        init: 'Не удалось загрузить Clang. Проверь распаковку архива и доступную память.',
        compiler: 'Не удалось выполнить компилятор Sakust. Повтори попытку в актуальном браузере.',
        compile: 'Clang не смог собрать WebAssembly.', busy: 'Компилятор занят. Повтори попытку.',
        wasm: 'Программа прервана. Проверь операции и расход памяти.',
        startup: 'Браузер не успел подготовить WebAssembly за 15 секунд. Повтори запуск.',
        timeout: 'Программа работала дольше 3 секунд. Проверь условия циклов.',
        output: 'Вывод превысил 32 КиБ. Сократи число напечатанных строк.',
    };
    report(errors[result.error] || 'Не удалось выполнить программу.', 'error');
    output('', result.diagnostics || '', 'Сообщение компилятора');
    const actions = showDiagnostic(view, result);
    if (actions) {
        jump.hidden = false;
        jump.textContent = 'Строка ' + result.start[0] + ', столбец ' + result.start[1] + ' →';
        jump.onclick = actions.jump;
        if (actions.fix) {
            fix.hidden = false;
            fix.textContent = 'Заменить на ' + result.replacement;
            fix.onclick = () => {
                if (actions.fix()) report('Имя исправлено. Ctrl+Z отменит правку. Проверь программу ещё раз.');
            };
        }
    }
}
function format(formatted) {
    const {doc, selection} = view.state;
    if (doc.toString() === formatted) return report('Код уже отформатирован.', 'ok');
    const head = selection.main.head, row = doc.lineAt(head);
    const lines = formatted.split('\n'), number = Math.min(row.number, lines.length);
    const anchor = lines.slice(0, number - 1).reduce((n, line) => n + line.length + 1, 0) +
        Math.min(head - row.from, lines[number - 1].length);
    view.dispatch({changes: {from: 0, to: doc.length, insert: formatted}, selection: {anchor},
        annotations: isolateHistory.of('full')});
    report('Код отформатирован. Ctrl+Z отменит правку.', 'ok');
}
async function runTests(program, {id, exercise}, signal, progress) {
    const {inputs} = exercise;
    for (const [index, data] of inputs.entries()) {
        const label = `Тест ${index + 1} из ${inputs.length}`;
        progress(label + '…');
        const result = await execute(program, utf8.encode(data), [], signal);
        signal.throwIfAborted();
        if (result.error) {
            diagnose(result);
            stats.textContent = label;
            return;
        }
        const text = JSON.stringify({exercise: id, index, result});
        const verdict = await frontend.request({mode: 'judge', text}, signal);
        signal.throwIfAborted();
        if (verdict.error) return diagnose(verdict);
        if (!verdict.passed) {
            feedback.textContent = verdict.details;
            feedback.hidden = el('copy').hidden = false;
            stats.textContent = 'Пройдено ' + index + ' из ' + inputs.length;
            return report(label + ' · ' + verdict.label, 'error');
        }
    }
    report(`Пройдено ${inputs.length} из ${inputs.length} тестов.`, 'ok');
}
async function start(mode) {
    if (job) return;
    clearDiagnostic(view);
    resetResult();
    const {source, input: stdin, args: argv} = values();
    if (size(source) > 65536) return diagnose({error: 'length'});
    if (mode === 'compile') {
        if (size(stdin) > 8192) { input.focus(); return report('Сократи ввод до 8192 байт в UTF-8.', 'error'); }
        if (argumentError()) {
            el('args-box').open = true;
            args.focus();
            return report(argumentError(), 'error');
        }
    }
    const active = job = new AbortController();
    const signal = active.signal;
    busy(true);
    const progress = message => { if (!signal.aborted) report(message, 'busy'); };
    const started = performance.now();
    try {
        const result = await translate(source, mode === 'tests' ? 'compile' : mode, signal, progress);
        signal.throwIfAborted();
        if (result.error) return diagnose(result);
        if (mode === 'check') return report('Синтаксис и типы проверены. Ошибок нет.', 'ok');
        if (mode === 'format') {
            // The resulting document change is ours. It must remain one undo step.
            job = null;
            busy(false);
            return format(result.formatted);
        }
        binary = result.binary;
        el('wasm').hidden = false;
        if (mode === 'tests') return await runTests(binary, sample, signal, progress);
        progress('Выполняю программу…');
        const execution = await execute(binary, utf8.encode(stdin), argv ? argv.split('\n') : [], signal);
        signal.throwIfAborted();
        const elapsed = Math.round(performance.now() - started);
        stats.textContent = (result.cached ? 'Повторный запуск' : 'Сборка и запуск') + ' · ' + elapsed + ' мс';
        if (execution.error) return diagnose(execution);
        const {code, stdout: out, stderr: err} = execution;
        output(out, err);
        report((out || err ? 'Код выхода ' : 'Нет вывода · код выхода ') + code, code ? 'error' : 'ok');
    } catch (error) {
        if (!signal.aborted) report(error.message || 'Не удалось выполнить команду.', 'error');
    } finally {
        if (job === active) { job = null; busy(false); }
        if (!signal.aborted && matchMedia('(max-width: 52rem)').matches && !view.hasFocus) {
            el('heading').closest('section').scrollIntoView({block: 'nearest'});
        }
    }
}
run.onclick = () => job ? stop() : start('compile');
el('check').onclick = () => start('check');
tests.onclick = () => { if (sample.exercise) start('tests'); };
el('format').onclick = () => start('format');
if (/Mac|iPhone|iPad/.test(navigator.platform)) run.querySelector('kbd').textContent = '⌘ ↵';
document.addEventListener('keydown', event => {
    if (!(event.ctrlKey || event.metaKey) || event.shiftKey || event.altKey || event.isComposing ||
        document.querySelector('dialog[open]')) return;
    if (event.key === 'Enter' || event.code === 'KeyS') {
        event.preventDefault();
        event.stopPropagation();
        if (!event.repeat) (event.key === 'Enter' ? run : el('save')).click();
    }
}, true);
window.addEventListener('pagehide', () => { stop(); dispose(); });

function download(data, type, filename) {
    const url = URL.createObjectURL(new Blob([data], {type}));
    const link = document.createElement('a');
    link.download = filename;
    link.href = url;
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 30000);
}
el('save').onclick = () => download(fileText(sample, view.state.doc.toString()),
    'text/plain;charset=utf-8', el('name').textContent);
el('wasm').onclick = () => {
    if (binary) download(Uint8Array.from(atob(binary), c => c.charCodeAt(0)), 'application/wasm',
        el('name').textContent.replace(/\.sak$/i, '') + '.wasm');
};
el('open').onclick = () => el('upload').click();
el('upload').onchange = async event => {
    const [file] = event.target.files;
    event.target.value = '';
    if (!file) return;
    if (!/\.sak$/i.test(file.name)) return say('Выбери файл с расширением .sak.');
    if (file.size > 65536) return say('Файл больше 64 КиБ. Открой меньший файл.');
    const current = opening = {};
    try {
        const source = new TextDecoder('utf-8', {fatal: true, ignoreBOM: true}).decode(await file.arrayBuffer());
        if (opening !== current) return;
        if (samples.has('local') && !confirm('Заменить ранее открытую копию файла? Сохрани её на диск, если она нужна.')) return;
        const fileSample = registerFile(file.name, source);
        updateDraft(fileSample, initial(fileSample));
        listFile();
        openSample(fileSample);
    } catch { say('Не удалось открыть файл. Проверь, что он сохранён в UTF-8.'); }
};
selection.onblur = () => { selection.hidden = true; };
el('copy').onclick = async () => {
    const text = feedback.textContent || [stdout.textContent, stderr.textContent].filter(Boolean)
        .join(stdout.textContent.endsWith('\n') ? '' : '\n');
    try {
        await navigator.clipboard.writeText(text);
        say('Результат скопирован');
    } catch {
        // A manual selection must also include both streams, with no UI labels.
        selection.value = text;
        selection.hidden = false;
        selection.focus();
        selection.select();
        say('Скопируй выделенный текст через меню или сочетанием клавиш.');
    }
};

// A fast selection during a slow script download must not be lost at startup.
el('controls').disabled = false;
