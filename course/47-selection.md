# 47. Подготовь CSV для склада

Склад просит поставить артикул первым, сохранить номера заказов с ведущими нулями и убрать имя покупателя. В выгрузке магазина пять столбцов. Завтра к ним могут добавить шестой или поменять порядок. Как получить прежнюю форму отчёта и заметить ошибку в последней записи?

Соберём выгрузку из трёх заказов. В первой записи внутри артикула есть запятая, в следующей примечание занимает две строки. В конце сверим файл со сводкой команды и получим **3 заказа и 6 единиц товара**. Здесь магазин отводит каждому заказу одну запись. Если один заказ занимает несколько записей, считать заказы по строкам нельзя.

## 1. Выбери поля в нужном порядке

Работай из корня проекта. В распакованном комплекте Windows открой папку `src`. Создай отдельный каталог для примеров.

```powershell
$dir = (New-Item -ItemType Directory -Force -Path 'build/lesson47').FullName
```

В исходной записи `["007", "Alice", "tea,green", "2", "box \"B\""]` номер заказа стоит на позиции `0`. Для склада нужны позиции `[2, 0, 3, 4]`. Первая [лямбда](46-lambdas.md) проверит каждый индекс, вторая прочтёт по нему одно поле. Обе используют захваченную переменную `fields`.

Сохрани программу в `build/lesson47/pick.sak`.

<!-- case: {"reject":[["i => fields[i]","i => fields","type mismatch: expected String, found Array<String>; implicit conversions are not supported"]]} -->
```sakust
import std.csv;
import std.result;

func pick(fields: Array<String>, indices: Array<Int>) -> Result<Array<String>, String> {
    if !array_all(indices, i => i >= 0 && i < len(fields)) {
        return ::Err("column outside row");
    }
    return ::Ok(array_map(indices, i => fields[i]));
}

func test_outside_row() {
    for index in [-1, 2] {
        match pick(["007", "tea"], [1, index]) {
            Ok(values) {
                assert(false, "accepted invalid index");
            }
            Err(reason) {
                assert(reason == "column outside row", reason);
            }
        }
    }
}

func main() {
    let fields = ["007", "Alice", "tea,green", "2", "box \"B\""];
    match pick(fields, [2, 0, 3, 4]) {
        Err(reason) {
            eprint(reason);
        }
        Ok(selected) {
            print(std.csv.row(selected));
            print(fields[0]);
        }
    }
}
```

```text
"tea,green",007,2,"box ""B"""
007
```

```powershell
python -m sakust test "$dir/pick.sak"
python -m sakust run "$dir/pick.sak"
```

`test_outside_row` пробует два неверных индекса для массива из двух элементов. Индекс `-1` меньше нуля, а `2` уже равен длине. В обоих случаях `array_all` возвращает `false` и чтение по неверному индексу не выполняется. В основном примере порядок меняется только в новом массиве. Вторая строка вывода подтверждает, что `fields[0]` по-прежнему содержит `007`.

**Разбери ошибку типов.** Замени `i => fields[i]` на `i => fields` и выполни `python -m sakust check "$dir/pick.sak"`. Компилятор сообщит `expected String, found Array<String>`. Подчёркнуто слово `fields`. Компилятор уже знает, что `pick` должна вернуть в `Ok` массив строк. Значит, для одного индекса ему нужна одна строка. Вместо неё лямбда вернула целую запись. Если собрать такие записи в массив, получится `Array<Array<String>>`. Верни исходный вариант.

**Упражнение.** Поменяй порядок исходных полей на `["Alice", "box \"B\"", "2", "007", "tea,green"]`. Подбери индексы для прежней первой строки вывода. Что изменится во второй строке?

**Решение.** Порядок `[4, 3, 2, 1]` вернёт артикул, номер, количество и примечание. Вторая строка теперь содержит `Alice`. Чтобы не править код после каждой перестановки, вычисли индексы по заголовку один раз на файл.

## 2. Собери отчёт по названиям столбцов

