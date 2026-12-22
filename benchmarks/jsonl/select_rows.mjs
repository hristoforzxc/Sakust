import { createInterface } from 'node:readline';
import { once } from 'node:events';

// Input is valid UTF-8, LF-delimited. Batch output to avoid a syscall per row.
const input = createInterface({ input: process.stdin, crlfDelay: Infinity });
let rows = [];
for await (const line of input) {
    rows.push(JSON.stringify(JSON.parse(line).payload.value));
    if (rows.length === 512) {
        if (!process.stdout.write(rows.join('\n') + '\n')) await once(process.stdout, 'drain');
        rows = [];
    }
}
if (rows.length) process.stdout.write(rows.join('\n') + '\n');
