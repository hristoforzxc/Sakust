// The editor sends only source text. Compiler files and the Python runtime are fixed at build time.
'use strict';
const sakustPrefix = 'https://sakust.invalid/';
async function unpackAsset(name, type = 'application/octet-stream') {
    if (!Object.hasOwn(packed, name)) throw new Error('Unexpected runtime resource ' + name);
    const compressed = typeof Uint8Array.fromBase64 === 'function' ? Uint8Array.fromBase64(packed[name])
        : Uint8Array.from(atob(packed[name]), c => c.charCodeAt(0));
    delete packed[name];
    const stream = new Response(compressed).body.pipeThrough(new DecompressionStream('gzip'));
    return new Response(stream, {headers: {'Content-Type': type}});
}
// Pyodide loads the archive and Wasm using URLs. Resolve these names only inside this worker.
self.fetch = async request => {
    const url = typeof request === 'string' ? request : request.url ?? request.href;
    if (url === sakustPrefix + 'pyodide.asm.wasm') return unpackAsset('pyodide.asm.wasm', 'application/wasm');
    if (url === sakustPrefix + 'python_stdlib.zip') return unpackAsset('python_stdlib.zip');
    throw new Error('Unexpected fetch ' + url);
};
async function runtimeModule(name) {
    const response = await unpackAsset(name, 'text/javascript');
    if (self.location.protocol !== 'data:') return URL.createObjectURL(await response.blob());
    // WebKit cannot read blob:null resources in a local data: worker. Encode
    // only the two JavaScript modules, never the much larger Wasm or stdlib.
    const bytes = new Uint8Array(await response.arrayBuffer());
    const prefix = 'data:text/javascript;base64,';
    if (typeof bytes.toBase64 === 'function') return prefix + bytes.toBase64();
    let text = '';
    for (let i = 0; i < bytes.length; i += 16384) text += String.fromCharCode(...bytes.subarray(i, i + 16384));
    return prefix + btoa(text);
}
async function initializeSakust() {
    const lockFileContents = await (await unpackAsset('pyodide-lock.json')).text();
    const moduleURL = await runtimeModule('pyodide.asm.mjs');
    let loaderURL;
    try {
        loaderURL = await runtimeModule('pyodide.mjs');
        const [{loadPyodide}, {default: createPyodideModule}] = await Promise.all([import(loaderURL), import(moduleURL)]);
        const python = await loadPyodide({indexURL: sakustPrefix, packageBaseUrl: sakustPrefix,
            lockFileContents, createPyodideModule, stdin: () => null});
        const files = await (await unpackAsset('sources')).json();
        python.FS.mkdirTree('/compiler/sakust/std');
        python.FS.mkdirTree('/compiler/sakust/runtime');
        for (const [name, contents] of Object.entries(files)) python.FS.writeFile('/compiler/' + name, contents);
        python.runPython('import sys\nsys.path.insert(0, "/compiler")\nfrom frontend import translate');
        return python.globals.get('translate');
    } finally {
        if (moduleURL.startsWith('blob:')) URL.revokeObjectURL(moduleURL);
        if (loaderURL?.startsWith('blob:')) URL.revokeObjectURL(loaderURL);
    }
}
let translator;
self.onmessage = async ({data: {id, mode, text, offset = 0}}) => {
    // JSON can encode a control byte in six characters. This separate limit
    // applies only to grading 32 KiB of output, never to Sakust source.
    const limit = mode === 'judge' ? 256 * 1024 : 64 * 1024;
    if (typeof text !== 'string' || new TextEncoder().encode(text).length > limit) {
        self.postMessage({id, error: 'length'});
        return;
    }
    const start = performance.now();
    try {
        translator ??= initializeSakust();
        const translate = await translator;
        const result = JSON.parse(translate(text, mode, offset));
        self.postMessage({id, ...result, translateMs: Math.round(performance.now() - start)});
    } catch (error) {
        self.postMessage({id, error: 'compiler', diagnostics: String(error).slice(0, 4096)});
    }
};
