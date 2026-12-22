import { readFileSync } from 'node:fs';

const text = new TextDecoder('utf-8', { fatal: true, ignoreBOM: true }).decode(readFileSync(process.argv[2]));
if (text.includes('\0')) process.exit(1);
const counts = new Map<string, number>();
const token = /[^\x09-\x0d ]+/g;
let match: RegExpExecArray | null;
while ((match = token.exec(text))) {
    const word = match[0];
    counts.set(word, (counts.get(word) ?? 0) + 1);
}
const lines: string[] = [];
for (const [word, count] of counts) lines.push(`${word}\t${count}\n`);
process.stdout.write(lines.join(''));
