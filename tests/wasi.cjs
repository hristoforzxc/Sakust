// Give the guest only the temporary directory containing the test fixtures.
const fs = require('node:fs');
const { WASI } = require('node:wasi');
const [binary, ...args] = process.argv.slice(2);
const wasi = new WASI({
    version: 'preview1', args: [binary, ...args], preopens: { '/data': process.cwd() },
});
const moduleBytes = new WebAssembly.Module(fs.readFileSync(binary));
process.exitCode = wasi.start(new WebAssembly.Instance(moduleBytes, wasi.getImportObject()));
