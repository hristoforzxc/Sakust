// The lab and the editor run Sakust commands with this subset of WASI Preview 1.
// There are no preopened directories, environment variables, network or clock.
'use strict';
self.onmessage = async ({data}) => {
    const {binary, input, maxOutput, args = []} = data;
    const encoder = new TextEncoder();
    const argv = ['lab', ...args].map(value => encoder.encode(value + '\0'));
    const argBytes = argv.reduce((n, arg) => n + arg.length, 0);
    const streams = [input, new Uint8Array(maxOutput), new Uint8Array(maxOutput)];
    const positions = [0, 0, 0];
    const exit = {}, overflow = {};
    const BADF = 8, SPIPE = 70;
    let memory, code = 0;
    // libc can grow linear memory between calls. Never cache a view across calls.
    const view = () => new DataView(memory.buffer);
    function transfer(fd, iovs, count, result) {
        const mem = view();
        const stream = streams[fd];
        const start = positions[fd];
        for (let i = 0; i < count; i++) {
            const ptr = mem.getUint32(iovs + 8 * i, true);
            const length = mem.getUint32(iovs + 8 * i + 4, true);
            if (fd === 0) {
                const chunk = stream.subarray(positions[0], positions[0] + length);
                new Uint8Array(memory.buffer, ptr, chunk.length).set(chunk);
                positions[0] += chunk.length;
                if (chunk.length < length) break;
            } else {
                if (positions[1] + positions[2] + length > maxOutput) throw overflow;
                stream.set(new Uint8Array(memory.buffer, ptr, length), positions[fd]);
                positions[fd] += length;
            }
        }
        mem.setUint32(result, positions[fd] - start, true);
        return 0;
    }
    const wasi = {
        args_sizes_get(argc, size) {
            view().setUint32(argc, argv.length, true);
            view().setUint32(size, argBytes, true);
            return 0;
        },
        args_get(ptr, buf) {
            const mem = view();
            for (const arg of argv) {
                mem.setUint32(ptr, buf, true);
                new Uint8Array(memory.buffer, buf, arg.length).set(arg);
                ptr += 4;
                buf += arg.length;
            }
            return 0;
        },
        fd_fdstat_get(fd, ptr) {
            if (!streams[fd]) return BADF;
            new Uint8Array(memory.buffer, ptr, 24).fill(0);
            view().setUint8(ptr, 2); // character device
            view().setUint32(ptr + 8, fd === 0 ? 2 : 64, true); // READ or WRITE
            return 0;
        },
        fd_read(fd, ...args) { return fd === 0 && streams[fd] ? transfer(fd, ...args) : BADF; },
        fd_write(fd, ...args) { return (fd === 1 || fd === 2) && streams[fd] ? transfer(fd, ...args) : BADF; },
        fd_seek(fd) { return streams[fd] ? SPIPE : BADF; },
        fd_close(fd) {
            if (!streams[fd]) return BADF;
            streams[fd] = null;
            return 0;
        },
        proc_exit(status) { code = status; throw exit; },
    };
    const [, stdout, stderr] = streams;
    try {
        const wasm = Uint8Array.from(atob(binary), ch => ch.charCodeAt(0));
        const {instance} = await WebAssembly.instantiate(wasm, {wasi_snapshot_preview1: wasi});
        memory = instance.exports.memory;
        // The host budgets guest execution separately from Worker startup and WASM compilation.
        if (data.notifyStart) self.postMessage({started: true});
        instance.exports._start();
    } catch (error) {
        if (error !== exit) {
            self.postMessage({error: error === overflow ? 'output' : 'wasm'});
            return;
        }
    }
    const utf8 = new TextDecoder('utf-8', {ignoreBOM: true});
    self.postMessage({code, stdout: utf8.decode(stdout.subarray(0, positions[1])),
        stderr: utf8.decode(stderr.subarray(0, positions[2]))});
};
