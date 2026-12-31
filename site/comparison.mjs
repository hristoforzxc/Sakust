// Keep the chart and its downloads usable from the offline kit. File URLs
// cannot fetch sibling JSON reliably. Inflate only a selected report on demand.
import { createHash } from 'node:crypto';
import { gzipSync } from 'node:zlib';
import { readFileSync } from 'node:fs';
import { esc, icon, repository } from './views.mjs';

const batches = {
    one: '64 чата, 65 536 × 1', large: '32 768 чатов, 1 024 × 1',
    burst: '32 768 чатов, 1 024 × 64', bulk: '32 768 чатов, 16 × 65 536',
};
const suites = {
    events: ['События', {notifications: 'Уведомления', reconnect: 'Переподключение', 'many chats': '32 768 чатов'}],
    subscribers: ['Подписчики TCP', {
        small: '16 подключений', room: '512 подключений', hall: '2 048 подключений',
    }],
    roundtrip: ['Обмен по TCP', {
        single: 'По одному сообщению', pipeline: 'Пакеты по 128 сообщений', attachment: 'Вложения по 256 КиБ',
        concurrent: '16 активных клиентов', backpressure: 'Задержка чтения у одного клиента',
    }],
    presence: ['Активные сессии', {
        rolling: 'Последовательные номера', scattered: 'Разбросанные номера',
        reconnect: 'Переподключения и сбросы', updates: 'Обновление счётчиков',
    }],
    inbox: ['Архив сообщений', {backup: 'Экспорт в JSON Lines', restore: 'Восстановление в новую базу', replay: 'Повторный импорт'}],
    telegram: ['Импорт Telegram Desktop', {
        import: 'Смешанные · первый импорт', replay: 'Смешанные · повторный импорт',
        'short-import': 'Короткие · первый импорт', 'short-replay': 'Короткие · повторный импорт',
        'long-import': 'Длинные · первый импорт', 'long-replay': 'Длинные · повторный импорт',
    }],
    compose: ['Сборка результата', {numbered: 'Нумерация строк', reverse: 'Строки в обратном порядке', frames: 'Бинарные блоки'}],
    views: ['Сохранение срезов', {
        none: 'Только чтение', sparse: 'До 24 байт из блока', page: 'До 4 КиБ из блока', dense: 'До 60 КиБ из блока',
    }],
    history: ['Поиск', {short: 'Короткие сообщения', international: 'Unicode', long: 'Длинные сообщения', absent: 'Нет совпадений'}],
    filter: ['Фильтрация байтов', {
        printable: 'Печатные символы ASCII', nonzero: 'Без нулевых байтов',
        digits: 'Цифры в числа', letters: 'Буквы в нижний регистр',
    }],
    query: ['Проверка блоков', {
        separators: 'Число разделителей', unreserved: 'Символы без кодирования в URL',
        any: 'Есть ли нулевой байт', all: 'Только печатные ASCII, табуляция и переносы',
    }],
    transform: ['Преобразование байтов', {
        lower: 'Строчные буквы ASCII', square: 'Квадрат с делением на 255',
        invert: 'Инверсия', negative: 'Квадрат и инверсия',
    }],
    telemetry: ['Сумма байтов', {middle: 'Диапазон 64–191', all: 'Все байты', high: 'Диапазон 249–255'}],
    jsonl: ['JSON Lines', {small: 'Короткие записи', wide: 'Широкие записи'}],
    host: ['Библиотека Sakust в C', batches], session: ['Сессии Sakust', batches],
    sync: ['Передача буфера Sakust', batches], storage: ['Массивы Sakust', {'1M': 'Миллион элементов', '4M': 'Четыре миллиона элементов'}],
};
const bytes = path => readFileSync(new URL('../benchmarks/results/' + path, import.meta.url));

function timings(summary, field) {
    return [summary[field], summary.p50_us, summary.p95_us, summary.p99_us];
}

