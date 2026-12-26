import {createSakust, loadSakust, SakustError, type SakustLibrary} from './messages.mjs';

const api: SakustLibrary = await loadSakust(new URL('./messages.wasm', import.meta.url));
const i: bigint = api.add(-1n, 0n);
const f: number = api.ratio(1.25, i);
const compact: number = api.adjust(api.echo_u32(4294967295), api.echo_i16(-1), true);
// @ts-expect-error A fixed-width integer uses number, even for U32.
api.echo_u32(42n);
// @ts-expect-error The result is a number.
const bigintId: bigint = api.echo_u8(255);
const b: boolean = api.negate(f > 0);
const text: string = api.label('чай', b);
const bytes: Uint8Array = api.sub(new TextEncoder().encode(text), 2n);
const code: number = new SakustError(3, text).status;
const v: void = api.ping();
declare const module: WebAssembly.Module;
const loaded: SakustLibrary[] = [createSakust(module), createSakust(bytes), createSakust(bytes.buffer as ArrayBuffer)];
// @ts-expect-error Int requires a bigint even for small numbers.
api.add(1, 2);
// @ts-expect-error A JavaScript number array is not a byte view.
api.sub([1, 2], i);
// @ts-expect-error The second argument is required.
api.label('missing');
// @ts-expect-error Only explicitly selected exports are public.
api.hidden();
// @ts-expect-error The loaded object is frozen.
api.label = () => 'oops';
// @ts-expect-error A Result returns its unwrapped value or throws.
const result: {ok: boolean} = api.pick('{}', '');
