// Run this same suite under Node and real browsers.
import { createSakust, loadSakust, SakustError } from './messages.mjs';

function check(value, detail) {
  if (!value) throw new Error(detail);
}

function fails(call, type, status, reason = '') {
  try {
    call();
  } catch (error) {
    check(error instanceof type && error.status === status && error.message.includes(reason),
          'Unexpected error: ' + error + ' (status ' + error.status + ')');
    return;
  }
  throw new Error('Expected a failure: ' + reason);
}

// Observe the actual instance used by the generated loader without exposing
// its heap to users. Restore the constructor before calling application code.
function checkMemory(module) {
  const Instance = WebAssembly.Instance;
  let memory, api;
  try {
    WebAssembly.Instance = class extends Instance {
      constructor(...args) {
        super(...args);
        memory = this.exports.memory;
      }
    };
    api = createSakust(module);
  } finally {
    WebAssembly.Instance = Instance;
  }
  const payload = '🐾'.repeat(2048);
  const malformed = '{"data":"' + payload + '","data":false}';
  function batch() {
    for (let i = 0; i < 256; i++) {
      check(api.repeat(payload) === payload + payload, 'reusing heap for a copied result');
      fails(() => api.pick(malformed, '/data'), SakustError, 3);
      fails(() => api.fail(payload), SakustError, 3, payload);
    }
  }
  batch();
  const size = memory.buffer.byteLength;
  for (let i = 0; i < 8; i++) batch();
  check(memory.buffer.byteLength === size, 'linear memory grew after warmup');
}

export async function exercise(data) {
  const module = await WebAssembly.compile(data);
  check(WebAssembly.Module.imports(module).length === 0, 'unexpected host imports');
  checkMemory(module);
  const api = await loadSakust();
  const other = createSakust(module);
  check(Object.isFrozen(api) && !('hidden' in api), 'export visibility');
  check(api.ping() === undefined && !api.negate(true) && api.negate(false), 'Unit and Bool');
  check(api.ratio(-7.5, 2n) === -3.75, 'Float');
  check(Object.is(api.ratio(-0, 1n), -0) && Number.isNaN(api.ratio(NaN, 1n)), 'IEEE Floats');
  for (const signed of [false, true]) {
    for (const bits of [8, 16, 32]) {
      const type = (signed ? 'I' : 'U') + bits;
      const echo = api['echo_' + type.toLowerCase()];
      const low = signed ? -(2 ** (bits - 1)) : 0;
      const high = signed ? 2 ** (bits - 1) - 1 : 2 ** bits - 1;
      for (const n of [low, 0, 1, high]) check(echo(n) === n, type + ' boundary');
      for (const n of [low - 1, high + 1, 1.5, NaN, Infinity, -Infinity]) {
        fails(() => echo(n), RangeError, undefined, type);
      }
      for (const n of [null, true, '1', 1n]) fails(() => echo(n), TypeError, undefined, type);
    }
  }
  fails(() => api.adjust(0, -1, true), SakustError, 2, 'U32');
  fails(() => api.adjust(42, -1, false), SakustError, 3, 'rejected');
  check(api.adjust(4294967295, -1, true) === 4294967294, 'unsigned 32-bit result after trap');
  check(api.repeat('') === '' && api.sub(new Uint8Array(), 0n).length === 0, 'empty views');
  fails(() => api.fail(''), SakustError, 3);
  check(api.add(-(2n ** 63n), 3n) === -(2n ** 63n) + 3n, 'minimum Int');
  check(api.add(2n ** 63n - 1n, 0n) === 2n ** 63n - 1n, 'maximum Int');
  check(api.label('\ufeffёж 🍵', false) === '\ufeffёж 🍵', 'leading BOM');
  check(api.label('встреча', true) === '📬 встреча', 'interpolation');
  check(api.repeat('✨') === '✨✨' && api.combine(3n) === 14n, 'callbacks and generics');
  const bytes = Uint8Array.of(11, 255, 0, 1, 2, 4).subarray(1, 5);
  const saved = api.sub(bytes, 1n);
  check(saved.join(',') === '0,1,2' && api.sub(bytes, 4n).length === 0, 'byte slice');
  check(api.field(bytes, 0n) === 0x020100ffn && api.locate(bytes, Uint8Array.of(0, 1)) === 1n, 'fields');
  check(api.pick('{"ok": [ {"x": 1, "y": 2} ]}', '/ok/0') === '{"x":1,"y":2}', 'JSON');
  fails(() => api.pick('{"x":1,"x":2}', '/x'), SakustError, 3);
  fails(() => api.label('', false), SakustError, 3, 'пусто');
  fails(() => api.label('\u0000', false), SakustError, 1, 'NUL');
  fails(() => api.label('\ud800', true), SakustError, 1);
  fails(() => api.label('\udc00', true), SakustError, 1);
  fails(() => api.add(2n ** 63n, 0n), RangeError, undefined);
  fails(() => api.add(-(2n ** 63n) - 1n, 0n), RangeError, undefined);
  fails(() => api.negate(0), TypeError, undefined);
  fails(() => api.add(1, 2), TypeError, undefined);
  fails(() => api.sub([1, 2], 0n), TypeError, undefined);
  fails(() => api.add(1n), TypeError, undefined);
  fails(() => api.ping(true), TypeError, undefined);
  check(api.depth(4n) === 8n, 'recursive call');
  fails(() => api.depth(2000000n), SakustError, 2);
  check(api.depth(4n) === 8n, 'recovery after stack exhaustion');
  const text = 'Мир 🚂'.repeat(160000);
  check(api.repeat(text) === text + text, 'memory growth during result creation');
  const detail = '🧊'.repeat(1000);
  fails(() => api.fail(detail), SakustError, 3, detail);
  const large = new Uint8Array(8 * 1024 * 1024);
  large[large.length - 1] = 73;
  check(api.sub(large, 7n).at(-1) === 73, 'large borrowed input');
  bytes.fill(0);
  for (let i = 0; i < 5000; i++) {
    check(api.label('тест', true) === '📬 тест', 'repeated result');
    if (i % 400 === 0) {
      fails(() => api.ratio(1, 0n), SakustError, 2, 'деление на ноль');
      fails(() => api.sub(bytes, -1n), SakustError, 2, 'out of bounds');
      fails(() => api.add(2n ** 63n - 1n, 1n), SakustError, 2, 'overflow');
      check(api.add(1n, 2n) === 3n && other.add(3n, 4n) === 7n, 'instance isolation and recovery');
    }
  }
  check(saved.join(',') === '0,1,2', 'copied result outlives input and module');
  check(createSakust(data).add(0n, -6n) === -6n, 'create from bytes');
  return 'PASS';
}
