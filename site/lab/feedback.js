// Only the WASI command determines the result. Explain its actual output after it exits.
function explain(name, input, stdout, stderr) {
    if (stderr) {
        if (name === 'release') {
            if (stderr.includes('Сумма')) return 'Итог превысил 9 223 372 036 854 775 807. Сравни очередное количество с остатком до верхней границы Int. Проверка идёт до сложения.';
            if (stderr.includes('Номер заказа')) return 'Номер заказа сравнивается как текст. Например, 010 и 10 могут относиться к разным заказам. Сверь первую и третью колонки указанной записи.';
            if (stderr.includes('Запись количества')) return 'Сравни второе и четвёртое поля посимвольно. При преобразовании в число разница между 01 и 1 исчезнет.';
            return 'Сводка появится только после проверки всех пар. Даже при полном совпадении копии с оригиналом количество должно быть положительным целым числом.';
        }
        if (name === 'records') return 'Каждая запись должна содержать ровно два поля. Запятую внутри названия заключи в кавычки вместе с самим названием. Кавычку в тексте удвой.';
        if (name === 'threshold') return 'Первое число задаёт порог. Проверь, что все остальные значения тоже записаны целыми числами. Пример допустимого ввода — 200 180 220.';
        if (name === 'cart') return 'Количество и цена проверяются до расчёта скидки. Введи два целых числа без обозначения валюты.';
        return 'Проверка останавливается при ошибке ввода. Исправь данные и повтори запуск.';
    }
    const lines = stdout.replace(/\n$/, '').split('\n');
    if (name === 'cart') {
        const [count, price] = input.trim().split(/\s+/).map(Number);
        const free = Math.floor(count / 4);
        return 'Полных четвёрок в корзине — ' + free + '. За каждую полную четвёрку вычитаем одну книгу. К оплате — '
            + (count - free) + ' × ' + price + ' = ' + lines[0] + ' руб.';
    }
    if (name === 'words') {
        if (lines[0] === '0') return 'Во входе нет слов. Словарь остался пустым, поэтому после нуля нет строк с частотами.';
        const total = lines.slice(1).reduce((sum, line) => sum + Number(line.slice(line.lastIndexOf(' ') + 1)), 0);
        return 'Всего слов — ' + total + ', разных — ' + lines[0] + '. Сумма счётчиков равна числу слов. Повтор увеличивает счётчик и сохраняет место слова в списке.';
    }
    if (name === 'records') {
        const titles = JSON.parse(stdout);
        if (!titles.length) return 'Вход пуст, поэтому программа напечатала пустой массив JSON.';
        let detail = 'В массив попало только второе поле каждой записи. Порядок сохранился.';
        if (titles.some(s => s.includes('"'))) detail = 'Две кавычки в поле CSV означают одну кавычку в названии. В JSON перед ней появилась обратная косая черта.';
        else if (titles.some(s => s.includes(','))) detail = 'Запятая внутри кавычек осталась частью названия. Она не начинает новое поле CSV.';
        return 'Названий в массиве — ' + titles.length + '. ' + detail;
    }
    if (name === 'threshold') {
        const [limit, ...times] = input.trim().split(/\s+/);
        if (!times.length) return 'Замеров нет. У array_any нет ни одного совпадения, поэтому результат false. У array_all нет контрпримера, поэтому результат true. Ни один предикат не вызывался.';
        const selected = lines[0] === '[]' ? 0 : lines[0].split(',').length;
        const why = lines[1] === 'false' ? 'Ни один замер не превысил порог. Обе проверки вернули false.' :
            lines[2] === 'true' ? 'Все замеры выше порога. Обе проверки вернули true.' :
            'array_any нашёл превышение. array_all встретил замер, который укладывается в порог.';
        return 'Порог из замыкания — ' + limit + ' мс. Строго выше него — ' + selected + ' из ' + times.length + '. ' + why;
    }
    if (name === 'release') {
        // Keep decimal strings intact even for Int values beyond JavaScript's safe range.
        const [, rows, units] = /"rows":(\d+),"units":(\d+)/.exec(stdout);
        return 'Проверено пар — ' + rows + '. Количество в каждой паре прибавили один раз. Всего единиц товара — ' + units + '. Сверка прошла до конца, поэтому программа напечатала сводку.';
    }
}

// A textarea uses LF line endings. Ignore only one optional final newline.
function mismatch(stdout, answer) {
    const actual = stdout.replace(/\r\n/g, '\n').replace(/\n$/, '').split('\n');
    const guess = answer.replace(/\n$/, '').split('\n');
    for (let i = 0; i < Math.max(actual.length, guess.length); i++) {
        if (actual[i] !== guess[i]) return i + 1;
    }
    return 0;
}

if (typeof module === 'object') module.exports = {explain, mismatch};
