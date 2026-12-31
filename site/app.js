'use strict';
(() => {
    const $ = (q, root = document) => root.querySelector(q);
    const all = (q, root = document) => Array.from(root.querySelectorAll(q));
    const normal = text => text.toLocaleLowerCase('ru').replaceAll('ё', 'е');
    const count = Number(document.body.dataset.chapters);
    const notice = $('#notice');
    let noticeTimer;
    function say(text) {
        clearTimeout(noticeTimer);
        notice.textContent = text;
        noticeTimer = setTimeout(() => { notice.textContent = ''; }, 3400);
    }
    function get(key) {
        try { return localStorage.getItem('sakust:' + key); } catch { return null; }
    }
    function save(key, value) {
        try { localStorage.setItem('sakust:' + key, value); }
        catch { say('Браузер запретил сохранение. Изменение действует до обновления страницы.'); }
    }
    const theme = $('#theme');
    function updateTheme() {
        theme.title = document.documentElement.dataset.theme === 'light' ? 'Тёмная тема' : 'Светлая тема';
        theme.setAttribute('aria-label', theme.title);
    }
    theme.onclick = () => {
        const html = document.documentElement;
        html.dataset.theme = html.dataset.theme === 'light' ? 'dark' : 'light';
        save('theme', html.dataset.theme);
        updateTheme();
    };
    updateTheme();

    const measure = $('#measure');
    if (measure) {
        const reports = JSON.parse(measure.dataset.reports);
        const task = $('#measure-suite'), scenario = $('#measure-case');
        const platform = $('#measure-os'), metric = $('#measure-metric');
        const list = $('#measure-rows'), source = $('#measure-json');
        const int = new Intl.NumberFormat('ru-RU');
        const ms = new Intl.NumberFormat('ru-RU', {minimumFractionDigits: 3, maximumFractionDigits: 3});
        const names = {take: 'Передача снимка', copy: 'Копирование снимка', handle: 'Дескриптор',
            snapshots: 'Полные снимки', session: 'Сессия', 'Sakust clang': 'Sakust Clang'};
        function setOption(select, value) {
            if ([...select.options].some(item => item.value === value)) select.value = value;
        }
        const pair = $('#measure-pair'), first = $('#measure-first'), second = $('#measure-second');
        const pairBody = $('#measure-values');
        const pct = new Intl.NumberFormat('ru-RU', {style: 'percent', maximumFractionDigits: 2, signDisplay: 'exceptZero'});
        const labels = {1: 'Время, мс', 2: 'Время p95, мс', 3: 'Пик памяти, КиБ', 7: 'Время CPU, мс',
            8: 'Пик commit, КиБ', 4: 'Пик кучи, Б', 5: 'Сумма запросов, Б', 6: 'Число запросов',
            9: 'Активные клиенты, мс', 10: 'Пакет p50, мкс', 11: 'Пакет p95, мкс', 12: 'Пакет p99, мкс',
            13: 'Одиночные, мс', 14: 'Один ответ p50, мкс', 15: 'Один ответ p95, мкс', 16: 'Один ответ p99, мкс',
            17: 'Групповые, мс', 18: 'Группа p50, мкс', 19: 'Группа p95, мкс', 20: 'Группа p99, мкс'};
        const phaseTimes = [9, 13, 17];
        const microseconds = n => n >= 9 && !phaseTimes.includes(n);
        const decimal = new Intl.NumberFormat('ru-RU', {minimumFractionDigits: 3, maximumFractionDigits: 4});
        function programLabel(name) {
            return name === 'Sakust' ? (platform.value === 'windows' ? 'Sakust MSVC' : 'Sakust GCC') : names[name] || name;
        }
        function formatMetric(column, value) {
            if (column >= 9) return decimal.format(value);
            if (column < 3 || column === 7) return ms.format(value);
            return int.format(column === 3 || column === 8 ? value / 1024 : value);
        }
        function updatePair(rows, changed) {
            const keys = rows.map(row => row[0]);
            const oldA = pair.dataset.first, oldB = pair.dataset.second;
            let a = first.value, b = second.value;
            if (a === b && changed === first) b = oldA;
            if (a === b && changed === second) a = oldB;
            if (pair.dataset.report !== task.value + '/' + platform.value) {
                pair.dataset.report = task.value + '/' + platform.value;
                for (const select of [first, second]) {
                    select.replaceChildren(...keys.map(name => new Option(programLabel(name), name)));
                }
            }
            if (!keys.includes(a)) a = keys[0];
            if (!keys.includes(b) || a === b) {
                b = ['Rust release', ...keys].find(name => name !== a && keys.includes(name));
            }
            pair.hidden = !b;
            if (!b) return;
            pair.dataset.first = first.value = a;
            pair.dataset.second = second.value = b;
            const left = rows[keys.indexOf(a)], right = rows[keys.indexOf(b)];
            const body = [];
            for (const {value} of metric.options) {
                const i = +value;
                const x = left[i], y = right[i];
                if (x == null || y == null) continue;
                const row = document.createElement('tr');
                row.dataset.metric = i;
                const label = document.createElement('th');
                label.scope = 'row';
                label.textContent = labels[i];
                row.append(label);
                for (const value of [x, y]) {
                    const cell = row.insertCell();
                    cell.textContent = formatMetric(i, value);
                    cell.dataset.value = value;
                }
                const diff = row.insertCell();
                const change = y ? (x - y) / y : null;
                diff.dataset.change = x === y ? 'same' : x < y ? 'lower' : 'higher';
                diff.textContent = change === null ? '—' : Math.abs(change) < .00005 && change !== 0 ?
                    (change < 0 ? '−' : '+') + '<0,01 %' : pct.format(change);
                body.push(row);
            }
            pairBody.replaceChildren(...body);
        }
        function updateLink() {
            const params = new URLSearchParams({suite: task.value, input: scenario.value, os: platform.value, metric: metric.value});
            if (pair.open && !pair.hidden) {
                params.set('a', first.value);
                params.set('b', second.value);
            }
            $('#measure-link').href = 'comparison.html?' + params + '#measure';
        }
        pair.addEventListener('toggle', updateLink);
        function updateChart(event) {
            const suite = task.value, os = platform.value, id = suite + '-' + os;
            const {cpu, runs, sqlite, series} = reports[id];
            if (scenario.dataset.report !== id) {
                const last = scenario.value;
                scenario.replaceChildren(...Object.entries(series).map(([key, item]) => new Option(item.label, key)));
                scenario.dataset.report = id;
                setOption(scenario, suite === 'subscribers' && last === 'hall' && !series.hall ? 'room' : last);
            }
            const {rows, count, fileBytes, saved, records, peers, width, batch, waves, singles, active, pause} = series[scenario.value];
            const subscribers = suite === 'subscribers', roundtrip = suite === 'roundtrip';
            updatePair(rows, event?.target);
            for (const option of metric.options) {
                option.disabled = !rows.some(row => row[+option.value] != null);
                option.hidden = +option.value > 8 && option.disabled;
            }
            if (metric.selectedOptions[0]?.disabled) metric.value = '1';
            const column = +metric.value;
            const time = column < 3 || column === 7 || phaseTimes.includes(column);
            const heap = column >= 4 && column <= 6;
            const memory = column === 3 || column === 8;
            const unit = microseconds(column) ? 'мкс' : time ? 'мс' : memory ? 'КиБ' : column === 6 ? 'шт.' : 'Б';
            const ordered = rows.filter(row => row[column] != null).sort((a, b) => a[column] - b[column]);
            const maximum = ordered.at(-1)[column] || 1;
            const elements = ordered.map(row => {
                const name = row[0], value = row[column];
                const el = document.createElement('li');
                const label = document.createElement('span');
                label.textContent = programLabel(name);
                const track = document.createElement('span');
                track.className = 'measure-track';
                track.setAttribute('aria-hidden', 'true');
                const bar = document.createElement('span');
                bar.style.width = 100 * value / maximum + '%';
                track.append(bar);
                const amount = document.createElement('span');
                amount.textContent = formatMetric(column, value) + ' ' + unit;
                el.dataset.program = name;
                el.dataset.value = value;
                el.classList.toggle('minimum', value === ordered[0][column]);
                el.append(label, track, amount);
                return el;
            });
            list.replaceChildren(...elements);
            const total = ['inbox', 'telegram'].includes(suite) ? 'Сообщений' : suite === 'storage' ? 'Элементов' :
                ['telemetry', 'transform', 'views', 'compose', 'filter', 'query'].includes(suite) ? 'Байт' :
                subscribers || roundtrip ? 'Ответов' : suite === 'presence' ? 'Событий' : 'Записей';
            const input = suite === 'telegram' ? ' · Размер JSON — ' + int.format(fileBytes) + ' Б' :
                suite === 'views' ? ' · Сохранено — ' + int.format(saved) + ' Б' :
                suite === 'compose' ? ' · Записей — ' + int.format(records) :
                suite === 'presence' ? ' · Активных сессий в конце — ' + int.format(active) :
                subscribers ? ' · Подключений — ' + int.format(peers) + ' · Одиночных запросов — ' + int.format(singles) +
                    ' · Групп — ' + int.format(waves) + ' по ' + width + ' запросов' :
                roundtrip ? ' · Клиентов — ' + peers + ' · Сообщений в пакете — ' + batch +
                    (pause ? ' · Пауза чтения у одного клиента — ' + pause + ' мс' : '') : '';
            $('#measure-info').textContent = `${total} — ${int.format(count)}${input} · Запусков на вариант — ${runs} · ${cpu}` +
                (sqlite ? ' · SQLite ' + sqlite : '');
            const notes = ['', 'Медиана времени от запуска до завершения программы.',
                '95-й процентиль времени запуска и работы программы. Редкие задержки влияют на эту оценку.',
                os === 'linux' ? 'Медиана пиков RSS. Статическая линковка влияет на расход памяти.' : 'Медиана пиков рабочего набора процесса.',
                'Максимальный объём одновременно занятой памяти по счётчику выделений.',
                'Сумма всех запросов к выделителю, включая повторные выделения.',
                'Число обращений к выделителю памяти за один запуск.',
                'Медиана суммарного времени всех потоков на процессоре.' + (os === 'windows' ?
                    ' На Windows короткий запуск может дать 0 мс из-за шага системного таймера.' : ''),
                'Медиана пиков выделенной процессу виртуальной памяти (commit). Windows может хранить часть этих страниц вне оперативной памяти.'];
            if (subscribers || roundtrip) {
                const subject = subscribers ? 'суммы времени двух фаз в каждом запуске' :
                    'времени от общего старта до завершения обмена у последнего клиента';
                notes[1] = 'Медиана ' + subject + '.';
                notes[2] = '95-й процентиль ' + subject + ' по запускам.';
                notes[9] = 'Медиана времени до завершения обмена у всех активных клиентов. Клиент с паузой исключён.';
                notes[13] = 'Медиана времени всей фазы одиночных запросов. Каждый запрос ждёт предыдущего ответа.';
                notes[17] = 'Медиана времени всей групповой фазы. Следующая группа стартует после проверки всех ответов.';
                if (microseconds(column)) {
                    const rank = ['p50', 'p95', 'p99'][(column - 10) % 4];
                    const what = roundtrip ?
                        'Задержка пакета у активных клиентов. Таймер останавливается после получения всех байтов, до проверки ответа.' :
                        column < 17 ? 'Задержка одного запроса с проверкой ответа.' :
                            'Задержка всей группы из ' + width + ' запросов с проверкой всех ответов.';
                    notes[column] = what + ' Для каждого запуска рассчитан ' + rank +
                        ', на графике показана медиана этих значений.';
                }
            }
            const scope = ordered.length !== rows.length ?
                ' Данные есть для ' + ordered.length + ' из ' + rows.length + ' вариантов. Остальные скрыты.' :
                heap ? ' Счётчик включён в отдельной сборке Sakust.' :
                suite === 'jsonl' ? ' Число после названия обозначает количество потоков.' :
                ordered.some(row => row[0] === 'Rattle') ? ' Для Rattle использован режим --unproved -O3.' : '';
            const counter = heap && ordered.length !== rows.length ? ' Счётчики кучи доступны только у Sakust.' : '';
            const detail = heap && sqlite ? ' Внутренние выделения SQLite не учитываются.' :
                suite === 'inbox' ? ' Sakust compat и Sakust 9748bcf запускают старый код приложения с новым и старым компилятором соответственно.' :
                suite === 'telegram' ? ' Синтетический экспорт Telegram Desktop. Sakust и Rust release читают данные по частям. Rust slice загружает файл целиком.' :
                suite === 'views' ? ' Sakust keep удерживает блоки целиком. Sakust copy сразу копирует срезы. Размер блока — 64 КиБ.' :
                suite === 'compose' ? ' Sakust incremental собирает результат без предварительного расчёта длины.' :
                subscribers || roundtrip ? ' Подключение и первый обмен исключены из времени клиента. CPU и память охватывают весь запуск сервера.' +
                    (subscribers ? ' Один поток обслуживает все подключения.' + (os === 'windows' ?
                        ' На Windows Sakust группирует события сокетов, Rust и C++ опрашивают весь список через WSAPoll.' : '') : '') :
                suite === 'presence' ? ' При переподключении сессия переходит в конец списка. Проверен порядок всех записей.' :
                suite === 'query' || suite === 'filter' ? ' Обработка идёт блоками по 64 КиБ. Время включает чтение и вывод.' : '';
            $('#measure-note').textContent = notes[column] + ' Меньше — лучше.' + scope + counter + detail;
            $('#measure-file').href = 'reports/' + id + '.json';
            source.href = source.dataset.base + id + '.json';
            updateLink();
        }
        if (location.protocol === 'file:' && typeof DecompressionStream === 'function') {
            const downloads = JSON.parse($('#measure-downloads').textContent);
            const file = $('#measure-file');
            file.addEventListener('click', async event => {
                if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
                event.preventDefault();
                const name = file.getAttribute('href').split('/').pop();
                try {
                    const raw = Uint8Array.from(atob(downloads[name]), ch => ch.charCodeAt(0));
                    const stream = new Blob([raw]).stream().pipeThrough(new DecompressionStream('gzip'));
                    const blob = await new Response(stream, {headers: {'Content-Type': 'application/json'}}).blob();
                    const saved = document.createElement('a');
                    saved.href = URL.createObjectURL(blob);
                    saved.download = name;
                    saved.click();
                    setTimeout(() => URL.revokeObjectURL(saved.href), 10000);
                } catch {
                    say('Открой файл reports/' + name + ' в папке курса.');
                }
            });
        }
        measure.addEventListener('change', updateChart);
        const params = new URLSearchParams(location.search);
        setOption(task, params.get('suite'));
        setOption(platform, params.get('os'));
        updateChart();
        const input = params.get('input');
        setOption(scenario, task.value === 'subscribers' && platform.value === 'windows' && input === 'hall' ? 'room' : input);
        setOption(metric, params.get('metric'));
        const a = params.get('a'), b = params.get('b');
        const options = [...first.options].map(item => item.value);
        if (a !== b && options.includes(a) && options.includes(b)) {
            first.value = a;
            second.value = b;
            pair.open = true;
        }
        updateChart();
        measure.hidden = false;
    }

    // One document keeps progress updates atomic, including imports from another device.
    // An older offline edition rejects unknown chapter and task IDs on load.
    // Keep its copy intact and migrate to this catalogue only once.
    const progressKey = 'progress:' + count;
    const chapters = all('[data-chapter]');
    const exercises = all('.exercise');
    const known = new Set(Array.from({length: count}, (_, i) => String(i + 1).padStart(2, '0')));
    const tasks = new Set(document.body.dataset.exercises.split(' '));
    const complete = $('#complete');
    const resume = $('#resume');
    let done, solved, last;
    function snapshot() {
        return {format: 'sakust-progress', version: 1, chapters: [...done].sort(), exercises: [...solved].sort(), last};
    }
    function parseProgress(text) {
        const item = JSON.parse(text);
        const valid = (list, allowed) => Array.isArray(list) && list.length <= allowed.size &&
            list.length === new Set(list).size && list.every(x => allowed.has(x));
        // The schema is flat. JSON.parse alone would silently accept duplicate property names.
        if (!item || Object.keys(item).length !== 5 || (text.match(/"\s*:/g) || []).length !== 5 ||
            item.format !== 'sakust-progress' || item.version !== 1 ||
            !valid(item.chapters, known) || !valid(item.exercises, tasks) ||
            !(item.last === null || known.has(item.last))) throw Error('Invalid progress');
        return item;
    }
    function restore() {
        let data;
        try {
            const current = get(progressKey);
            let text = current;
            // The first numbered catalogue contained 51 chapters. Older editions
            // only wrote the unnumbered key, including the 50-chapter edition.
            for (let n = count - 1; text === null && n >= 51; --n) text = get('progress:' + n);
            text ??= get('progress');
            data = parseProgress(text);
            if (current === null) save(progressKey, text);
        } catch { data = {chapters: [], exercises: [], last: null}; }
        done = new Set(data.chapters);
        solved = new Set(data.exercises);
        last = data.last;
    }
    restore();
    function refreshProgress() {
        for (const a of chapters) {
            const isDone = done.has(a.dataset.chapter);
            a.classList.toggle('done', isDone);
            if (isDone) a.setAttribute('aria-label', Array.from(a.children, el => el.textContent.trim()).filter(Boolean).join(' ') + ', пройдено');
            else a.removeAttribute('aria-label');
        }
        for (const entry of all('[data-progress]')) entry.textContent = `${done.size} из ${count}`;
        for (const bar of all('.progress progress')) bar.value = done.size;
        if (complete) {
            const checked = done.has(complete.dataset.number);
            complete.setAttribute('aria-pressed', checked);
            $('span', complete).textContent = checked ? 'Глава пройдена · отменить' : 'Отметить главу пройденной';
        }
        if (resume) {
            const next = chapters.find(a => a.dataset.chapter === last && !done.has(last)) ||
                chapters.find(a => !done.has(a.dataset.chapter));
            resume.href = next ? next.href : 'practice.html#release';
            $('span', resume).textContent = !next ? 'Итоговый проект' : (done.size || known.has(last)) ?
                'Продолжить · ' + next.dataset.chapter : 'Начать обучение';
        }
    }
    if (complete) {
        const num = complete.dataset.number;
        last = num;
        save(progressKey, JSON.stringify(snapshot()));
        complete.onclick = () => {
            if (done.has(num)) done.delete(num); else done.add(num);
            save(progressKey, JSON.stringify(snapshot()));
            refreshProgress();
        };
    }
    refreshProgress();
    function reload() {
        restore();
        document.documentElement.dataset.theme = get('theme') === 'light' ? 'light' : 'dark';
        updateTheme();
        refreshProgress();
        updateExercises();
    }
    window.addEventListener('pageshow', e => { if (e.persisted) reload(); });
    window.addEventListener('storage', event => {
        if (event.key === null || event.key === 'sakust:' + progressKey || event.key === 'sakust:theme') reload();
    });
    if ($('#storage-hint') && location.protocol === 'file:') {
        $('#storage-hint').textContent = 'При открытии с диска браузер может хранить прогресс отдельно для каждой страницы. Для общего прогресса открой курс на сайте или запусти локальный сервер.';
    }
    if ($('#transfer')) {
        const picker = $('#progress-file');
        const status = $('#transfer-status');
        function feedback(text, error = false) {
            status.classList.toggle('error', error);
            status.textContent = text;
        }
        $('#export').onclick = () => {
            const file = new Blob([JSON.stringify(snapshot(), null, 2) + '\n'], {type: 'application/json'});
            const a = document.createElement('a');
            a.href = URL.createObjectURL(file);
            a.download = 'sakust-progress.json';
            a.click();
            setTimeout(() => URL.revokeObjectURL(a.href), 1000);
            feedback('Файл sakust-progress.json готов к скачиванию.');
        };
        $('#import').onclick = () => picker.click();
        picker.onchange = async () => {
            const file = picker.files[0];
            picker.value = '';
            if (!file) return;
            if (!/\.json$/i.test(file.name) || file.size > 16384) {
                return feedback('Выбери файл прогресса .json размером до 16 КиБ. Отметки сохранены без изменений.', true);
            }
            let imported;
            try {
                const bytes = await file.arrayBuffer();
                imported = parseProgress(new TextDecoder('utf-8', {fatal: true}).decode(bytes));
            } catch {
                return feedback('Не удалось прочитать прогресс Sakust. Текущие отметки не изменились.', true);
            }
            const merged = {
                ...snapshot(),
                chapters: [...new Set([...done, ...imported.chapters])].sort(),
                exercises: [...new Set([...solved, ...imported.exercises])].sort(),
                last: imported.last ?? last,
            };
            try { localStorage.setItem('sakust:' + progressKey, JSON.stringify(merged)); }
            catch { return feedback('Браузер не разрешил сохранить файл. Отметки не изменились.', true); }
            restore();
            refreshProgress();
            feedback(`Прогресс объединён. Пройдено глав — ${done.size}, решено задач — ${solved.size}.`);
        };
    }
    const side = $('.sidebar'), current = $('.sidebar [aria-current="page"]');
    if (side && current) side.scrollTop = Math.max(0, current.offsetTop - side.clientHeight / 2);

    // Browsers may navigate to sibling file:// URLs despite the download attribute.
    // A chapter already contains the exact program. The library embeds its own copy.
    if (location.protocol === 'file:') {
        for (const link of all('a[download]')) {
            link.addEventListener('click', event => {
                if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
                const source = link.dataset.source ?? link.closest('figure')?.querySelector('code')?.textContent;
                if (source === undefined) return;
                event.preventDefault();
                const saved = document.createElement('a');
                saved.download = link.download || link.getAttribute('href').split('/').pop();
                saved.href = URL.createObjectURL(new Blob([source], {type: 'application/octet-stream'}));
                saved.click();
                setTimeout(() => URL.revokeObjectURL(saved.href), 10000);
            });
        }
    }
    for (const button of all('[data-copy]')) {
        button.onclick = async () => {
            const code = $('code', button.closest('figure'));
            try {
                await navigator.clipboard.writeText(code.textContent);
                say('Скопировано');
            } catch {
                const selection = getSelection();
                const range = document.createRange();
                range.selectNodeContents(code);
                selection.removeAllRanges();
                selection.addRange(range);
                say('Текст выделен. Скопируй его вручную.');
            }
        };
    }
    for (const modal of all('#search, #navigation')) {
        modal.addEventListener('click', event => {
            const rect = modal.getBoundingClientRect();
            if (event.target.closest('a, [data-close]') || event.clientX < rect.left || event.clientX > rect.right ||
                event.clientY < rect.top || event.clientY > rect.bottom) modal.close();
        });
    }
    $('#menu').onclick = () => $('#navigation').showModal();
    const search = $('#search'), query = $('#query'), results = $('#results'), status = $('#result-status');
    let loading = false;
    function openSearch() {
        if ($('dialog[open]')) return;
        if (document.activeElement === document.body) $('#find').focus({preventScroll: true});
        search.showModal();
        query.focus();
        query.select();
        if (window.sakustSearch) return showResults();
        if (loading) return;
        loading = true;
        status.textContent = 'Готовим поиск…';
        const script = document.createElement('script');
        script.src = 'search.js';
        script.onload = () => { loading = false; showResults(); };
        script.onerror = () => {
            loading = false;
            status.textContent = 'Не удалось загрузить поиск. Закрой окно и попробуй ещё раз.';
        };
        document.head.append(script);
    }
    function markedLine(parent, tag, text, terms) {
        const node = document.createElement(tag);
        const normalized = normal(text);
        let cursor = 0;
        while (cursor < text.length) {
            let index = -1, match;
            for (const term of terms) {
                const pos = normalized.indexOf(term, cursor);
                if (pos >= 0 && (index === -1 || pos < index)) { index = pos; match = term; }
            }
            if (index < 0) { node.append(text.slice(cursor)); break; }
            const mark = document.createElement('mark');
            mark.textContent = text.slice(index, index + match.length);
            node.append(text.slice(cursor, index), mark);
            cursor = index + match.length;
        }
        parent.append(node);
    }
    function showResults() {
        if (!window.sakustSearch) return;
        const text = normal(query.value.trim());
        const terms = text ? text.split(/\s+/).slice(0, 12) : [];
        const hits = [];
        for (const [href, title, heading, body] of window.sakustSearch) {
            const name = normal(title), sub = normal(heading), content = normal(body);
            if (!text && heading) continue;
            if (!terms.every(t => name.includes(t) || sub.includes(t) || content.includes(t))) continue;
            const exactTitle = text && !heading && (name === text || name.replace(/^\d+\. /, '') === text);
            const rank = (exactTitle ? 20 : name.includes(text) ? (heading ? 4 : 10) : 0) +
                (sub === text && text ? 12 : sub.includes(text) ? 6 : 0) + (content.includes(text) ? 2 : 0);
            const pos = terms.map(t => content.indexOf(t)).filter(n => n >= 0);
            const start = pos.length ? Math.max(0, Math.min(...pos) - 42) : 0;
            const fragment = (start ? '…' : '') + body.slice(start, start + 140) + (body.length > start + 140 ? '…' : '');
            hits.push({rank, href, title, heading, fragment});
        }
        const visible = hits.sort((a,b) => b.rank - a.rank).slice(0, text ? 40 : 7);
        results.replaceChildren();
        status.textContent = !text ? 'С чего начать' : !hits.length ? 'Совпадений нет. Попробуй другое слово.' :
            hits.length > visible.length ? `Первые ${visible.length} из ${hits.length} совпадений` : `Найдено совпадений — ${hits.length}`;
        for (const {href, title, heading, fragment} of visible) {
            const a = document.createElement('a');
            a.href = href;
            markedLine(a, 'strong', title + (heading ? ' · ' + heading : ''), terms);
            if (text) markedLine(a, 'span', fragment, terms);
            results.append(a);
        }
        results.scrollTop = 0;
    }
    $('#find').onclick = openSearch;
    if (/Mac|iPhone|iPad/.test(navigator.platform)) $('kbd').textContent = '⌘ K';
    query.addEventListener('input', showResults);
    document.addEventListener('keydown', event => {
        if ((event.ctrlKey || event.metaKey) && (event.code === 'KeyK' || event.key.toLowerCase() === 'k')) {
            event.preventDefault();
            openSearch();
        }
        if (!search.open) return;
        if (event.key === 'Escape') {
            event.preventDefault();
            search.close();
            return;
        }
        if (event.key === 'Enter' && event.target === query) {
            event.preventDefault();
            results.firstElementChild?.click();
        }
        if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
            const links = [query, ...results.children];
            const i = links.indexOf(document.activeElement);
            if (i < 0) return;
            event.preventDefault();
            links[(i + (event.key === 'ArrowDown' ? 1 : -1) + links.length) % links.length].focus();
        }
    });

    const toc = all('.toc nav a').map(a => [a, document.getElementById(a.getAttribute('href').slice(1))]);
    const tocBox = $('.toc');
    let active;
    function trackSection() {
        if (!tocBox.clientHeight) return;
        const cutoff = tocBox.getBoundingClientRect().top + 40;
        let next;
        for (const [a, el] of toc) {
            if (el.getBoundingClientRect().top > cutoff) break;
            next = a;
        }
        if (window.scrollY + window.innerHeight >= document.documentElement.scrollHeight - 2) next = toc.at(-1)[0];
        if (next === active) return;
        active?.removeAttribute('aria-current');
        active = next;
        if (active) {
            active.setAttribute('aria-current', 'location');
            if (active.offsetTop < tocBox.scrollTop || active.offsetTop + active.offsetHeight > tocBox.scrollTop + tocBox.clientHeight) {
                tocBox.scrollTop = active.offsetTop - tocBox.clientHeight / 3;
            }
        }
    }
    if (toc.length) {
        trackSection();
        window.addEventListener('scroll', trackSection, {passive:true});
        window.addEventListener('resize', trackSection);
    }
    for (const item of all('.mini-toc a')) item.onclick = () => { $('.mini-toc').open = false; };
    function openAnchor() {
        let id;
        try { id = decodeURIComponent(location.hash.slice(1)); } catch { return; }
        if (!id) return;
        const el = document.getElementById(id);
        if (el instanceof HTMLDetailsElement) {
            el.open = true;
            el.scrollIntoView({block:'start'});
        }
    }
    openAnchor();
    window.addEventListener('hashchange', openAnchor);
    function updateExercises() {
        for (const entry of exercises) {
            const complete = solved.has(entry.id);
            entry.classList.toggle('done', complete);
            const choices = $('fieldset', entry);
            if (choices) {
                $('button.correct', choices)?.classList.remove('correct');
                if (complete) choices.elements[Number(choices.dataset.answer)].classList.add('correct');
                $('.reason', entry).hidden = !complete;
            }
        }
        for (const counter of all('.exercise-progress')) {
            const group = all('.exercise', counter.parentElement);
            const total = group.filter(entry => solved.has(entry.id)).length;
            counter.textContent = `Решено ${total} из ${group.length}`;
        }
    }
    function solve(entry) {
        solved.add(entry.id);
        save(progressKey, JSON.stringify(snapshot()));
        updateExercises();
    }
    updateExercises();
    for (const form of all('.exercise form')) {
        const input = $('input', form), feedback = $('.feedback', form);
        input.oninput = () => { feedback.textContent = ''; input.removeAttribute('aria-invalid'); };
        form.onsubmit = e => {
            e.preventDefault();
            const correct = input.value.trim() === form.dataset.value;
            input.setAttribute('aria-invalid', !correct);
            feedback.textContent = correct ? 'Верно. Ответ совпал с выводом программы.' : 'Не совпало. Проследи вычисления ещё раз или раскрой объяснение.';
            feedback.classList.toggle('correct', correct);
            if (correct) solve(form.closest('.exercise'));
            else input.select();
        };
    }
    for (const entry of all('.diagnostic')) {
        const choices = $('fieldset', entry), feedback = $('.feedback', entry);
        for (const [index, button] of Array.from(choices.elements).entries()) {
            button.onclick = () => {
                const correct = index === Number(choices.dataset.answer);
                $('button.wrong', choices)?.classList.remove('wrong');
                feedback.classList.toggle('correct', correct);
                feedback.textContent = correct ? 'Верно. Компилятор принял исправление.' : 'Попробуй ещё раз. ' + button.dataset.hint;
                if (correct) solve(entry);
                else button.classList.add('wrong');
            };
        }
    }
    const filter = $('#filter');
    if (filter) filter.oninput = () => {
        const text = normal(filter.value.trim());
        let matches = 0;
        for (const group of all('.files')) {
            const full = normal($('summary', group).textContent).includes(text);
            let groupMatches = 0;
            for (const row of all('li', group)) {
                row.hidden = !(full || normal(row.textContent).includes(text));
                if (!row.hidden) groupMatches++;
            }
            group.hidden = !groupMatches;
            group.open = Boolean(text && groupMatches);
            matches += groupMatches;
        }
        $('#filter-status').textContent = !text ? '' : matches ? `Найдено программ — ${matches}` : 'Ничего не найдено. Попробуй другое название.';
    };
})();
