// Run with Node.js or import in a browser served over HTTP.
import { loadSakust, SakustError } from './build/sync.mjs';
import { encodeEvents } from './records.mjs';

const api = await loadSakust();
const batch = encodeEvents([[0, 1, 0, 90], [1, 1, 0, 12], [0, 1, 0, 90]]);
function show(label, state) {
  console.log(label, api.pending(state, 0), api.pending(state, 1));
}

let checkpoint;
const live = api.start(2);
try {
  const other = api.start(2);
  try {
    console.log('accepted', String(api.apply(live, batch, true)));
    console.log('replayed', String(api.apply(live, batch, true)));
    show('independent', other);
    const saved = api.snapshot(live);
    const receipt = [0, 2, 2, 0];
    try {
      api.apply(live, encodeEvents([receipt, [1, 3, 0, 40]]), true);
      throw new Error('Accepted a sequence gap');
    } catch (error) {
      if (!(error instanceof SakustError) || error.status !== 3 || !error.message.includes('gap')) throw error;
      console.log(error.message);
    }
    const current = api.snapshot(live);
    if (saved.length !== current.length || saved.some((b, i) => b !== current[i])) {
      throw new Error('Incomplete rollback');
    }
    show('after rollback', live);
    api.apply(live, encodeEvents([receipt, [1, 2, 0, 40]]), true);
    checkpoint = api.snapshot(live);
    api.load(other, checkpoint);
    api.apply(other, encodeEvents([[1, 3, 2, 0]]), true);
    show('updated copy', other);
  } finally {
    other.close();
  }
} finally {
  live.close();
}
const restored = api.restore(checkpoint, 2);
try {
  show('restored', restored);
} finally {
  restored.close();
}
