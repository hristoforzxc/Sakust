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
