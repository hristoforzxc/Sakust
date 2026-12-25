// Every example has its own record. Keep a tab-local copy even when disk storage
// is blocked, full or has changed in another tab since we opened the document.
const prefix = 'sakust:play:1:';
const records = new Map();
// A different example may be visible when the student leaves the editor.
const unsaved = new Set();
function confirmExit(event) {
    event.preventDefault();
    event.returnValue = true;
}
function track(id, pending) {
    if (pending) unsaved.add(id);
    else unsaved.delete(id);
    if (unsaved.size) window.addEventListener('beforeunload', confirmExit);
    else window.removeEventListener('beforeunload', confirmExit);
}
export const samples = new Map(PLAY_SAMPLES.map(sample => [sample.id, sample]));

export function initial(sample) {
    return {source: sample.source, input: sample.input.replace(/\r\n?/g, '\n'), args: (sample.args ?? []).join('\n')};
}
function valid(data) {
    return data && ['source', 'input', 'args'].every(key => typeof data[key] === 'string');
}
function read(id) {
    if (records.has(id)) return records.get(id);
    const record = {saved: null, value: null, state: ''};
    try {
        record.saved = localStorage.getItem(prefix + id);
        const data = JSON.parse(record.saved);
        if (valid(data)) {
            record.value = data;
            record.state = 'Черновик сохранён';
        }
    } catch { record.state = 'Хранилище недоступно'; }
    records.set(id, record);
    return record;
}
export function getDraft(sample) {
    const record = read(sample.id);
    return {...(record.value || initial(sample)), state: record.state};
}
export function updateDraft(sample, value) {
    const record = read(sample.id);
    const original = initial(sample);
    const isFile = sample.id === 'local';
    const modified = Object.keys(original).some(key => value[key] !== original[key]);
    record.value = isFile ? {...value, file: sample.label, original: sample.original} : modified ? value : null;
    const key = prefix + sample.id;
    const next = record.value ? JSON.stringify(record.value) : null;
    try {
        const current = localStorage.getItem(key);
        if (current !== record.saved) {
            track(sample.id, modified && current !== next);
            return record.state = 'Другая вкладка изменила копию. Скачай код.';
        }
        if (next === null) localStorage.removeItem(key);
        else localStorage.setItem(key, next);
        record.saved = next;
        track(sample.id, false);
        return record.state = next ? 'Черновик сохранён' : '';
    } catch {
        const pending = modified && record.saved !== next;
        track(sample.id, pending);
        return record.state = pending ? 'Не сохранено. Скачай код.' : 'Хранилище недоступно';
    }
}
// Keep CodeMirror offsets independent of the original byte representation.
// Older drafts stored a normalized string in original, which still works.
export function registerFile(name, original) {
    const source = original.replace(/^\uFEFF/, '').replace(/\r\n?/g, '\n');
    const sample = {id: 'local', label: name, original, source, input: ''};
    samples.set(sample.id, sample);
    return sample;
}
export function fileText(sample, source) {
    if (sample.id !== 'local') return source;
    const {original} = sample;
    if (source === sample.source) return original;
    const bom = original.startsWith('\uFEFF') ? '\uFEFF' : '';
    const crlf = original.includes('\r\n') && !/[\r\n]/.test(original.replaceAll('\r\n', ''));
    return bom + (crlf ? source.replaceAll('\n', '\r\n') : source);
}
const local = read('local').value;
if (typeof local?.file === 'string' && typeof local.original === 'string') registerFile(local.file, local.original);
