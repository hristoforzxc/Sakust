export const repository = 'https://github.com/hristoforzxc/Sakust';
export const tracks = [
    [1, 'Основы языка', 'Напиши программу, которая принимает заказ и считает сдачу.', 'terminal'],
    [9, 'Данные и алгоритмы', 'Разбери CSV, JSON и WAV. Проверь скорость и расход памяти.', 'braces'],
    [17, 'Первый проект', 'Собери журнал складских операций, протестируй и выпусти его.', 'cube'],
    [21, 'Базы данных и HTTP', 'Сохрани остатки в SQLite и подключи к складу две кассы.', 'database'],
    [29, 'Надёжность сервиса', 'Восстанови продажи после сбоя и собери отчёт по выгрузкам.', 'layers'],
    [37, 'Инструменты разработчика', 'Настрой сборку, запусти фоновые задачи и доставь библиотеку.', 'gear'],
    [42, 'Прикладные задачи', 'Сверь выплаты, найди потерянные переводы и измерь задержки HTTP.', 'graph'],
    [46, 'От требований до выпуска', 'Подготовь отчёт по заказам и докажи, что его можно отдать складу.', 'list'],
    [49, 'Текст и обмен данными', 'Проверь типы данных в JSON и выбери ширину полей для журнала сообщений.', 'braces'],
];
export const esc = s => s.replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;').replaceAll('"', '&quot;');
const paths = {
    play: 'M6 4.5 20 12 6 19.5Z', stop: 'M5 5h14v14H5z', format: 'M3 5h18M9 10h11M9 15h9M3 20h18M3 10l3 2.5L3 15',
    folder: 'M2 6V4h8l2 3h10v13H2V6ZM2 10h20', reset: 'M3 4v6h6M3.5 10a9 9 0 1 1 .5 6',
    search: 'M20.8 20.8l-5.5-5.5M17.5 10a7.5 7.5 0 1 1-15 0 7.5 7.5 0 1 1 15 0Z',
    arrow: 'M3 12h17m-7-7 7 7-7 7', back: 'M21 12H4m7 7-7-7 7-7', down: 'M12 3v17M5 13l7 7 7-7',
    external: 'M6 18 18 6M7 6h11v11', more: 'M6 9l6 6 6-6', next: 'M9 6l6 6-6 6',
    menu: 'M3 6h18M3 12h18M3 18h18', close: 'M5 5l14 14M19 5 5 19', check: 'm4 12 5 5L20 6',
    sun: 'M17 12a5 5 0 1 1-10 0 5 5 0 1 1 10 0ZM12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5m11 11L19 19M5 19l1.5-1.5m11-11L19 5',
    moon: 'M21 13.1A9.2 9.2 0 1 1 10.9 3 7.2 7.2 0 0 0 21 13.1Z',
    github: 'M9 22v-3.4c-3.9 1.3-4.3-2-5.8-2.5M15 22v-3.5a3.3 3.3 0 0 0-1-2.5c3.3-.3 6.6-1.5 6.6-7.1 0-1.5-.5-2.7-1.4-3.6.3-1 .2-2.4-.3-3.5-1.7 0-3.1.8-4 1.5a14 14 0 0 0-5.8 0c-.9-.7-2.3-1.5-4-1.5-.5 1.1-.6 2.5-.3 3.5a5 5 0 0 0-1.4 3.6c0 5.6 3.3 6.8 6.6 7.1a3.3 3.3 0 0 0-1 2.5',
    copy: 'M8 8h12v13H8zM4 16H3V3h12v1', download: 'M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5',
    book: 'M12 6Q8 3 2 5v14q6-2 10 1 4-3 10-1V5q-6-2-10 1v14', terminal: 'M3 4h18v16H3zM7 9l3 3-3 3m6 0h4',
    braces: 'M8 3H7q-2 0-2 2v4q0 3-3 3 3 0 3 3v4q0 2 2 2h1m8 0h1q2 0 2-2v-4q0-3 3-3-3 0-3-3V5q0-2-2-2h-1M10 12h.1m4 0h.1',
    cube: 'm12 2 9 5v10l-9 5-9-5V7zM3 7l9 5 9-5M12 12v10M7.5 4.5l9 5',
    database: 'M20 6c0 4-16 4-16 0s16-4 16 0ZM4 6v12c0 4 16 4 16 0V6M4 12c0 4 16 4 16 0',
    layers: 'M12 2 2 7l10 5 10-5-10-5ZM2 12l10 5 10-5M2 17l10 5 10-5',
    gear: 'M15.5 12a3.5 3.5 0 1 1-7 0 3.5 3.5 0 1 1 7 0ZM10 2h4l.6 2.6 2.3 1.2 2.6-.7 2 3.5-2 1.8v3.2l2 1.8-2 3.5-2.6-.7-2.3 1.2L14 22h-4l-.6-2.6-2.3-1.2-2.6.7-2-3.5 2-1.8v-3.2l-2-1.8 2-3.5 2.6.7 2.3-1.2Z',
    graph: 'M3 3v17h18M6 14l5-5 3 3 7-7M15 5h6v6', list:'M3 5h1m4 0h13M3 12h1m4 0h13M3 19h1m4 0h13',
};
export const icon = name => `<svg aria-hidden="true" class="icon i-${name}" viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="${paths[name]}"/></svg>`;
function plural(n, one, some, many) {
    return `${n} ${n % 100 > 10 && n % 100 < 15 ? many : n % 10 === 1 ? one : n % 10 >= 2 && n % 10 <= 4 ? some : many}`;
}
const chapterCount = n => plural(n, 'глава', 'главы', 'глав');
const solutionsCount = n => plural(n, 'программа', 'программы', 'программ');
const brand = `<a class="brand" href="index.html"><img width="40" height="40" src="assets/sakust-avatar.svg" alt="">Sakust</a>`;
function progress(count) {
    return `<div class="progress"><div><span>Пройдено</span> <strong data-progress>0 из ${count}</strong></div><progress aria-label="Пройденные главы" max="${count}" value="0"></progress></div>`;
}
export function layout(data, page, title, body) {
    const {version, chapters, lab, diagnostics} = data;
    const exerciseIds = [...tasks.map(([n]) => 'task-' + chapters[n - 1].num), ...diagnostics.map(d => d.id)];
    const navLink = (href, text) => `<a href="${href}"${page === href.split('#')[0] ? ' aria-current="page"' : ''}>${text}</a>`;
    const navigation = navLink('index.html#course', 'Курс') + navLink('practice.html', 'Практика') + (lab ? navLink('lab.html', 'Тренажёр') : '') + (data.play ? navLink('play.html', 'Редактор') : '') + navLink('reference.html', 'Справочник');
    return `<!doctype html>
<html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>${esc(title)} · ${page === 'index.html' ? 'Курс программирования' : 'Sakust'}</title>
<meta name="description" content="${esc(title)}. Практический курс программирования на Sakust с исходниками, заданиями и разбором результатов.">
<meta name="theme-color" content="#0b1721"><link rel="icon" href="assets/sakust-avatar.svg" type="image/svg+xml">
<script>try{if(localStorage.getItem('sakust:theme')==='light')document.documentElement.dataset.theme='light'}catch{}</script>
<link rel="stylesheet" href="style.css"><script defer src="app.js"></script>
${page === 'lab.html' ? '<link rel="stylesheet" href="lab/lab.css"><script defer src="lab/lab.js"></script>' : ''}
${page === 'play.html' ? '<link rel="stylesheet" href="play/editor.css"><script defer src="play/editor.js"></script>' : ''}</head>
<body${data.play ? ' class="with-play"' : ''} data-chapters="${chapters.length}" data-exercises="${exerciseIds.join(' ')}">
<a class="skip button" href="#main">К содержанию</a>
<header class="header"><div class="bar wrap">${brand}
<nav class="navigation" aria-label="Основное меню">${navigation}</nav>
<div class="tools"><button type="button" class="search-button" aria-label="Поиск по курсу" aria-haspopup="dialog" id="find">${icon('search')}<span>Поиск по курсу</span><kbd>Ctrl K</kbd></button>
<button type="button" class="tool" id="theme" aria-label="Светлая тема" title="Светлая тема">${icon('sun')}${icon('moon')}</button>
<a class="tool github" href="${repository}" target="_blank" rel="noopener noreferrer" aria-label="Sakust на GitHub" title="Sakust на GitHub">${icon('github')}</a>
<button type="button" class="tool" id="menu" aria-label="Меню" aria-haspopup="dialog">${icon('menu')}</button></div></div></header>
${body}
<footer class="footer"><div class="wrap">${brand}<span>Версия ${version}</span><nav aria-label="Материалы"><a href="course.html">Контрольные работы</a><a href="comparison.html">Сравнение языков</a><a href="benchmarks.html">Измерения</a><a href="${repository}" rel="noopener noreferrer" target="_blank">GitHub ${icon('external')}</a></nav></div></footer>
<dialog id="navigation" aria-label="Навигация"><div class="dialog-top">${brand}<button data-close aria-label="Закрыть меню">${icon('close')}</button></div>
<nav aria-label="Мобильное меню">${navigation}<a href="course.html">Контрольные работы</a><a href="${repository}">GitHub ${icon('external')}</a></nav></dialog>
<dialog id="search" aria-label="Поиск по курсу"><div class="dialog-top">${icon('search')}<input id="query" aria-label="Поисковый запрос" maxlength="200" type="search" autocomplete="off" placeholder="Тема, термин или код" autofocus><button data-close aria-label="Закрыть поиск">${icon('close')}</button></div>
<div id="result-status" role="status"></div><nav id="results" aria-label="Результаты поиска"></nav></dialog>
<div id="notice" role="status"></div><noscript><p class="wrap">Включи JavaScript для поиска, проверки ответов и сохранения прогресса. Все главы и исходники доступны по ссылкам.</p></noscript>
</body></html>`;
}
export function home({chapters, groups, solutions, version, lab, play}) {
    const start = play
        ? `<a href="play.html#sample-${chapters[0].examples[0].name}">Открой первую программу</a> в браузере без установки. Замени 7 на 8 и нажми «Запустить».`
        : 'Начни с первой программы в терминале.';
    return `<main id="main" tabindex="-1" class="wrap home">
    <section class="hero"><div class="hero-copy">
    <div class="eyebrow"><span class="pixel"></span>Практический курс <span class="version">v${version}</span></div>
    <h1>Sakust <span>с нуля</span></h1>
    <p>${start} Собери складской сервис с базой данных, HTTP и защитой от повторных списаний.</p>
    <div class="actions"><a class="button" id="resume" href="${chapters[0].href}"><span>Начать обучение</span> ${icon('arrow')}</a>${lab ? `<a href="lab.html" class="text-link">${icon('terminal')} Тренажёр</a>` : `<a href="#course" class="text-link">Все главы ${icon('down')}</a>`}</div>
    <p class="counts">${icon('book')} <a href="#course">${chapterCount(chapters.length)}</a> <i></i> ${icon('braces')} <a href="practice.html#library">${solutionsCount(solutions.size)}</a> <i></i> <a href="#projects">2 проекта</a></p>
    </div><img class="hero-art" src="workshop.png" width="364" height="248" alt="" fetchpriority="high"></section>
    ${play ? `<section class="demo" aria-labelledby="demo-title"><div>
    <h2 id="demo-title"><a href="demos/search.html">Поиск по переписке ${icon('arrow')}</a></h2>
    <p>Попробуй приложение на Sakust. Оно ищет сообщения в браузере и работает без сети.</p></div>
    <a class="text-link" href="demos/search.html" download="Sakust-search.html" aria-label="Скачать HTML для поиска по переписке">${icon('download')} Скачать HTML</a></section>
    <section class="demo" aria-labelledby="sync-title"><div>
    <h2 id="sync-title"><a href="demos/sync.html">Синхронизация чатов ${icon('arrow')}</a></h2>
    <p>Повтори доставку, восстанови пропущенное событие и проверь счётчики в снимке.</p></div>
    <a class="text-link" href="demos/sync.html" download="Sakust-sync.html" aria-label="Скачать HTML для синхронизации чатов">${icon('download')} Скачать HTML</a></section>` : ''}
    <section id="course" aria-labelledby="plan"><div class="section-head"><h2 id="plan">Программа курса</h2>${progress(chapters.length)}</div>
    <div class="chapters">${groups.map(({title, summary, chapters: list, art}, i) => `
    <details class="unit" ${i === 0 ? 'open' : ''} id="unit-${i+1}"><summary>
    <span class="unit-icon">${icon(art)}</span><span class="unit-title"><strong>${title}</strong><span>${summary}</span></span>
    <span class="unit-size">${chapterCount(list.length)}</span>${icon('more')}</summary>
    <ol>${list.map(c => `<li><a data-chapter="${c.num}" href="${c.href}"><span class="num">${c.num}</span><strong>${esc(c.title)}</strong><span class="goal">${esc(c.goal)}</span><span class="status">${icon('check')}${icon('next')}</span></a></li>`).join('')}</ol></details>`).join('')}</div>
    <p id="storage-hint">Отмечай пройденные главы в конце урока. Прогресс хранится в этом браузере.</p>
    <details id="transfer"><summary>${icon('download')} Перенести прогресс ${icon('more')}</summary>
    <p>Скачай файл с отметками глав, решёнными заданиями и номером последней открытой главы. На другом устройстве открой его здесь. Отметки объединятся. Если глава из файла ещё не пройдена, кнопка «Продолжить» откроет её.</p>
    <div><button type="button" id="export">Скачать JSON</button>
    <button type="button" id="import">Открыть JSON</button><input id="progress-file" hidden type="file" accept=".json,application/json" aria-label="Файл прогресса"></div>
    <p id="transfer-status" role="status"></p></details></section>
    <section id="projects" class="capstone"><div><div class="eyebrow">Проект по сервисам</div><h2>Что случится, если касса потеряет ответ?</h2><p>Воспроизведи сбой, повтори продажу и докажи по журналу, что товар списан всего один раз.</p></div><a href="practice.html#project" class="button">Проверить кассу ${icon('arrow')}</a></section>
    <section class="capstone"><div><div class="eyebrow">Итоговый проект</div><h2>Можно ли отдать отчёт складу?</h2><p>Найди заказ с изменённым номером, останови выпуск и проверь, что прошлый отчёт сохранился.</p></div><a href="practice.html#release" class="button">Проверить отгрузку ${icon('arrow')}</a></section>
    </main>`;
}
function chapterNav({groups, resources, chapters}, page) {
    return `<aside class="sidebar"><a href="index.html#course" class="back">${icon('back')} Программа курса</a>
    ${progress(chapters.length)}<nav aria-label="Все главы">${groups.map(group => `<details ${group.chapters.includes(page) ? 'open' : ''}><summary>${group.title}${icon('more')}</summary>
    ${group.chapters.map(c => `<a data-chapter="${c.num}" ${c === page ? 'aria-current="page"' : ''} href="${c.href}"><span class="num">${c.num}</span><span>${esc(c.title)}</span>${icon('check')}</a>`).join('')}</details>`).join('')}
    <div class="extras">${resources.map(r => `<a href="${r.href}" ${r === page ? 'aria-current="page"' : ''}>${esc(r.title)}</a>`).join('')}</div></nav></aside>`;
}
function projectDownload(project) {
    return `<a href="${project.file}" download data-source="${esc(project.source)}">Скачать протокол (.md) ${icon('download')}</a>`;
}
function projectStart(projects, page) {
    return `<p>Для выполнения нужны <a href="01-start.html#найди-папку-проекта">исходники проекта и компилятор</a>. В комплекте Windows открой папку <code>src</code>. В отдельном архиве сайта есть инструкции и шаблоны. Заполни прогнозы до первого запуска.</p>
    <p><a href="${page}">Открыть пошаговый протокол</a> · ${projectDownload(projects.get(page))}</p>`;
}
export function lesson(data, page) {
    const {chapters,groups,lab} = data;
    const {file,num,headings,examples} = page;
    const problem = lab && ({'02':'cart', '06':'words', '09':'records', '10':'records', '46':'threshold', '48':'release'})[num];
    const trainerLink = problem ? `<a class="to-library" href="lab.html#${problem}">${icon('terminal')} Перейти к тренажёру</a>` : '';
    const next = chapters[+num], prev = chapters[+num - 2];
    const headingLinks = headings.map(h => `<a href="#${esc(h.id)}">${esc(h.label)}</a>`).join('');
    const toc = `${headingLinks}${num ? '<a href="#checkpoint">Проверка навыка</a>' : ''}`;
    const group = groups.find(g => g.chapters.includes(page));
    const footer = num ? `<section id="checkpoint"><h2>Проверка навыка</h2><p>${esc(page.check)}.</p>
        <button class="button" type="button" id="complete" data-number="${num}" aria-pressed="false">${icon('check')}<span>Отметить главу пройденной</span></button>${trainerLink}</section>
        <nav class="pager" aria-label="Переход между главами"><a rel="prev" href="${prev?.href ?? 'index.html#course'}">${icon('back')}<span><small>Назад</small>${esc(prev?.title ?? 'Программа курса')}</span></a>
        <a rel="next" href="${next?.href ?? 'practice.html#release'}"><span><small>Дальше</small>${esc(next?.title ?? 'Выпуск отчёта для склада')}</span>${icon('arrow')}</a></nav>` : '';
    return `<div class="reader">${chapterNav(data, page)}<main id="main" tabindex="-1">
    <div class="trail"><a href="index.html#course">Курс</a>${icon('next')}${num ? `<span>${group.title}</span>${icon('next')}<span>Глава ${num}</span>` : '<span>Материалы</span>'}</div>
    ${toc ? `<details class="mini-toc"><summary>${icon('list')} На странице ${icon('more')}</summary><nav>${toc}</nav></details>` : ''}
    <article${['compiler.html','benchmarks.html'].includes(page.href) ? ' lang="en"' : ''}>${data.projects.has(page.href) ?
        `<p class="worksheet"><a href="practice.html#${page.href === 'checkout.html' ? 'project' : 'release'}">Условие проекта</a> · ${projectDownload(data.projects.get(page.href))}</p>` : ''}${page.html}</article>
    <div class="source"><a href="${repository}/blob/main/${file}" target="_blank" rel="noopener noreferrer">Исходник на GitHub ${icon('external')}</a></div>
    ${footer}</main>
    <aside class="toc">${toc ? `<strong>На странице</strong><nav aria-label="На странице">${toc}</nav>` : ''}
    ${examples.length ? `<a class="to-library" href="practice.html#library-${num}">${icon('braces')} ${solutionsCount(examples.length)}</a>` : ''}</aside></div>`;
}

