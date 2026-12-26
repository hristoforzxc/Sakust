import { loadSakust, type SakustHandle } from './handles.mjs';
const api = await loadSakust();
const state: SakustHandle = api.create('!key', new Uint8Array(10));
const text: string = api.label(state);
const data: Uint8Array = api.fetch(state);
const closed: boolean = state.closed;
api.change(state, data);
// @ts-expect-error Only a constructor can supply a handle
api.fetch({closed: false, close() {}});
// @ts-expect-error IDs are not exposed as JS integers
api.label(1n);
// @ts-expect-error Ownership cannot be changed by an assignment
state.closed = true;
state.close();
