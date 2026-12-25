const lab = document.querySelector('.lab');
const tasks = [...lab.querySelectorAll('.lab-problems section')];
const links = [...lab.querySelectorAll('.lab-nav a')];
const form = lab.querySelector('.lab-console');
const input = form.querySelector('#lab-input');
const answer = form.querySelector('#lab-answer');
const submit = form.querySelector('[type=submit]');
const size = form.querySelector('#lab-size');
const status = form.querySelector('#lab-status');
const result = form.querySelector('#lab-output');
const exit = form.querySelector('#lab-exit');
const explanation = form.querySelector('#lab-explanation');
const maxInput = 8192, maxOutput = 32768, startupTimeout = 15000, runtimeTimeout = 3000;
const encoder = new TextEncoder();
const drafts = new Map();
let task, current;

function report(message, kind = '', output = '', label = '', reason = '') {
    explanation.textContent = reason;
    explanation.parentElement.hidden = !reason;
    status.textContent = message;
    status.dataset.kind = kind;
    result.textContent = output;
    result.hidden = !output;
    exit.textContent = label;
}

function cancel() {
    if (!current) return;
    clearTimeout(current.timer);
    current.worker.terminate();
    URL.revokeObjectURL(current.url);
    current = null;
    submit.removeAttribute('aria-disabled');
    form.removeAttribute('aria-busy');
}

function edit() {
    cancel();
    const bytes = encoder.encode(input.value).length;
    size.textContent = bytes + ' / ' + maxInput + ' байт';
    input.setAttribute('aria-invalid', bytes > maxInput);
    answer.removeAttribute('aria-invalid');
    submit.querySelector('span').textContent = answer.value ? 'Проверить прогноз' : 'Запустить';
    for (const button of task.querySelectorAll('[data-stdin]')) {
        button.setAttribute('aria-pressed', button.dataset.stdin === input.value);
    }
    if (bytes > maxInput) report('Сократи ввод до 8192 байт в UTF-8.', 'error');
    else report('Здесь появится вывод программы.');
}

function example(button) {
    input.value = button.dataset.stdin;
    answer.value = '';
    edit();
}

// Keep the controls beside the task on desktop and above the listing on phones.
const narrow = matchMedia('(max-width: 54rem)');
function placeConsole() {
    const parent = narrow.matches ? task : lab.querySelector('.lab-grid');
    if (form.parentElement === parent) return;
    const focused = form.contains(document.activeElement) ? document.activeElement : null;
    if (narrow.matches) task.querySelector('.block').before(form);
    else parent.append(form);
    focused?.focus({preventScroll: true});
}
narrow.addEventListener('change', placeConsole);

function selectTask() {
    const next = tasks.find(el => el.id === location.hash.slice(1)) || (location.hash && task) || tasks[0];
    if (task === next) return;
    if (task) drafts.set(task, {input: input.value, answer: answer.value});
    task = next;
    for (const section of tasks) section.hidden = section !== task;
    for (const link of links) {
        if (link.hash === '#' + task.id) link.setAttribute('aria-current', 'location');
        else link.removeAttribute('aria-current');
    }
    placeConsole();
    const title = task.querySelector('h2');
    form.setAttribute('aria-labelledby', title.id);
    const format = task.querySelector('.lab-format');
    format.id = task.id + '-format';
    input.setAttribute('aria-describedby', format.id + ' lab-size');
    const filename = 'my_' + task.id + '.sak';
    lab.querySelector('#lab-filename').textContent = filename;
    lab.querySelector('#lab-command').textContent = 'python -m sakust run ' + filename;
    lab.querySelector('#lab-practice-task').textContent = task.dataset.practice;
    const checker = 'python tools/check_practice.py ';
    lab.querySelector('#lab-practice').textContent = checker + '--show ' + task.id + '\n'
        + checker + task.id + ' ' + filename;
    const saved = drafts.get(task);
    if (saved) {
        input.value = saved.input;
        answer.value = saved.answer;
        edit();
    } else example(task.querySelector('[data-stdin]'));
}

function finish({error, code, stdout, stderr}) {
    cancel();
    if (error === 'startup') return report('Браузер не успел подготовить WebAssembly за 15 секунд. Повтори запуск.', 'error');
    if (error === 'timeout') return report('Выполнение заняло больше 3 секунд. Попробуй уменьшить ввод.', 'error');
    if (error === 'output') return report('Вывод превысил 32 КиБ. Сократи входные данные.', 'error');
    if (error) return report('Не удалось запустить WebAssembly. Проверь поддержку WebAssembly и Web Workers в браузере.', 'error');
    const reason = explain(task.id, input.value, stdout, stderr);
    if (code !== 0 || stderr) {
        input.setAttribute('aria-invalid', 'true');
        report('Проверь входные данные. Прогноз не оценивался.', 'error', stderr || stdout, 'stderr · код ' + code, reason);
        return;
    }
    const label = 'stdout · код ' + code;
    if (!answer.value) return report('Программа завершена. Для проверки введи свой прогноз.', '', stdout, label, reason);
    const line = mismatch(stdout, answer.value);
    if (line === 0) {
        report('Верно! Прогноз совпал с выводом.', 'ok', stdout, label, reason);
    } else {
        answer.setAttribute('aria-invalid', 'true');
        report('Первое расхождение в строке ' + line + '. Сравни ответ с выводом ниже.', 'error', stdout, label, reason);
    }
}

function run(event) {
    event.preventDefault();
    if (current) return;
    edit();
    const bytes = encoder.encode(input.value);
    if (bytes.length > maxInput) { input.focus(); return; }
    let url;
    try {
        url = URL.createObjectURL(new Blob([workerSource], {type: 'text/javascript'}));
        const worker = new Worker(url);
        current = {worker, url};
        const fail = error => { if (current?.worker === worker) finish({error}); };
        current.timer = setTimeout(() => fail('startup'), startupTimeout);
        worker.onmessage = ({data}) => {
            if (current?.worker !== worker) return;
            if (!data.started) return finish(data);
            clearTimeout(current.timer);
            current.timer = setTimeout(() => fail('timeout'), runtimeTimeout);
        };
        worker.onmessageerror = worker.onerror = () => fail('worker');
        // Keep keyboard focus on the button. The current check above blocks duplicate runs.
        submit.setAttribute('aria-disabled', 'true');
        form.setAttribute('aria-busy', 'true');
        report('Выполняется ' + task.id + '.sak…');
        worker.postMessage({binary: programs[task.id], input: bytes, maxOutput, notifyStart: true}, [bytes.buffer]);
    } catch {
        if (!current && url) URL.revokeObjectURL(url);
        finish({error: 'worker'});
    }
}

for (const group of lab.querySelectorAll('.lab-samples')) {
    group.hidden = false;
    for (const button of group.querySelectorAll('[data-stdin]')) button.onclick = () => example(button);
}
form.onreset = event => {
    event.preventDefault();
    example(task.querySelector('[data-stdin]'));
    report('Исходный пример восстановлен.');
};
form.oninput = edit;
form.onsubmit = run;
form.onkeydown = event => {
    if (event.key === 'Enter' && (event.ctrlKey || event.metaKey)) run(event);
};
window.addEventListener('hashchange', selectTask);
window.addEventListener('pagehide', () => { if (current) edit(); });
selectTask();
form.hidden = false;