// Chapter, solution and stdout line are one-based. The complete code and the expected line
// come from checked Markdown, so a question cannot silently drift from a revised example.
const tasks = [
    [1, 2, 2, 'Первая накладная', 'Что напечатает вторая команда print?', 'В кавычках плюс остаётся знаком. В следующей строке складываются два целых числа.', '12'],
    [2, 3, 2, 'Деление с остатком', 'Сколько человек получат на копейку больше? Введи вторую строку вывода.', 'После трёх выплат по 333 копейки остаются две копейки. По одной получат первые два человека.', '2'],
    [3, 1, 3, 'Граница цикла', 'Сколько копеек получит последний человек?', 'Индексы идут от 0 до 2. Только 0 и 1 меньше остатка от деления 1001 на 3.', '333'],
    [5, 1, 1, 'Размер строки', 'Каким будет первое число на экране?', 'len считает байты UTF-8. Латинская A занимает один байт, две русские буквы по два, кот ещё четыре.', '9'],
    [6, 1, 2, 'Общий массив', 'Какую длину покажет первый вызов len(view)?', 'У stock и view общий массив. reserve меняет вместимость, push добавляет в конец один элемент.', '3'],
    [7, 1, 3, 'Копия структуры', 'Что напечатает последняя строка? Введи текст без кавычек.', 'В двух структурах свои поля stock, но notes указывает на одно и то же хранилище.', 'sale'],
    [10, 1, 2, 'Число в JSON', 'Как выглядит числовая запись во второй строке вывода?', 'Метод text сохраняет исходную запись числа вместе с конечным нулём. Преобразования во Float здесь нет.', '1.50'],
    [14, 1, 2, 'Порядок байтов', 'Какое число вернёт u32le?', 'Младший байт идёт первым. Сложи 128 и 187 × 256.', '48000'],
    [18, 1, 2, 'Отказ в продаже', 'Что напечатает второй вызов next_balance?', 'Списать шесть при остатке пять нельзя. Функция проверяет границу до сложения и возвращает признак отказа.', '-1'],
    [25, 1, 4, 'Отложенный вызов', 'Введи строку, которую напечатает send.', 'Аргументы вычисляются при регистрации defer. Присваивание десятки происходит позже.', 'send 7:8'],
    [39, 1, 2, 'Фоновая задача', 'Каким сообщением завершится вторая попытка забрать результат?', 'Копирование job даёт второй доступ к той же задаче. Первый join уже забрал единственный результат.', 'closed task'],
    [45, 2, 2, 'Свёртка массива', 'Какое число напечатает вторая строка в main?', 'Свёртка стартует с единицы. После обработки цифр 2, 0 и 4 состояние последовательно равно 12, 120 и 1204.', '1204'],
    [46, 1, 4, 'Новый порог задержки', 'Сколько миллисекунд сверх порога набралось при втором вызове report?', 'Порог теперь 219 мс. Два запроса превысили его на 81 и 1 мс. Захваченный limit одинаков для всех элементов в рамках одного вызова report.', '82'],
    [47, 1, 2, 'Нули в начале номера', 'Что напечатает print(fields[0]) после перестановки полей?', 'pick создаёт новый массив. Первое поле исходной записи остаётся строкой, а ведущие нули входят в номер заказа.', '007'],
    [48, 1, 2, 'Потерянный заказ', 'Какой номер записи вернёт второй вызов first_change в main?', 'Заголовок занимает запись 1, два совпавших заказа занимают записи 2 и 3. На месте третьего заказа файл уже закончился.', '4'],
    [49, 2, 1, 'Порядок подстановки', 'Какую строку ты увидишь первой?', 'Ещё при создании line программа вызывает read_count слева направо. Первое сообщение появится до печати собранной строки.', 'Считали чай'],
    [50, 1, 6, 'Ноль в кавычках', 'Для строки ввода {&quot;stock&quot;:&quot;0&quot;} запиши обе колонки с пробелами и чертой.', 'При разборе текста слева получается число 0. Справа stringify сохраняет исходный тип поля и добавляет кавычки.', '0 | "0"'],
    [51, 1, 3, 'Нулевой лимит', 'Какую строку напечатает программа для запроса <code>{&quot;limit&quot;:0}</code>?', 'У поля limit есть целое значение 0. Ветка Present сохраняет его. Только отсутствие ключа оставляет прежний лимит, а null снимает ограничение.', 'set 0'],
    [52, 2, 2, 'Запоздалое сообщение', 'Сколько непрочитанных останется во второй строке вывода?', 'При прочтении счётчик обнулился. Последний принятый номер равен 10, поэтому повтор с номером 9 ничего не меняет.', '0'],
];
function repairExercise(task, chapters, highlight, open) {
    const {id, chapter, example, line, left, broken, right, message, choices, answer, title, prompt, reason} = task;
    const c = chapters[chapter - 1], sample = c.examples[example - 1];
    if (!sample.code.includes(left + choices[answer][0] + right)) throw Error('Review diagnostic for ' + sample.name);
    return `<details class="exercise diagnostic" id="${id}" ${open ? 'open' : ''}>
        <summary><span class="num">${c.num}</span>${esc(title)}${icon('check')}${icon('more')}</summary>
        <div><p>${esc(prompt)}</p>
        <figure class="block"><figcaption><span>${sample.name} · строка ${line}</span></figcaption>
        <pre><code>${highlight(left)}<mark>${esc(broken)}</mark>${highlight(right)}</code></pre></figure>
        <p class="diagnosis"><strong>Сообщение компилятора</strong><code lang="en">${esc(message)}</code></p>
        <fieldset data-answer="${answer}"><legend>Чем заменить выделенный код?</legend>
        ${choices.map(([code, hint]) => `<button type="button" data-hint="${esc(hint)}"><code>${esc(code)}</code></button>`).join('')}
        </fieldset><p class="feedback" role="status"></p>
        <p class="reason" hidden>${esc(reason)}</p>
        <a href="${c.href}#example-${example}">Пример ${example} в главе ${c.num} ${icon('arrow')}</a></div></details>`;
}
export function practice({play, playable, chapters, solutions, lab, diagnostics, projects, events}, highlight) {
    const exercises = tasks.map(([chapter, index, line, name, prompt, reason, expected], i) => {
        const c = chapters[chapter - 1], sample = c.examples[index - 1];
        const answer = sample.expected.split('\n')[line - 1];
        if (answer !== expected) throw Error('Review prediction exercise for ' + sample.name);
        const id = 'task-' + c.num;
        return `<details class="exercise" id="${id}" ${!i ? 'open' : ''}><summary><span class="num">${c.num}</span>${name}${icon('check')}${icon('more')}</summary>
        <div><p>${prompt}</p><figure class="block"><figcaption><span>${sample.name}</span>
        <a href="solutions/${sample.name}" download aria-label="Скачать ${sample.name}">${icon('download')}</a>
        <button type="button" data-copy aria-label="Копировать программу">${icon('copy')}</button></figcaption>
        <pre tabindex="0"><code>${highlight(sample.code)}\n</code></pre></figure>
        <form data-value="${esc(answer)}"><label for="answer-${c.num}">Твой ответ</label><div><input type="text" id="answer-${c.num}" autocomplete="off" required spellcheck="false" maxlength="100"><button class="button">Проверить</button></div>
        <p class="feedback" role="status"></p></form>
        <details class="explain"><summary>Ответ и объяснение</summary><p><code>${esc(answer)}</code> · ${esc(reason)}</p></details>
        <a href="${c.href}#example-${index}">Разбор в главе ${c.num} ${icon('arrow')}</a></div></details>`;
    });
    const library = chapters.map(c => `<details class="files" id="library-${c.num}"><summary><span class="num">${c.num}</span>${esc(c.title)} ${icon('more')}</summary><ul>
    ${c.examples.map(({name, label},i) => `<li><a href="${c.href}#example-${i+1}">${i+1}. ${esc(label.replace(/^\d+\.\s*/, ''))}</a>${playable[name] ? `<a class="open-editor" aria-label="Открыть ${name} в редакторе" href="play.html#sample-${name}">${icon('play')} В редактор</a>` : ''}<a href="solutions/${name}" download data-source="${esc(solutions.get(name))}">${esc(name)} ${icon('download')}</a></li>`).join('')}</ul></details>`).join('');
    return `<main id="main" tabindex="-1" class="practice wrap">
    <div class="eyebrow"><span class="pixel"></span>Практикум</div><h1>Проверь себя</h1>
    <nav class="jump" aria-label="Разделы практикума"><a href="#exercises">Предскажи вывод</a><a href="#diagnostics">Исправь ошибку</a><a href="coding.html#пять-заданий-с-проверкой-своего-кода">Напиши код</a><a href="#project">Касса и сервис</a><a href="#release">Выпуск отчёта</a><a href="#library">Все решения</a>${lab ? `<a href="lab.html">Тренажёр ${icon('arrow')}</a>` : ''}</nav>
    <section id="exercises"><h2>Предскажи вывод</h2>${lab ? `<p>Хочешь менять входные данные? Открой тренажёр и попробуй <a href="lab.html#cart">расчёт покупки</a>, <a href="lab.html#words">подсчёт слов</a>, <a href="lab.html#records">разбор CSV</a> или <a href="lab.html#threshold">поиск превышений</a>.</p>` : ''}<p>Прочитай программу и введи одну строку. Браузер сравнит её с ожидаемым выводом из главы. Для запуска своего кода ${play ? '<a href="play.html">открой редактор</a> или ' : ''}<a href="${chapters[0].href}">установи компилятор</a>.</p>
    <p class="exercise-progress" id="exercise-progress" role="status">Решено 0 из ${exercises.length}</p>${exercises.join('')}</section>
    <section id="diagnostics"><h2>Исправь ошибку</h2>
    <p>Прочитай сообщение компилятора и выбери замену для выделенного фрагмента. При ошибке появится подсказка. После верного ответа ты увидишь объяснение.</p>
    <p class="exercise-progress" id="diagnostic-progress" role="status">Решено 0 из ${diagnostics.length}</p>
    ${diagnostics.map((task, i) => repairExercise(task, chapters, highlight, i === 0)).join('')}</section>
    <section id="project"><div class="eyebrow">Самостоятельная работа</div><h2>Касса не дождалась ответа</h2>
    <p>На складе семь пачек чая. Перед обрывом связи касса отправила продажу двух пачек с номером <code>s3</code>. Оператор повторил запрос. Нужно установить, что произошло, и показать, как продолжить работу после сбоя.</p>
    ${projectStart(projects, 'checkout.html')}
    <p>Собери <code>ledger_db</code>, <code>inventory_api</code> и <code>outbox</code> по <a href="${chapters[30].href}">инструкции из главы 31</a>. Из раздела 3 возьми только три команды сборки. Убедись, что в <code>build/lesson31</code> ещё нет учебных баз <code>shop.db</code> и <code>queue.db</code>. Если они уже есть, используй для этого опыта другие имена во всех командах. Не загружай в очередь весь журнал. Из файла <a href="${repository}/blob/main/examples/ledger/events.jsonl">events.jsonl</a> понадобятся первая и третья строки. Вторую и четвёртую пропусти.</p>
    <figure class="block"><figcaption><span>Поставка и продажа · JSONL</span><button type="button" data-copy aria-label="Копировать две записи">${icon('copy')}</button></figcaption><pre tabindex="0"><code>${esc(events[0])}\n${esc(events[2])}\n</code></pre></figure>
    <p>Используй две отдельные учебные базы. В журнале склада создай поставку <code>s1</code> на семь пачек, в очереди кассы одну продажу <code>s3</code> на две. Передай продажу в <code>ledger_db</code> до отправки очереди. Так ты получишь состояние сразу после потери ответа. В первой консоли выполни <code>build/lesson31/api.exe build/lesson31/shop.db 0 1</code>. Последняя единица разрешает один запрос. Во второй консоли задай <code>$base</code> равным напечатанному адресу и выполни <code>build/lesson31/till.exe flush build/lesson31/queue.db $base 10000 1</code>. После этого сервер завершится. Для проверки HTTP 409 запусти его снова и подставь новый адрес.</p>
    <ol class="brief"><li><strong>Сформулируй правило повтора.</strong> Какие поля должны совпадать, если номер уже встречался? Что делать с тем же номером и другой суммой списания? <a href="${chapters[17].href}">Глава 18</a>.</li>
    <li><strong>Сними показания.</strong> Сохрани строки <code>events</code>, остаток и состояние очереди после поставки, после потери ответа и после повтора. <a href="${chapters[30].href}">Глава 31</a>.</li>
    <li><strong>Попробуй нарушить правило.</strong> Подай с тем же <code>id</code> списание трёх пачек. Затем на отдельной копии повтори попытку с новым номером. Сравни ответы и проверь состояние в SQLite. <a href="${chapters[23].href}">Глава 24</a>.</li>
    <li><strong>Передай проект.</strong> Опиши команды запуска, версии инструментов, состояние до и после, критерий остановки и восстановление из проверенной копии. Дай другому разработчику воспроизвести опыт. <a href="${chapters[31].href}">Глава 32</a>.</li></ol>
    <h3>Что приложить к решению</h3><p>Приложи сценарий, который можно запустить в пустой папке, и три снимка состояния. В каждом покажи все строки <code>events</code>, остаток из <code>balances</code> и признак <code>confirmed_ms IS NOT NULL</code> из <code>outbox</code>. Проверка должна падать, если убрать из сценария повторную отправку.</p>
    <details class="review"><summary>Проверить результаты ${icon('more')}</summary>
    <p>После поставки в базе склада одно событие и 7 пачек. После продажи событий два, чая 5, а очередь всё ещё ждёт подтверждения. После повтора на складе те же две записи, те же 5 пачек и у кассы одно подтверждение.</p>
    <p>Изменение <code>delta</code> при старом номере даёт конфликт и HTTP 409. В копии базы с пятью пачками новая продажа трёх пачек под другим номером добавляет третье событие и оставляет две пачки.</p>
    <p>Для защиты проекта объясни, почему совпадения итогового остатка недостаточно. Предложи две разные истории с одинаковым итогом и покажи, как твоя проверка различит их.</p></details></section>
    ${releaseProject(chapters, lab, projects)}
    <section id="library"><h2>Все решения</h2><p>В курсе ${solutionsCount(solutions.size)}.${play ? ` В браузере можно запустить ${solutionsCount(Object.keys(playable).length)}.` : ''} Перейди к разбору для входных данных и команд запуска или скачай файл <code>.sak</code>. Примеры с импортом <code>order_release</code> запускай в проекте с манифестом из <a href="${chapters[47].href}">главы 48</a>.</p>
    <label class="filter"><span>Найти решение</span><input type="search" id="filter" placeholder="Название главы, файла или темы"></label>
    <p id="filter-status" role="status"></p>${library}</section></main>`;
}

