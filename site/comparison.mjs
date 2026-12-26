// Keep the chart usable from the offline kit. Embed only the summaries from
// the measured revision cited in the article, with no third-party scripts.
import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { esc, repository } from './views.mjs';

const batches = {
    one: '64 чата, 65 536 × 1', large: '32 768 чатов, 1 024 × 1',
    burst: '32 768 чатов, 1 024 × 64', bulk: '32 768 чатов, 16 × 65 536',
};
const suites = {
    events: ['События', {notifications: 'Уведомления', reconnect: 'Переподключение', 'many chats': '32 768 чатов'}],
    history: ['Поиск', {short: 'Короткие сообщения', international: 'Unicode', long: 'Длинные сообщения', absent: 'Нет совпадений'}],
    jsonl: ['JSON Lines', {small: 'Короткие записи', wide: 'Широкие записи'}],
    host: ['Библиотека Sakust в C', batches], session: ['Сессии Sakust', batches],
    sync: ['Передача буфера Sakust', batches], storage: ['Массивы Sakust', {'1M': 'Миллион элементов', '4M': 'Четыре миллиона элементов'}],
};
const bytes = path => readFileSync(new URL('../benchmarks/results/' + path, import.meta.url));

export function comparison(markdown) {
    const revision = markdown.match(/\[Сборка ([a-f0-9]{7})\]/)?.[1];
    const manifest = JSON.parse(bytes('runs.json'))[revision];
    if (!manifest || !markdown.includes('/commit/' + manifest.commit) || !markdown.includes('/actions/runs/' + manifest.run)) {
        throw Error('The comparison article must cite an archived commit and run');
    }
    const reports = {};
    let options = '';
    for (const [suite, [title, cases]] of Object.entries(suites)) {
        options += `<option value="${suite}">${esc(title)}</option>`;
        for (const os of ['linux', 'windows']) {
            const id = suite + '-' + os;
            const file = id + '.json';
            const raw = bytes(revision + '/' + file);
            if (createHash('sha256').update(raw).digest('hex') !== manifest.sha256[file]) {
                throw Error('Unverified report ' + file);
            }
            const data = JSON.parse(raw);
            if (data.system !== (os === 'windows' ? 'win32' : 'linux') ||
                Object.keys(data.cases).sort().join() !== Object.keys(cases).sort().join()) {
                throw Error('Unexpected platform or input set in ' + file);
            }
            const series = {};
            for (const [key, {input, results}] of Object.entries(data.cases)) {
                const rows = Object.entries(results).map(([name, {summary: s, heap}]) => {
                    const metrics = [s.median_ms, s.p95_ms, s.median_peak_rss_bytes];
                    if (heap) metrics.push(heap.peak_bytes, heap.requested_bytes);
                    if (metrics.some(n => n !== null && (!Number.isFinite(n) || n < 0))) throw Error('Invalid measurement ' + file);
                    return [name, ...metrics];
                });
                series[key] = {label: cases[key], count: input.rows, rows};
            }
            reports[id] = {cpu: data.cpu, runs: data.runs, series};
        }
    }
    return `<section id="measure" hidden data-reports="${esc(JSON.stringify(reports))}" aria-labelledby="measure-title">
        <header><h2 id="measure-title">Сравнить программы</h2><a href="${repository}/actions/runs/${manifest.run}">Серия ${revision}</a></header>
        <div class="measure-options">
            <label>Задача<select id="measure-suite">${options}</select></label>
            <label>Данные<select id="measure-case"></select></label>
            <label>Система<select id="measure-os"><option value="linux">Linux</option><option value="windows">Windows</option></select></label>
            <label>Метрика<select id="measure-metric">
                <option value="1">Время · медиана</option><option value="2">Время · p95</option>
                <option value="3">Память процесса · пик</option><option value="4">Куча · пик</option>
                <option value="5">Куча · сумма запросов</option>
            </select></label>
        </div>
        <p id="measure-info" role="status"></p>
        <ol id="measure-rows" aria-label="Результаты по возрастанию"></ol>
        <p id="measure-note"></p>
        <div class="measure-links"><a id="measure-json" data-base="${repository}/blob/main/benchmarks/results/${revision}/">Исходные измерения (JSON)</a>
            <a id="measure-link">Ссылка на график</a></div>
    </section>`;
}
