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

function showError(reason) {
  summary.textContent = reason;
  summary.classList.add('error');
  get('time').textContent = '';
  list.replaceChildren();
  get('run').disabled = false;
}
async function run() {
  const selected = file.files[0];
  const request = ++id;
  if (selected && selected.size > 8 * 1024 * 1024) {
    showError('Выбери файл размером до 8 МиБ.');
    return;
  }
  pending = query.value;
  if (!pending) {
    showError('Введи текст для поиска.');
    query.focus();
    return;
  }
  get('run').disabled = true;
  summary.classList.remove('error');
  summary.textContent = 'Ищу сообщения…';
  list.replaceChildren();
  get('time').textContent = '';
  if (!selected) {
    worker.postMessage({ id: request, text: content.value, query: pending });
    return;
  }
  // Read the file in the page that received it. A blob worker under file://
  // cannot reliably open a cloned File in WebKit. Transfer the backing store.
  try {
    const buffer = await selected.arrayBuffer();
    if (request === id) worker.postMessage({ id: request, buffer, query: pending }, [buffer]);
  } catch {
    if (request === id) showError('Не удалось прочитать файл. Выбери его ещё раз.');
  }
}
worker.addEventListener('message', ({ data }) => {
  if (data.id !== id) return;
  if (data.error) return showError(data.error);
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
  get('run').disabled = false;
});
worker.addEventListener('error', () => showError('Не удалось загрузить модуль. Проверь сборку и открой страницу через HTTP.'));
get('search').addEventListener('submit', event => { event.preventDefault(); run(); });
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
