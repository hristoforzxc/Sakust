// The build script embeds this module next to the pinned YoWASP bundle.
// No fetch request is made. Clang reads a virtual filesystem. The guest
// is passed to a fresh worker with the course's small WASI implementation.
async function sakustReadEmbedded(url) {
    const name = url.pathname.slice(1);
    if (!Object.hasOwn(sakustPacked, name)) throw new Error('Ресурс компилятора не найден: ' + name);
    let encoded = sakustPacked[name];
    const bytes = typeof Uint8Array.fromBase64 === 'function' ? Uint8Array.fromBase64(encoded)
        : (() => {
            const decoded = atob(encoded), array = new Uint8Array(decoded.length);
            for (let i = 0; i < decoded.length; ++i) array[i] = decoded.charCodeAt(i);
            return array;
        })();
    delete sakustPacked[name];
    const stream = new Response(bytes).body.pipeThrough(new DecompressionStream('gzip'));
    return new Response(stream, {headers: {'Content-Type': name.endsWith('.wasm')
        ? 'application/wasm' : 'application/octet-stream'}});
}

const sakustImports = new Set(['args_get', 'args_sizes_get', 'fd_close', 'fd_fdstat_get',
    'fd_read', 'fd_write', 'fd_seek', 'proc_exit']);
const sakustClangArgs = ['clang', '-std=c11', '-O0', '-g0', '-Wno-parentheses-equality',
    '-Wl,--strip-all', '-Wl,-z,stack-size=1048576', '-Wl,--max-memory=33554432',
    'main.c', '-lm', '-o', 'main.wasm'];
function sakustBase64(bytes) {
    if (typeof bytes.toBase64 === 'function') return bytes.toBase64();
    let binary = '';
    for (let i = 0; i < bytes.length; i += 16384) {
        binary += String.fromCharCode(...bytes.subarray(i, i + 16384));
    }
    return btoa(binary);
}
let sakustFirst = true, sakustBusy = false;
self.onmessage = async ({data}) => {
    const {id, c} = data;
    if (sakustBusy) return self.postMessage({id, error: 'busy'});
    if (typeof c !== 'string' || !c || c.length > 4 * 1024 * 1024) {
        self.postMessage({id, error: 'source'});
        return;
    }
    const started = performance.now();
    let diagnostics = '', stage = 'init';
    const decoder = new TextDecoder();
    function stderr(bytes) {
        if (diagnostics.length < 32768) diagnostics += decoder.decode(bytes ?? undefined, {stream: !!bytes});
    }
    sakustBusy = true;
    try {
        if (sakustFirst) {
            await runLLVM(null, {}, {fetchProgress: () => {}});
            sakustFirst = false;
        }
        stage = 'compile';
        const files = await runClang(sakustClangArgs, {'main.c': c}, {stderr, decodeASCII: false});
        const wasm = files['main.wasm'];
        if (!(wasm instanceof Uint8Array)) throw new Error('Clang не вернул main.wasm.');
        stage = 'wasm';
        const module = await WebAssembly.compile(wasm);
        const unsupported = WebAssembly.Module.imports(module).filter(item =>
            item.module !== 'wasi_snapshot_preview1' || item.kind !== 'function' || !sakustImports.has(item.name));
        if (unsupported.length) {
            self.postMessage({id, error: 'unsupported', imports: unsupported.map(x => x.name)});
            return;
        }
        self.postMessage({id, binary: sakustBase64(wasm), size: wasm.length,
            diagnostics: diagnostics.slice(0, 32768), compileMs: Math.round(performance.now() - started)});
    } catch (err) {
        self.postMessage({id, error: stage, diagnostics: (diagnostics || err.message || String(err)).slice(0, 32768)});
    } finally {
        sakustBusy = false;
    }
};