Входной файл `orders.csv` содержит такие данные.

```csv
id,buyer,sku,qty,note
"007",Alice,"tea,green",2,"box ""B"""
7,Bob,coffee,3,"top
shelf"
010,Carol,cocoa,1,
```

Следующие команды создадут именно этот пример и соберут [select_csv](../examples/select_csv.sak). Между `top` и `shelf` оставим один байт LF. Пустой элемент в конце массива строк добавляет завершающий LF к файлу.

```powershell
$source = "$dir/orders.csv"
$report = "$dir/shipping.csv"
$csv = @(
    'id,buyer,sku,qty,note'
    '"007",Alice,"tea,green",2,"box ""B"""'
    '7,Bob,coffee,3,"top'
    'shelf"'
    '010,Carol,cocoa,1,'
    ''
) -join [char]10
[System.IO.File]::WriteAllText($source, $csv)
python -m sakust build examples/select_csv.sak -o "$dir/select.exe"
if ($LASTEXITCODE -ne 0) { throw 'build failed' }
$summary = & "$dir/select.exe" $source $report sku id qty note
if ($LASTEXITCODE -ne 0) { throw 'selection failed' }
$summary
```

Команда напечатает одну строку JSON после успешной замены файла. В `rows` входят только записи данных.

```json
{"rows":3,"columns":4}
```

Открой `shipping.csv` командой `Get-Content -Encoding UTF8 $report`. В файле должно быть следующее содержимое.

```csv
sku,id,qty,note
"tea,green",007,2,"box ""B"""
coffee,7,3,"top
shelf"
cocoa,010,1,
```

Артикул `tea,green` остаётся одним полем благодаря кавычкам. В `box "B"` при записи каждая внутренняя кавычка удваивается. Номер `007` сохранил оба нуля, хотя внешних кавычек больше нет. После `1` в последней записи остаётся запятая, потому что примечание пустое. Файл содержит пять физических строк и четыре логические записи вместе с заголовком.

В [коде команды](../examples/select_csv.sak) проследи путь одной записи.

1. `requested` проверяет аргументы до открытия файлов. Если один и тот же столбец заказан дважды, команда вернёт код `2`. Укажи `-` вместо пути к источнику для чтения из стандартного ввода.
2. `positions` строит словарь из всего заголовка. Даже пустое или повторяющееся имя лишнего столбца делает заголовок некорректным. Регистр и пробелы значимы. Запрос `ID` вместо `id` даст `column not found: "ID"` и код `1`.
3. `select` знает исходную ширину и проверяет её до обращения к полям каждой записи. Поэтому `project` может сразу выполнить `array_map(indices, i => fields[i])`. Обработка сохраняет порядок строк. Память нужна для текущей записи, её выбранных полей и списка индексов. Размер временного файла на диске растёт вместе с отчётом.
4. `std.csv_stream.next` принимает до 65 536 байт на логическую запись UTF-8 без завершающего перевода строки. Начальная метка BOM входит в этот предел и снимается один раз. После `std.csv.row` действует такой же предел. Например, поле с начальным символом U+FEFF при переносе в первый столбец получит пару кавычек, чтобы этот символ сохранился при чтении.

## 3. Проверь отказ на последней записи

Представь, что передача оборвалась сразу после номера четвёртого заказа. Сделай испорченную копию входного файла и попробуй обновить готовый отчёт.

```powershell
$before = (Get-FileHash -Algorithm SHA256 -LiteralPath $report).Hash
[System.IO.File]::WriteAllText("$dir/broken.csv", $csv + 'bad')
$failed = & "$dir/select.exe" "$dir/broken.csv" $report sku id qty note
$code = $LASTEXITCODE
$after = (Get-FileHash -Algorithm SHA256 -LiteralPath $report).Hash
if ($code -ne 1 -or $null -ne $failed -or $before -ne $after) { throw 'rollback failed' }
```

