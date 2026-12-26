import { loadSakust, SakustError } from './build/sync.mjs';
import { encodeEvents } from './records.mjs';

const get = selector => document.querySelector(selector);
const chats = [...document.querySelectorAll('#chats button')];
const names = chats.map(button => button.querySelector('strong').textContent);
const empty = () => new Uint8Array(8 * chats.length);
const block = 1024 * 1024;
let api, snapshot, pending, loading;
let selected = 0;
let previous = [];

function number(chat) {
  return new DataView(snapshot.buffer, snapshot.byteOffset).getUint32(8 * chat, true);
}

function message(title, detail, error = false) {
  get('#status').textContent = title;
  get('#reason').textContent = detail;
  get('#feedback').toggleAttribute('data-error', error);
}

function failure(error) {
  if (!(error instanceof SakustError && error.status === 3)) return 'Не удалось обработать данные.';
  const gap = /^gap in chat (\d+) at event (\d+), expected (\d+)$/.exec(error.message);
  if (gap) return `В чате «${names[+gap[1]]}» пропущено событие №${gap[3]}.`;
  if (error.message === 'incomplete event') return 'Последняя запись короче 16 байтов.';
  if (error.message.startsWith('invalid unread')) return 'Число непрочитанных превышает номер события.';
  if (error.message.startsWith('invalid event')) return 'Проверь номер чата, номер события, тип и длину сообщения.';
  return 'Проверь формат данных.';
}

function controls() {
  const busy = Boolean(loading);
  const last = number(selected);
  for (const item of document.querySelectorAll('button, input')) item.disabled = busy;
  get('#receive').disabled = busy || last === 0xffffffff;
  get('#read').disabled = busy || last === 0xffffffff || !api.unread(snapshot, selected);
  get('#repeat').disabled = busy || !previous[selected];
  get('#gap').disabled = busy || last > 0xffffffff - 3;
  get('#repair').hidden = !pending || busy;
  get('#stop').disabled = false;
  get('#stop').hidden = !busy;
  get('progress').hidden = !busy;
}

function paint() {
  let total = 0;
  const rows = get('#bytes');
  rows.replaceChildren();
  chats.forEach((button, chat) => {
    const count = api.unread(snapshot, chat);
    total += count;
    button.setAttribute('aria-pressed', String(chat === selected));
    button.setAttribute('aria-label', `${names[chat]}, событие ${number(chat)}, непрочитанных ${count}`);
    button.querySelector('small').textContent = `Событие №${number(chat)}`;
    const badge = button.querySelector('b');
    badge.textContent = count;
    badge.toggleAttribute('data-empty', !count);
    const row = rows.insertRow();
    const title = document.createElement('th');
    title.scope = 'row';
    title.textContent = names[chat];
    row.append(title);
    for (const start of [8 * chat, 8 * chat + 4]) {
      const field = snapshot.subarray(start, start + 4);
      row.insertCell().textContent = Array.from(field, b => b.toString(16).padStart(2, '0')).join(' ');
    }
  });
  get('#current').textContent = names[selected];
  get('#total').textContent = total;
  controls();
}

function reset() {
  const rows = [[0, 1, 0, 32], [0, 2, 0, 51], [1, 1, 0, 21], [2, 1, 0, 9], [2, 2, 1, 27], [2, 3, 2, 0]];
  snapshot = api.apply_batch(empty(), encodeEvents(rows), chats.length, true);
  previous = chats.map((_, i) => rows.findLast(row => row[0] === i));
  selected = 0;
  pending = null;
  paint();
  message('Принято 6 событий', 'В чате «Поход» два непрочитанных сообщения. Следующим придёт событие №3.');
}