export function comparison(markdown, downloads) {
    const revision = markdown.match(/\[Сборка ([a-f0-9]{7})\]/)?.[1];
    const manifest = JSON.parse(bytes('runs.json'))[revision];
    if (!manifest || !markdown.includes('/commit/' + manifest.commit) || !markdown.includes('/actions/runs/' + manifest.run)) {
        throw Error('The comparison article must cite an archived commit and run');
    }
    const reports = {}, compressed = {};
    let options = '';
    for (const [suite, [title, cases]] of Object.entries(suites)) {
        if (manifest.suites && !manifest.suites.includes(suite)) continue;
        options += `<option value="${suite}">${esc(title)}</option>`;
        for (const os of ['linux', 'windows']) {
            const id = suite + '-' + os;
            const file = id + '.json';
            const raw = bytes(revision + '/' + file);
            if (createHash('sha256').update(raw).digest('hex') !== manifest.sha256[file]) {
                throw Error('Unverified report ' + file);
            }
            downloads.set('reports/' + file, raw);
            compressed[file] = gzipSync(raw, {level: 9}).toString('base64');
            const data = JSON.parse(raw);
            // The hall run needs more temporary client ports than stock Windows provides across a cycle.
            const keys = Object.keys(cases).filter(key => !(suite === 'subscribers' && os === 'windows' && key === 'hall'));
            if (data.system !== (os === 'windows' ? 'win32' : 'linux') ||
                Object.keys(data.cases).sort().join() !== keys.sort().join()) {
                throw Error('Unexpected platform or input set in ' + file);
            }
            const series = {};
            for (const [key, {input, results}] of Object.entries(data.cases)) {
                const rows = Object.entries(results).map(([name, {summary: s, heap, latency}]) => {
                    // Metric numbers are part of saved chart URLs. Reserve heap slots even for unmetered programs.
                    const metrics = [s.median_ms, s.p95_ms, s.median_peak_rss_bytes,
                        heap?.peak_bytes ?? null, heap?.requested_bytes ?? null, heap?.calls ?? null,
                        s.median_cpu_ms, s.median_peak_commit_bytes];
                    if (suite === 'roundtrip') metrics.push(...timings(latency, 'active_ms'));
                    if (suite === 'subscribers') {
                        metrics.push(null, null, null, null, ...timings(latency.single, 'median_ms'),
                            ...timings(latency.wave, 'median_ms'));
                    }
                    if (metrics.some(n => n !== null && (!Number.isFinite(n) || n < 0))) throw Error('Invalid measurement ' + file);
                    return [name, ...metrics];
                });
                series[key] = {label: cases[key], count: input.rows, rows,
                    saved: input.saved_bytes, records: input.records, fileBytes: input.bytes,
                    peers: input.peers, width: input.width, batch: input.batch, waves: input.waves,
                    singles: input.singles, active: input.active, pause: input.pause_ms};
            }
            const sqlite = ['inbox', 'telegram'].includes(suite) ? data.builds.Sakust.sqlite.split(' ')[0] : undefined;
            reports[id] = {cpu: data.cpu, runs: data.runs, sqlite, series};
        }
    }
    if (Object.keys(compressed).length !== Object.keys(manifest.sha256).length) {
        throw Error('The chart must cover every report in the cited series');
    }
    return `<section id="measure" hidden data-reports="${esc(JSON.stringify(reports))}" aria-labelledby="measure-title">
        <header><h2 id="measure-title">Сравнить программы</h2><a href="${repository}/actions/runs/${manifest.run}">Серия ${revision}</a></header>
        <div class="measure-options">
            <label>Задача<select id="measure-suite">${options}</select></label>
            <label>Данные<select id="measure-case"></select></label>
            <label>Система<select id="measure-os"><option value="linux">Linux</option><option value="windows">Windows</option></select></label>
            <label>Метрика<select id="measure-metric">
                <option value="1">Время · медиана</option><option value="2">Время · p95</option>
                <option value="9">Время активных клиентов</option>
                <option value="10">Пакет · p50</option><option value="11">Пакет · p95</option>
                <option value="12">Пакет · p99</option>
                <option value="13">Одиночные · время фазы</option>
                <option value="14">Один ответ · p50</option><option value="15">Один ответ · p95</option>
                <option value="16">Один ответ · p99</option>
                <option value="17">Групповые · время фазы</option>
                <option value="18">Вся группа · p50</option><option value="19">Вся группа · p95</option>
                <option value="20">Вся группа · p99</option>
                <option value="7">Время CPU · медиана</option>
                <option value="3">Память процесса · пик</option><option value="8">Пик commit · Windows</option>
                <option value="4">Куча · пик</option>
                <option value="5">Куча · сумма запросов</option><option value="6">Куча · число запросов</option>
            </select></label>
        </div>
        <p id="measure-info" role="status"></p>
        <ol id="measure-rows" aria-label="Результаты по возрастанию"></ol>
        <p id="measure-note"></p>
        <details id="measure-pair">
            <summary>Сравнить две программы по всем общим метрикам ${icon('more')}</summary>
            <div class="measure-options">
                <label>Программа А<select id="measure-first"></select></label>
                <label>Программа Б<select id="measure-second"></select></label>
            </div>
            <table aria-label="Результаты двух программ" aria-describedby="measure-difference">
                <thead><tr><th scope="col">Метрика</th><th scope="col">А</th><th scope="col">Б</th><th scope="col">Разница</th></tr></thead>
                <tbody id="measure-values"></tbody>
            </table>
            <p id="measure-difference">Разница показывает, на сколько процентов показатель А выше или ниже Б. При нулевом значении Б процент не определён.</p>
        </details>
        <div class="measure-links">
            <a id="measure-file" download>Скачать замеры (JSON)</a>
            <a id="measure-json" data-base="${repository}/blob/main/benchmarks/results/${revision}/">Открыть на GitHub</a>
            <a id="measure-link">Ссылка на график</a></div>
        <script type="application/json" id="measure-downloads">${JSON.stringify(compressed)}</script>
    </section>`;
}