Ожидай сообщение `record 5: expected 5 fields, got 1` в stderr. Номер `5` складывается из заголовка, трёх полных заказов и испорченной записи. Утилита проверяет исходную ширину `5`, хотя в выгрузку попадут четыре поля. Стандартный вывод пуст, содержимое `shipping.csv` прежнее.

`std.fs.stage` создаёт временный файл рядом с отчётом. При раннем выходе `defer std.fs.discard` удаляет его. При успехе программа закрывает входной файл до `std.fs.commit`. Поэтому можно указать один путь дважды. Испытай это на копии, поскольку при успехе столбец `buyer` исчезнет.

```powershell
$copy = "$dir/copy.csv"
Copy-Item -LiteralPath $source -Destination $copy
& "$dir/select.exe" $copy $copy sku id qty note
if ($LASTEXITCODE -ne 0) { throw 'in-place selection failed' }
if ((Get-FileHash -Algorithm SHA256 -LiteralPath $copy).Hash -ne $before) { throw 'content differs' }
```

## 4. Проверь, можно ли отгружать товары

Два файла могут иметь одинаковые размеры таблицы и разные столбцы. В приёмнике проверим точный порядок имён, заполненность артикула и номера, положительное целое количество и итоговое число записей. Номер заказа остаётся строкой. Преобразование в `Int` относится только к количеству.

Сохрани приёмник как `build/lesson47/audit.sak`. Он читает сводку из stdin и открывает отчёт по пути из первого аргумента.

<!-- case: {"selection":true} -->
```sakust
import std.csv_stream;
import std.fs;
import std.json;
import std.result;

func expected_rows(text: String) -> std.result.Result<Int, String> {
    let doc = std.json.parse(text);
    if !doc.ok || std.json.kind(doc.value) != "object" {
        return ::Err("invalid summary");
    }
    let rows = std.json.get(doc.value, "rows");
    let columns = std.json.get(doc.value, "columns");
    if !rows.ok || !columns.ok || std.json.kind(rows.value) != "number" ||
        std.json.kind(columns.value) != "number" || std.json.text(columns.value) != "4" {
        return ::Err("invalid summary");
    }
    let count = try_parse_int(std.json.text(rows.value));
    if !count.ok || count.value < 0 {
        return ::Err("invalid summary");
    }
    return ::Ok(count.value);
}

func inspect(input: std.csv_stream.Reader, expected: Int) -> std.result.Result<Int, String> {
    var fields: Array<String> = [];
    let head = std.csv_stream.next(input, fields, 65536);
    if !head.ok || head.done || len(fields) != 4 || fields[0] != "sku" || fields[1] != "id" ||
        fields[2] != "qty" || fields[3] != "note" {
        return ::Err("invalid report header");
    }
    var units = 0;
    while true {
        let row = std.csv_stream.next(input, fields, 65536);
        if !row.ok {
            return ::Err(row.error);
        }
        if row.done {
            if row.record - 1 != expected {
                return ::Err("row count mismatch");
            }
            return ::Ok(units);
        }
        if len(fields) != 4 || fields[0] == "" || fields[1] == "" {
            return ::Err("invalid order");
        }
        let qty = try_parse_int(fields[2]);
        if !qty.ok || qty.value <= 0 {
            return ::Err("invalid quantity");
        }
        if qty.value > 9223372036854775807 - units {
            return ::Err("unit count overflow");
        }
        units = units + qty.value;
    }
}

func audit(path: String) -> std.result.Result<String, String> {
    let line = try_read_line_limit(256);
    if !line.ok || line.done || !try_read_line_limit(0).done {
        return ::Err("invalid summary");
    }
    let rows = expected_rows(line.value)?;
    let file = std.fs.open(path);
    if !file.ok {
        return ::Err(file.error);
    }
    let result = inspect(std.csv_stream.from_file(file.value), rows);
    let closed = std.fs.close(file.value);
    let units = result?;
    if !closed.ok {
        return ::Err(closed.error);
    }
    return ::Ok("orders=" + str(rows) + " units=" + str(units));
}

func main() -> Int {
    if arg_count() != 1 {
        eprint("usage: audit REPORT");
        return 2;
    }
    match audit(arg_at(0)) {
        Err(reason) {
            eprint(reason);
            return 1;
        }
        Ok(message) {
            print(message);
            return 0;
        }
    }
}
```

