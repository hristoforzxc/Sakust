// Run from any directory with Node.js after building search.sak.
import { createReadStream } from 'node:fs';
import { TranscriptSearch } from './stream.mjs';
import { loadSakust, SakustError } from './build/search.mjs';

const [filename, query = 'чай'] = process.argv.slice(2);
try {
  const scan = new TranscriptSearch(await loadSakust(), query, 10n);
  if (filename) {
    const input = filename === '-' ? process.stdin : createReadStream(filename, { highWaterMark: 1024 * 1024 });
    for await (const bytes of input) scan.write(bytes);
  } else scan.write(new TextEncoder().encode('чай с мятой\nкофе\nчай 🍵'));
  console.log(JSON.stringify(scan.finish()));
} catch (error) {
  console.error(error instanceof SakustError ? error.message : String(error));
  process.exitCode = 1;
}
