import { loadSakust } from './build/search.mjs';

const openLibrary = loadSakust;
let api;
self.addEventListener('message', async ({ data: { id, buffer, text, query } }) => {
  try {
    api ??= openLibrary().catch(error => { api = undefined; throw error; });
    const search = await api;
    const data = buffer ? new Uint8Array(buffer) : new TextEncoder().encode(text);
    if (data.length > 8 * 1024 * 1024) throw new Error('В этом примере можно искать в тексте до 8 МиБ.');
    const start = performance.now();
    const result = JSON.parse(search.search(data, query, 20n));
    self.postMessage({ id, result, ms: performance.now() - start });
  } catch (error) {
    self.postMessage({ id, error: error.message });
  }
});
