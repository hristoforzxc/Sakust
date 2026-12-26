const get = id => document.getElementById(id);
const query = get('query');
const content = get('messages');
const file = get('file');
const summary = get('summary');
const list = get('hits');
const example = content.value;
const worker = new Worker('./worker.mjs', { type: 'module' });
let id = 0;
let pending = '';

const chunkSize = 1024 * 1024;
const progress = get('progress');
let reading;

function stopReading(cancel = true) {
  if (cancel && reading) worker.postMessage({ id: reading.id, cancel: true });
  reading = undefined;
  progress.hidden = true;
  get('run').textContent = 'Найти';
  get('run').disabled = false;
}
function showError(reason) {
  stopReading();
  summary.textContent = reason;
  summary.classList.add('error');
  get('time').textContent = '';
  list.replaceChildren();
}
async function sendBlock(task) {
  // WebKit can fail to read a cloned File in a blob worker under file://.
  // Transfer one slice at a time, waiting for the worker before reading more.
  try {
    const { file, offset } = task;
    const end = Math.min(offset + chunkSize, file.size);
    const buffer = await file.slice(offset, end).arrayBuffer();
    if (task !== reading) return;
    if (buffer.byteLength !== end - offset) throw new Error('Short read');
    task.offset = end;
    worker.postMessage({ id: task.id, buffer, query: pending, final: end === file.size }, [buffer]);
  } catch {
    if (task === reading) showError('Не удалось прочитать файл. Выбери его ещё раз.');
  }
}
function run() {
  stopReading();
  const selected = file.files[0];
  id++;
  pending = query.value;
  if (!pending) {
    showError('Введи текст для поиска.');
    query.focus();
    return;
  }
  summary.classList.remove('error');
  summary.textContent = 'Ищу сообщения…';
  list.replaceChildren();
  get('time').textContent = '';
  if (!selected) {
    if (content.value.length > 8 * chunkSize) return showError('Вставь до 8 МиБ текста или выбери файл.');
    get('run').disabled = true;
    worker.postMessage({ id, text: content.value, query: pending });
    return;
  }
  get('run').textContent = 'Стоп';
  progress.max = selected.size || 1;
  progress.value = 0;
  progress.hidden = selected.size <= chunkSize;
  reading = { id, file: selected, offset: 0 };
  sendBlock(reading);
}
worker.addEventListener('message', ({ data }) => {
  if (data.id !== id) return;
  if (data.error) return showError(data.error);
  if (data.next) {
    if (!reading) return;
    progress.value = reading.offset;
    sendBlock(reading);
    return;
  }
  stopReading(false);
  const { hits, count, lines } = data.result;
  summary.textContent = 'Найдено ' + count + ' из ' + lines;
  get('time').textContent = data.ms.toLocaleString('ru', { maximumFractionDigits: 2 }) + ' мс';
  const rows = document.createDocumentFragment();
  for (const [line, message] of hits) {
    const item = document.createElement('li');
    const num = document.createElement('span');
    num.textContent = String(line).padStart(2, '0');
    const body = document.createElement('div');
    const match = document.createElement('mark');
    const index = message.indexOf(pending);
    match.textContent = pending;
    body.append(message.slice(0, index), match, message.slice(index + pending.length));
    item.append(num, body);
    rows.append(item);
  }
  list.replaceChildren(rows);
});
worker.addEventListener('error', () => showError('Не удалось загрузить модуль. Проверь сборку и открой страницу через HTTP.'));
get('search').addEventListener('submit', event => {
  event.preventDefault();
  if (reading && pending === query.value) {
    id++;
    stopReading();
    summary.textContent = 'Поиск остановлен';
  } else run();
});
query.addEventListener('input', () => {
  if (reading) get('run').textContent = pending === query.value ? 'Стоп' : 'Найти';
});
file.addEventListener('change', () => {
  const selected = file.files[0];
  content.hidden = !!selected;
  get('filename').textContent = selected?.name || '';
  run();
});
get('reset').addEventListener('click', () => {
  file.value = '';
  get('filename').textContent = '';
  content.hidden = false;
  content.value = example;
  query.value = 'чай';
  run();
});
run();
