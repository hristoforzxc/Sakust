// Run from any directory with Node.js after building search.sak.
import { readFile } from 'node:fs/promises';
import { loadSakust, SakustError } from './build/search.mjs';

const [filename, query = 'чай'] = process.argv.slice(2);
try {
  const data = filename ? await readFile(filename) : new TextEncoder().encode('чай с мятой\nкофе\nчай 🍵');
  const api = await loadSakust();
  const result = JSON.parse(api.search(data, query, 10n));
  console.log(JSON.stringify(result));
} catch (error) {
  console.error(error instanceof SakustError ? error.message : String(error));
  process.exitCode = 1;
}