```text
orders=3 units=6
```

```powershell
python -m sakust build "$dir/audit.sak" -o "$dir/audit.exe"
if ($LASTEXITCODE -ne 0) { throw 'audit build failed' }
$summary | & "$dir/audit.exe" $report
if ($LASTEXITCODE -ne 0) { throw 'audit failed' }
'{"rows":2,"columns":4}' | & "$dir/audit.exe" $report
$LASTEXITCODE
```

Первый запуск получает сводку от успешной выборки и печатает сумму `2 + 3 + 1 = 6`. Второй находит три заказа при заявленных двух и возвращает `row count mismatch` с кодом `1`. Ранее сохранённая переменная `$summary` здесь соответствует именно тому отчёту, чью неизменность мы уже проверили.

Разбери три места, от которых зависит корректность проверки.

- `try_read_line_limit(256)` ограничивает длину однострочной сводки. Следующий вызов с нулевым пределом должен получить конец потока. Лишняя строка, даже пустая, даст `invalid summary`. При ручном вводе в консоли придётся завершить поток, поэтому удобнее передавать сводку через конвейер.
- В условии `len(fields) != 4 || fields[0] == ""` короткое замыкание защищает доступ по индексу. Если ширина неверна, правая часть уже не нужна. Полная проверка заголовка ловит перестановку `sku` и `id`, хотя число полей при этом остаётся прежним.
- Перед сложением `units` неотрицательно. Вычитание `9223372036854775807 - units` укладывается в `Int` и даёт максимально допустимое следующее слагаемое. При превышении приёмник выдаст `unit count overflow`.

## 5. Контрольная работа

**Переставь первые два столбца.** Запусти выборку в отдельный файл с аргументами `id sku qty note`. Предскажи JSON и ответ приёмника. Затем испорть количество в последней записи, оставив запятую и пустое примечание.

```powershell
$trial = "$dir/trial.csv"
$swapped = & "$dir/select.exe" $source $trial id sku qty note
if ($LASTEXITCODE -ne 0) { throw 'selection failed' }
$swapped | & "$dir/audit.exe" $trial
[System.IO.File]::WriteAllText("$dir/zero.csv", $csv.Replace('cocoa,1,', 'cocoa,0,'))
$zero = & "$dir/select.exe" "$dir/zero.csv" $trial sku id qty note
if ($LASTEXITCODE -ne 0) { throw 'selection failed' }
$zero | & "$dir/audit.exe" $trial
```

**Решение.** Обе выборки завершаются с кодом `0` и дают ту же сводку из трёх записей и четырёх столбцов. Первая проверка выдаёт `invalid report header`, вторая — `invalid quantity`. Обе завершаются с кодом `1`. Утилита выбора столбцов допускает любой текст в `qty`. Правило склада о положительном количестве проверяет получатель.

**Граница гарантии.** К моменту проверки количества команда уже записала `trial.csv`. Если рабочий отчёт должен обновляться только после проверки склада, сначала формируй отдельный файл-кандидат, проверяй именно его и лишь затем публикуй в рабочий путь. При нескольких писателях обеспечь исключительный доступ к кандидату на время проверки и публикации. Одинаковое число записей само по себе не обнаружит подмену одного заказа другим.

Проверь [программы главы](../tools/check_course.py), [граничные случаи](../tests/test_select_csv.py) и [сравнение с циклом и Python](../benchmarks/select_csv.py).

```powershell
python tools/check_course.py --chapter 47
python -m unittest discover -s tests -p test_select_csv.py -v
python benchmarks/select_csv.py
```

[Глава 46](46-lambdas.md) · [Оглавление](README.md) · [Глава 48](48-release.md)