function deliver(action) {
  const next = number(selected) + 1;
  const before = api.unread(snapshot, selected);
  const incoming = n => [selected, n, 0, 48];
  let rows;
  if (action === 'gap') rows = [incoming(next), incoming(next + 2)];
  else if (action === 'repair') rows = pending;
  else if (action === 'repeat') rows = [previous[selected]];
  else if (action === 'read') rows = [[selected, next, 2, 0]];
  else rows = [incoming(next)];
  pending = null;
  try {
    const updated = api.apply_batch(snapshot, encodeEvents(rows), chats.length, true);
    const after = api.unread(updated, selected);
    snapshot = updated;
    previous[selected] = rows.at(-1);
    const title = {
      receive: `Принято сообщение №${next}`, read: 'Все сообщения прочитаны',
      repeat: `Повтор №${rows[0][1]} пропущен`, repair: 'Порядок восстановлен',
    }[action];
    message(title, (action === 'repair' ? `Доставлены №${next}, ${next + 1} и ${next + 2}. ` : '') +
            `Непрочитанных в чате «${names[selected]}» было ${before}, стало ${after}.`);
  } catch (error) {
    if (action === 'gap' && error instanceof SakustError && error.status === 3 && error.message.startsWith('gap ')) {
      pending = [rows[0], incoming(next + 1), rows[1]];
      message(`Пропущено событие №${next + 1}`,
              `Пришли №${next} и ${next + 2}. Библиотека отклонила оба события. Счётчики сохранились.`, true);
    } else message('Доставка отменена', failure(error), true);
  }
  paint();
  if (action === 'repair') get('#receive').focus();
}

// A canceled read may still resolve. Only the current operation may publish
// a complete snapshot or change progress. One block fits 65,536 events.
async function openFile(file, isSnapshot) {
  if (!file || loading) return;
  pending = null;
  const job = loading = {};
  const progress = get('progress');
  progress.max = file.size || 1;
  progress.value = 0;
  controls();
  message('Читаю файл…', file.name);
  let offset = 0;
  try {
    let state = empty();
    if (isSnapshot) {
      if (file.size !== state.length) {
        message('Снимок не загружен', 'Для трёх чатов нужны ровно 24 байта.', true);
        return;
      }
      const data = new Uint8Array(await file.arrayBuffer());
      if (job !== loading) return;
      state = api.apply_batch(data, new Uint8Array(), chats.length, true);
    } else {
      while (offset < file.size) {
        const bytes = new Uint8Array(await file.slice(offset, offset + block).arrayBuffer());
        if (job !== loading) return;
        if (bytes.length !== Math.min(file.size - offset, block)) throw new Error('Short read');
        state = api.apply_batch(state, bytes, chats.length, true);
        offset += bytes.length;
        progress.value = offset;
      }
    }
    snapshot = state;
    previous = [];
    message(isSnapshot ? 'Снимок открыт' : `Обработано событий — ${file.size / 16}`,
            `Счётчики загружены из файла «${file.name}».`);
  } catch (error) {
    if (job === loading) message('Счётчики сохранены без изменений',
        (isSnapshot ? '' : `Блок со смещения ${offset}. `) + failure(error), true);
  } finally {
    if (job === loading) {
      loading = null;
      paint();
    }
  }
}

get('#stop').onclick = () => {
  loading = null;
  controls();
  message('Чтение остановлено', 'Счётчики остались прежними.');
};
for (const id of ['events', 'snapshot']) {
  get('#' + id).onchange = event => {
    const [file] = event.target.files;
    event.target.value = '';
    openFile(file, id === 'snapshot');
  };
}
get('#save').onclick = () => {
  const link = document.createElement('a');
  link.href = URL.createObjectURL(new Blob([snapshot], { type: 'application/octet-stream' }));
  link.download = 'sakust-chats.bin';
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(link.href), 30000);
};
chats.forEach((button, i) => {
  button.onclick = () => {
    if (i === selected) return;
    selected = i;
    pending = null;
    paint();
    const last = number(i);
    message(`Непрочитанных — ${api.unread(snapshot, i)}`, last === 0xffffffff
      ? 'Достигнут максимальный номер U32. Для новых событий нужен новый журнал.'
      : `Чат «${names[i]}» ждёт событие №${last + 1}.`);
  };
});
for (const action of ['receive', 'read', 'repeat', 'gap', 'repair']) {
  get('#' + action).onclick = () => deliver(action);
}
get('#reset').onclick = reset;
try {
  api = await loadSakust();
  reset();
} catch {
  message('Не удалось загрузить библиотеку', 'Открой автономный HTML в браузере с поддержкой WebAssembly.', true);
}