function releaseProject(chapters, lab, projects) {
    return `<section id="release"><div class="eyebrow">Задача старшего разработчика</div>
    <h2>Можно ли отдать отчёт складу?</h2>
    <p>Две версии отчёта содержат по три заказа на шесть единиц товара. В одной версии у последнего заказа изменили номер. Реши, по каким признакам дежурный сможет разрешить отгрузку, остановить выпуск или вернуть предыдущий файл.</p>
    ${lab ? '<p>Начни с <a href="lab.html#release">трёх заказов в тренажёре</a>. В этом коротком примере нет заголовка. В полном проекте заголовок считается первой записью CSV.</p>' : ''}
    ${projectStart(projects, 'release.html')}
    <p>Пройди <a href="${chapters[45].href}">главу 46</a> о лямбдах, возьми входной CSV и команду <code>select_csv</code> из <a href="${chapters[46].href}">главы 47</a>. Сохрани копию успешного отчёта отдельно. В <a href="${chapters[47].href}">главе 48</a> понадобится пакет <a href="${repository}/tree/main/examples/order_release">order_release</a>. Собери его из корня репозитория командой <code>python -m sakust build examples/order_release -o build/lesson48/order_release.exe</code>.</p>
    <ol class="brief"><li><strong>Задай условия приёмки.</strong> Опиши соответствие строк и столбцов исходника и отчёта. Укажи, когда сравниваешь числа и когда сохраняешь точную запись. Найди случай, где <code>007</code> и <code>7</code> дают разные результаты.</li>
    <li><strong>Подготовь контрольные файлы.</strong> Оставь один верный вариант. В трёх копиях по отдельности подмени номер последней записи, убери её и добавь копию первой. В разборе главы 48 подменяют первый номер. В этом задании измени последний. Сохрани многострочное поле. Для каждого файла запиши прогноз до запуска программы.</li>
    <li><strong>Проверь последствия.</strong> Перед каждым запуском положи в выходной файл известное прежнее содержимое. Сохрани код завершения, оба потока вывода и результат побайтного сравнения файла с копией. Объясни, почему сверка числа строк и суммы пропустит одну из ошибок.</li>
    <li><strong>Передай выпуск.</strong> Укажи, кто фиксирует исходную выгрузку, как исключить одновременное изменение файла и как проверить откат. Попроси коллегу прогнать четыре сценария по твоей инструкции и заменить одно условие приёмки. Добавь тест на новое требование.</li></ol>
    <details class="review"><summary>Критерии приёмки ${icon('more')}</summary>
    <p>Успешная проверка завершается с кодом 0. В отчёте заголовок <code>sku,id,qty,note</code>, три записи в исходном порядке и шесть единиц товара. Номера, количество в исходной записи, запятые и переводы строк в полях сохранены.</p>
    <p>Во всех трёх отрицательных сценариях код равен 1, стандартный вывод пуст, причина и номер логической записи идут в stderr. Подмена и пропажа последнего заказа обнаруживаются на записи 4 с учётом заголовка, лишний заказ на записи 5. Прежний файл во всех трёх случаях совпадает с копией побайтно.</p>
    <p>Проверка передачи пройдена, если другой разработчик воспроизвёл результаты из чистой копии, вернул прошлую версию и смог объяснить, какие записи останутся за границами проверки. Например, сравнение двух файлов не обнаружит заказ, который изначально не попал ни в один из них.</p></details></section>`;
}
