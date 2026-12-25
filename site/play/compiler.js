// The compilers are reusable. Programs always run in a fresh, disposable worker.
const scripts = new Map();
const compilationTimeout = 60000;
const startupTimeout = 15000, runtimeTimeout = 3000;

function loadScript(file) {
    if (scripts.has(file)) return scripts.get(file);
    const script = document.createElement('script');
    script.src = 'play/' + file;
    const pending = new Promise((resolve, reject) => {
        const finish = error => {
            clearTimeout(timer);
            script.onload = script.onerror = null;
            script.remove();
            if (error) {
                scripts.delete(file);
                reject(new Error(`Не удалось загрузить play/${file}. Проверь, что архив распакован целиком, и повтори попытку.`));
            } else resolve();
        };
        const timer = setTimeout(() => finish(true), compilationTimeout);
        script.onerror = () => finish(true);
        script.onload = () => finish(false);
        document.head.append(script);
    });
    scripts.set(file, pending);
    return pending;
}

class Compiler {
    constructor(file, create) {
        this.file = file;
        this.create = create;
        this.serial = 0;
        this.tasks = new Map();
    }
    reset(reason = new DOMException('Остановлено', 'AbortError')) {
        this.worker?.terminate();
        // Startup may have been cancelled before the first worker reply.
        this.worker?.releaseURL?.();
        this.worker = null;
        this.ready = false;
        for (const task of this.tasks.values()) task.finish(null, reason);
    }
    async request(payload, signal) {
        signal?.throwIfAborted();
        await loadScript(this.file);
        signal?.throwIfAborted();
        if (!this.worker) {
            const worker = this.worker = this.create();
            worker.onmessage = ({data}) => {
                if (worker !== this.worker) return;
                const task = this.tasks.get(data.id);
                if (!task) return;
                task.finish(data);
                if (['compiler', 'init', 'wasm'].includes(data.error)) this.reset();
                else this.ready = true;
            };
            worker.onmessageerror = worker.onerror = () => {
                if (worker === this.worker) this.reset(new Error('Ошибка запуска компилятора. Повтори попытку в актуальном браузере.'));
            };
        }
        const id = ++this.serial;
        return new Promise((resolve, reject) => {
            const abort = () => this.reset();
            const timer = setTimeout(() => this.reset(new Error('Сборка заняла больше минуты. Сократи программу и повтори попытку.')), compilationTimeout);
            const finish = (data, error) => {
                clearTimeout(timer);
                signal?.removeEventListener('abort', abort);
                this.tasks.delete(id);
                if (error) reject(error);
                else resolve(data);
            };
            this.tasks.set(id, {finish});
            signal?.addEventListener('abort', abort, {once: true});
            try { this.worker.postMessage({...payload, id}); }
            catch (error) { this.reset(error); }
        });
    }
}

export const frontend = new Compiler('frontend.js', () => globalThis.makeSakustFrontendWorker());
const clang = new Compiler('clang.js', () => globalThis.makeSakustClangWorker());
let cached;

export async function translate(text, mode, signal, progress) {
    if (mode === 'compile' && cached?.text === text) return {...cached.result, cached: true};
    progress(frontend.ready ? 'Проверяю программу…' : 'Загружаю компилятор Sakust…');
    const result = await frontend.request({text, mode}, signal);
    signal.throwIfAborted();
    if (result.error || mode !== 'compile') return result;
    progress(clang.ready ? 'Собираю WebAssembly…' : 'Загружаю Clang для сборки WebAssembly…');
    const wasm = await clang.request({c: result.c}, signal);
    signal.throwIfAborted();
    if (wasm.error === 'source') return {error: 'c-length'};
    if (!wasm.error) cached = {text, result: wasm};
    return wasm;
}

export function execute(binary, input, args, signal) {
    signal.throwIfAborted();
    const url = URL.createObjectURL(new Blob([PLAY_GUEST], {type: 'text/javascript'}));
    let worker;
    try { worker = new Worker(url, {name: 'main.sak'}); }
    catch (error) { URL.revokeObjectURL(url); throw error; }
    return new Promise((resolve, reject) => {
        function finish(data, error) {
            worker.onmessage = worker.onmessageerror = worker.onerror = null;
            worker.terminate();
            // WebKit may still be reading the blob after new Worker() returns.
            URL.revokeObjectURL(url);
            clearTimeout(timer);
            signal.removeEventListener('abort', abort);
            if (error) reject(error);
            else resolve(data);
        }
        const abort = () => finish(null, signal.reason);
        let timer = setTimeout(() => finish({error: 'startup'}), startupTimeout);
        worker.onmessage = ({data}) => {
            if (!data.started) return finish(data);
            clearTimeout(timer);
            timer = setTimeout(() => finish({error: 'timeout'}), runtimeTimeout);
        };
        worker.onmessageerror = worker.onerror = () => finish({error: 'wasm'});
        signal.addEventListener('abort', abort, {once: true});
        try { worker.postMessage({binary, input, args, maxOutput: 32768, notifyStart: true}); }
        catch (error) { finish(null, error); }
    });
}

export function dispose() {
    frontend.reset();
    clang.reset();
    cached = null;
}
