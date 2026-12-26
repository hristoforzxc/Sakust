import {loadSakust, SakustError} from './handles.mjs';
import assert from 'node:assert/strict';
const a = await loadSakust(), b = await loadSakust();
const status = (code, detail) => e => e instanceof SakustError && e.status === code && detail.test(e.message);
const bytes = Uint8Array.of(0, 12, 0, 255);
const h = a.create('#тест', bytes), other = b.try_create('.test', bytes);
bytes.fill(5);
assert.equal(a.label(h), 'тест');
assert.deepEqual(a.fetch(h), Uint8Array.of(12, 0, 255));
assert.throws(() => a.label(other), TypeError);
assert.throws(() => a.fetch({}), TypeError);
assert.throws(() => a.try_create('ошибка', new Uint8Array()), status(3, /ошибка/));
assert.throws(() => a.fail(h, 'ошибка'), status(3, /ошибка/));
assert.equal(h.closed, false);
const data = new Uint8Array(1024 * 1024 + 1).fill(19);
for (let i = 0; i < 24; ++i) {
  data[1] = i;
  const full = i % 2 === 0;
  const result = a.replace_data(h, data, full);
  const expected = data.subarray(full ? 0 : 1);
  assert.deepEqual(result, expected);
  result.fill(255);
  assert.deepEqual(a.fetch(h), expected);
}
const exotic = new Uint8Array([1, 2, 3]);
Object.defineProperty(exotic, 'byteLength', { get() { throw Error('unexpected getter'); } });
a.change(h, exotic);
assert.deepEqual(a.fetch(h), Uint8Array.of(1, 2, 3));
assert.throws(() => a.change(h, new Proxy(exotic, {})), TypeError);
assert.throws(() => a.change(h, new Uint16Array([1])), TypeError);
const input = new TextEncoder();
const encode = TextEncoder.prototype.encode;
try {
  TextEncoder.prototype.encode = function (s) {
    assert.throws(() => a.ping(1n), status(4, /busy/));
    assert.throws(() => h.close(), status(4, /busy/));
    return encode.call(input, s);
  };
  assert.throws(() => a.fail(h, 'again'), status(3, /again/));
} finally { TextEncoder.prototype.encode = encode; }
assert.equal(h.closed, false);
// Grow past the inline table, remove a permutation and then reuse the small table.
const group = Array.from({length: 1025}, (_, i) => a.create('!' + i, bytes));
for (let i = 0; i < group.length; ++i) {
  const j = (i * 97) % group.length;
  assert.equal(a.label(group[j]), String(j));
  group[j].close();
}
assert.deepEqual(a.fetch(h), Uint8Array.of(1, 2, 3));
const sibling = a.create('!sibling', bytes);
assert.throws(() => a.crash(sibling), status(2, /cache trap/));
assert.equal(sibling.closed, true);
assert.equal(h.closed, true);
assert.equal(other.closed, false);
const fresh = a.create('!fresh', bytes);
assert.throws(() => a.fetch(h), status(1, /closed/));
h.close();
assert.equal(a.label(fresh), 'fresh');
assert.equal(b.label(other), 'test');
other.close(); other.close(); fresh.close();
assert.equal(fresh.closed, true);
assert.throws(() => a.fetch(fresh), status(1, /closed/));
assert.equal(a.ping(41n), 42n);

// Force a failure after native creation and before returning the JS object.
// The exact id must already be gone, even if no finalizer was registered.
let isolated, reactor, failed;
const Instance = WebAssembly.Instance;
try {
  WebAssembly.Instance = class extends Instance {
    constructor(...args) { super(...args); reactor = this.exports; }
  };
  isolated = await loadSakust();
} finally { WebAssembly.Instance = Instance; }
const register = FinalizationRegistry.prototype.register;
try {
  FinalizationRegistry.prototype.register = (_, record) => {
    failed = record.id;
    throw new Error('cannot register');
  };
  assert.throws(() => isolated.create('!failed', bytes), /cannot register/);
} finally { FinalizationRegistry.prototype.register = register; }
assert.equal(typeof failed, 'bigint');
assert.equal(reactor.handle_free(failed), 1);
const next = isolated.create('!next', bytes);
assert.equal(isolated.label(next), 'next');
next.close();
