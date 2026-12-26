// Run with Node.js or import this module in a browser served over HTTP.
import { loadSakust, SakustError } from './build/sync.mjs';
import { encodeEvents } from './records.mjs';

const api = await loadSakust();
const chats = 2;
let snapshot = new Uint8Array(8 * chats);

function apply(rows) {
  snapshot = api.apply_batch(snapshot, encodeEvents(rows), chats, true);
}

apply([[0, 1, 0, 90], [1, 1, 0, 12], [0, 1, 0, 90]]);
const previous = snapshot;
try {
  apply([[1, 2, 2, 0], [0, 3, 0, 20]]);
  throw new Error('Expected a gap');
} catch (error) {
  if (!(error instanceof SakustError) || error.status !== 3 || !error.message.includes('gap')) throw error;
}
if (snapshot !== previous || api.unread(snapshot, 1) !== 1) throw new Error('Partial update');
apply([[1, 2, 2, 0], [0, 2, 0, 16], [0, 3, 0, 20]]);
console.log(JSON.stringify([api.unread(snapshot, 0), api.unread(snapshot, 1)]));
