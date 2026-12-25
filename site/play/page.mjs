import {execFileSync} from 'node:child_process';
import {readFileSync, writeFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {icon, esc} from '../views.mjs';

const labs = [
    ['cart', 'Скидка', '7 120'], ['words', 'Словарь', 'липа дуб липа'],
    ['records', 'CSV в JSON', '1,Солярис\n2,Дюна'], ['threshold', 'Замыкание', '200 40 300 200 220 40'],
    ['release', 'Отгрузка', '007,2,007,2\n7,3,7,3\n010,1,010,1'],
];

export function exampleList({chapters, playable, exercises}, read) {
    if (labs.length !== Object.keys(exercises).length || labs.some(([id]) => !exercises[id]?.inputs.length)) {
        throw Error('Training programs and practice tests disagree');
    }
    const samples = [
        {id: 'books', label: 'Книжная лавка', source: read('site/play/books.sak'), input: 'Солярис\nДюна\nСияние'},
        {id: 'main', label: 'Своя программа', source: 'func main() {\n    \n}\n', input: ''},
        ...labs.map(([id, label, input]) => ({id, label, input, source: read('site/lab/' + id + '.sak'),
            group: 'Тренажёр', href: 'lab.html#' + id, exercise: exercises[id]})),
        ...chapters.flatMap(c => c.examples.flatMap(({name, label, code}, i) => playable[name] ? [{
            id: name, label: `${c.num}.${i + 1} · ${label}`, source: code + '\n', ...playable[name],
            group: 'Программы из курса', href: c.href + '#example-' + (i + 1),
        }] : [])),
    ];
    if (samples.length !== Object.keys(playable).length + labs.length + 2) throw Error('Course examples disagree');
    return samples;
}

export async function bundleEditor(root, dest, python, read, samples) {
    const here = resolve(root, 'site/play'), output = resolve(dest, 'play');
    const {build} = await import('esbuild');
    execFileSync(python, ['-B', 'site/play/build.py', output], {cwd: root, stdio: 'inherit'});
    const {metafile} = await build({absWorkingDir: here, entryPoints: ['ui.js'], bundle: true, minify: true,
        format: 'iife', target: 'es2022', outfile: resolve(output, 'editor.js'), charset: 'utf8', metafile: true,
        define: {PLAY_SAMPLES: JSON.stringify(samples), PLAY_GUEST: JSON.stringify(read('site/lab/worker.js'))}});
    // Ship the licences of the packages actually bundled, excluding build tools.
    const packages = new Set(Object.keys(metafile.inputs).map(key => key.match(/^node_modules\/((?:@[^/]+\/)?[^/]+)\//)?.[1]).filter(Boolean));
    const notices = [...packages].sort().map(name => {
        const folder = resolve(here, 'node_modules', name);
        const info = JSON.parse(readFileSync(resolve(folder, 'package.json'), 'utf8'));
        return name + ' ' + info.version + '\n\n' + readFileSync(resolve(folder, 'LICENSE'), 'utf8').trim();
    });
    writeFileSync(resolve(output, 'editor-NOTICES.txt'), notices.join('\n\n') + '\n');
    console.log(`Sakust editor: ${samples.length - labs.length - 2} course examples, ${labs.length} lab exercises`);
}

export const playFiles = ['play/editor.js', 'play/editor-NOTICES.txt', 'play/frontend.js', 'play/frontend-NOTICES.txt',
    'play/clang.js', 'play/clang-NOTICES.txt'];

export function editorPage(version, samples) {
    const options = (group = '') => samples.filter(item => (item.group ?? '') === group)
        .map(({id, label}) => `<option id="sample-${esc(id)}" value="${esc(id)}">${esc(label)}</option>`).join('');
    const choices = options() + [...new Set(samples.map(item => item.group).filter(Boolean))]
        .map(group => `<optgroup label="${esc(group)}">${options(group)}</optgroup>`).join('');
    return `<main id="main" class="play wrap" tabindex="-1">
    <fieldset id="play-controls" disabled aria-label="Редактирование и запуск программы">
    <div class="play-top">
        <h1>Редактор</h1>
        <div class="play-select">${icon('book')}<select id="play-example" aria-label="Выбрать программу">${choices}</select>${icon('more')}</div>
        <div class="play-actions">
            <button type="button" id="play-format" title="Форматировать код" aria-label="Форматировать код">${icon('format')}<span>Форматировать</span></button>
            <button type="button" id="play-check" title="Проверить код без запуска" aria-label="Проверить код без запуска">${icon('check')}<span>Проверить</span></button>
            <button type="button" id="play-run" class="button" aria-keyshortcuts="Control+Enter Meta+Enter">${icon('play')}${icon('stop')}<span>Запустить</span><kbd>Ctrl ↵</kbd></button>
        </div>
    </div>
    <noscript>Для работы с программами включи JavaScript в браузере.</noscript>
    <div class="play-task" id="play-task" hidden>
        <details id="play-instructions">
            <summary>${icon('more')}<span>Задание · <strong id="play-task-title"></strong></span></summary>
            <p id="play-rule"></p>
            <p>Измени программу и запусти тесты. Для каждого теста редактор подставит данные сам. Твой ввод и аргументы сохранятся. Кнопка «Запустить» по-прежнему использует твои данные.</p>
        </details>
        <button id="play-tests" type="button">${icon('check')}<span>Запустить тесты</span></button>
    </div>
    <div class="play-grid">
        <section class="play-file" aria-label="Исходный код">
            <div class="play-head"><h2>${icon('braces')}<span id="play-name">main.sak</span></h2>
                <input type="file" id="play-upload" accept=".sak,text/plain" hidden>
                <button id="play-open" type="button" title="Открыть файл .sak" aria-label="Открыть файл .sak">${icon('folder')}</button>
                <button id="play-save" type="button" title="Скачать код .sak" aria-label="Скачать код .sak">${icon('download')}</button>
                <button id="play-reset" type="button" title="Вернуть исходный пример" aria-label="Вернуть исходный пример">${icon('reset')}</button>
            </div>
            <div id="play-editor"></div>
            <div class="play-foot"><span id="play-position"></span><span id="play-draft" role="status" aria-atomic="true"></span></div>
        </section>
        <div class="play-side">
            <section class="play-data" aria-labelledby="play-input-label">
                <div class="play-head"><h2 id="play-input-label"><label for="play-input">Ввод</label></h2><span id="play-count"></span></div>
                <textarea rows="4" id="play-input" spellcheck="false" autocomplete="off" autocapitalize="off" aria-describedby="play-count" placeholder="Данные для read_stdin()"></textarea>
                <details id="play-args-box"><summary>${icon('next')} Аргументы запуска</summary>
                    <label for="play-args">Каждый аргумент с новой строки</label>
                    <textarea rows="2" id="play-args" spellcheck="false" autocapitalize="off" autocomplete="off" placeholder="Например, tea"></textarea>
                </details>
            </section>
            <section class="play-result" aria-labelledby="play-heading">
                <div class="play-head"><h2 id="play-heading">${icon('terminal')}Результат</h2>
                    <button id="play-copy" type="button" title="Копировать результат" aria-label="Копировать результат" hidden>${icon('copy')}</button>
                </div>
                <div class="play-scroll" tabindex="0" aria-label="Вывод и сообщения компилятора">
                    <p id="play-status" role="status" aria-atomic="true">Загружаю редактор… Если загрузка не завершится, распакуй весь архив и снова открой play.html.</p>
                    <button id="play-jump" type="button" hidden>Перейти к ошибке</button>
                    <button id="play-fix" type="button" hidden>Исправить имя</button>
                    <textarea id="play-selection" aria-label="Результат для копирования" readonly hidden></textarea>
                    <pre id="play-feedback" aria-label="Разбор теста" hidden></pre>
                    <pre id="play-stdout" aria-label="Стандартный вывод" hidden></pre>
                    <div id="play-errbox" hidden><strong id="play-errlabel">stderr</strong><pre id="play-stderr"></pre></div>
                </div>
                <div class="play-foot"><span id="play-stats">Sakust ${esc(version)}</span>
                    <button type="button" id="play-wasm" hidden>${icon('download')} .wasm</button></div>
            </section>
        </div>
    </div>
    </fieldset>
    <div class="play-info">
        <details><summary>${icon('more')} Как пользоваться редактором</summary>
            <p>Измени код или введи свои данные. <strong>Запустить</strong> собирает и выполняет программу. <strong>Проверить</strong> ищет ошибки синтаксиса и типов. <strong>Форматировать</strong> выравнивает код, а Ctrl+Z отменяет правку.</p>
            <p>Ctrl+Enter запускает программу, Ctrl+Пробел показывает подсказки, Ctrl+F ищет текст, Ctrl+S скачивает код. Во время выполнения нажми «Остановить». Для отступа выдели строки и нажми Ctrl+] или Ctrl+[.</p>
            <p>Когда вводишь вызов функции, редактор выделяет текущий параметр. Ctrl+Shift+Пробел показывает подсказку вручную, Escape закрывает её. Если при проверке найдено одно подходящее исправление имени, нажми «Заменить на …». Ctrl+Z отменит только эту замену.</p>
            <p>Черновики хранятся в этом браузере отдельно для каждого примера, если хранилище доступно. Сохрани важный код кнопкой «Скачать код .sak». Для открытого файла есть отдельная копия. При открытии следующего файла редактор предложит её заменить.</p>
            <p>При первой проверке или подсказке браузер читает около 9 МБ, при запуске ещё 36 МБ. Весь код остаётся на устройстве. Для работы с диска распакуй архив целиком.</p>
            <p>Один файл .sak до 64 КиБ. Ввод и аргументы до 8 КиБ каждый, до 128 аргументов. Вывод до 32 КиБ, память программы до 32 МиБ, время выполнения до 3 секунд. Среда сборки требует дополнительной памяти.</p>
            <p>Для файлов, сети, SQLite, системных модулей, внешних функций и потоков используй <a href="01-start.html">компилятор на компьютере</a>.</p>
            <p>Лицензии компонентов · <a href="play/editor-NOTICES.txt">CodeMirror</a> · <a href="play/frontend-NOTICES.txt">Pyodide и Python</a> · <a href="play/clang-NOTICES.txt">Clang и WASI</a></p>
        </details>
        <a id="play-origin" href="01-start.html">К первому уроку ${icon('arrow')}</a>
    </div>
</main>`;
}
