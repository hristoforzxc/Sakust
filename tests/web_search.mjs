// Compare arbitrary read boundaries with both a text oracle and one full Wasm call.
import assert from 'node:assert/strict';
import { loadSakust, SakustError } from '../examples/web_search/build/search.mjs';
import { TranscriptSearch } from '../examples/web_search/stream.mjs';

const enc = new TextEncoder();
const api = await loadSakust();
let checks = 0;
function compare(text, needle, limit) {
  const bytes = enc.encode(text);
  let rows = text.replace(/^\uFEFF/, '').split('\n');
  if (rows.at(-1) === '') rows.pop();
  const matches = rows.map((s, i) => [i + 1, s.replace(/\r$/, '')]).reverse().filter(([, s]) => s.includes(needle));
  const expected = { lines: rows.length, count: matches.length, hits: matches.slice(0, limit) };
  assert.deepEqual(JSON.parse(api.search(bytes, needle, BigInt(limit))), expected);
  for (let at = 0; at <= bytes.length; at++) {
    const scan = new TranscriptSearch(api, needle, BigInt(limit));
    scan.write(bytes.subarray(0, at));
    scan.write(bytes.subarray(at));
    assert.deepEqual(scan.finish(), expected, 'split at byte ' + at);
    checks++;
  }
  const scan = new TranscriptSearch(api, needle, BigInt(limit));
  for (const b of bytes) scan.write(Uint8Array.of(b));
  assert.deepEqual(scan.finish(), expected);
  assert.throws(() => scan.finish(), /already completed/);
  assert.throws(() => scan.write(bytes), /already completed/);
}
for (const text of ['', '\ufeff', '\n', '\r\n', '\ufeff\r\n', 'чай 🍵\nкофе\r\n\nчай 🍵',
                    '\ufeffчай 🍵\n\ufeffчай 🍵\r\nчай 🍵\n', 'a\rб\r', 'abc\n'.repeat(55)]) {
  for (const query of ['чай 🍵', '🍵', '\ufeff', 'a', 'нет']) compare(text, query, 3);
}
const line = enc.encode('\ufeff' + 'я'.repeat(32768) + '\r\n');
const long = new TranscriptSearch(api, 'я', 1n);
for (let i = 0; i < line.length; i += 7) long.write(line.subarray(i, i + 7));
assert.deepEqual(long.finish(), { lines: 1, count: 1, hits: [[1, 'я'.repeat(32768)]] });
for (const bytes of [Uint8Array.of(0), Uint8Array.of(0xc0, 0xaf), Uint8Array.of(0xf0, 0x9f)]) {
  const scan = new TranscriptSearch(api, 'z');
  scan.write(enc.encode('z\n'));
  scan.write(bytes);
  assert.throws(() => scan.finish(), e => e instanceof SakustError && e.status === 3 && e.message.includes('UTF-8'));
}
for (const size of [65537, 65541, 1024 * 1024]) {
  const scan = new TranscriptSearch(api, 'x');
  scan.write(enc.encode('x\r\nx\n'));
  assert.throws(() => { scan.write(enc.encode('z'.repeat(size))); scan.finish(); }, /Строка 3 длиннее/);
}
assert.throws(() => api.search_block(new Uint8Array(), 'a', 1n, -1n), e => e.status === 3);
assert.throws(() => new TranscriptSearch(api, '').finish(), e => e.status === 3);
assert.throws(() => new TranscriptSearch(api, 'x', 0n), RangeError);
assert.throws(() => new TranscriptSearch(api, 'x', 101n), RangeError);
console.log('PASS', checks, 'two-block splits, byte-by-byte reads, UTF-8 boundaries, maximum line and failures');

// Use fixed input and inspect the actual Wasm heap independently of Node GC.
const Instance = WebAssembly.Instance;
let memory, engine;
try {
  WebAssembly.Instance = class extends Instance {
    constructor(...args) {
      super(...args);
      memory = this.exports.memory;
    }
  };
  engine = await loadSakust();
} finally {
  WebAssembly.Instance = Instance;
}
const initial = memory.buffer.byteLength;
assert.ok(initial <= 2 * 1024 * 1024, 'unexpected size before the first call: ' + initial);
const scan = new TranscriptSearch(engine, 'x');
const chunk = enc.encode(('x'.repeat(63) + '\n').repeat(16384));
for (let i = 0; i < 4; i++) scan.write(chunk);
const warm = memory.buffer.byteLength;
for (let i = 4; i < 128; i++) scan.write(chunk);
const result = scan.finish();
assert.equal(result.lines, 2097152);
assert.equal(result.count, result.lines);
assert.equal(result.hits.length, 20);
assert.equal(result.hits[0][0], result.lines);
assert.equal(result.hits[19][0], result.lines - 19);
assert.equal(memory.buffer.byteLength, warm, 'Wasm memory grew with the file after warmup');
console.log('PASS 128 MiB,', result.lines, 'lines,', initial, 'initial bytes,', warm, 'bytes of Wasm memory after both 4 and 128 MiB');
