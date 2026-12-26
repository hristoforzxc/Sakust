import { loadSakust } from './build/search.mjs';
import { TranscriptSearch } from './stream.mjs';

const openLibrary = loadSakust;
let api, active;
self.addEventListener('message', async ({ data: { id, buffer, text, query, final, cancel } }) => {
  if (cancel) {
    if (active?.id === id) active = undefined;
    return;
  }
  try {
    api ??= openLibrary().catch(error => { api = undefined; throw error; });
    const search = await api;
    if (!buffer) {
      active = undefined;
      const data = new TextEncoder().encode(text);
      if (data.length > 8 * 1024 * 1024) throw new Error('Вставь до 8 МиБ текста или выбери файл.');
      const start = performance.now();
      const result = JSON.parse(search.search(data, query, 20n));
      self.postMessage({ id, result, ms: performance.now() - start });
      return;
    }
    if (active?.id !== id) active = { id, scan: new TranscriptSearch(search, query), ms: 0 };
    const start = performance.now();
    active.scan.write(new Uint8Array(buffer));
    const result = final ? active.scan.finish() : null;
    active.ms += performance.now() - start;
    if (final) {
      self.postMessage({ id, result, ms: active.ms });
      active = undefined;
    } else self.postMessage({ id, next: true });
  } catch (error) {
    active = undefined;
    self.postMessage({ id, error: error.message });
  }
});
