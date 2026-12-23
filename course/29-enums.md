# 29. Что вернуть, когда события нет

Касса прислала `{"id":"s7","item":"tea","delta":0}`. В [журнале](../examples/ledger/src/lib.sak) ноль запрещён: такая запись ничего не прибавляет и не списывает. Что получит код, который вызвал `ledger.parse`?

В версии пакета `0.1.0` у результата было два поля: `value: Event` и `error: String`. Если JSON оборвался, парсеру приходилось создавать событие с пустыми именами и нулём. При правильном JSON с `delta: 0` в `value` попадало настоящее, но недопустимое событие. В обоих случаях выражение `parsed.value.delta` проходило проверку типов. Чтобы понять, можно ли доверять числу, приходилось искать проверку `parsed.error` выше по коду.

В версии `0.2.0` у `Parsed` два варианта: `Valid(Event)` и `Invalid(String)`. В ветке ошибки у тебя есть только причина. Выражение `parsed.value` не скомпилируется. Посмотрим, как так же описать ответ склада.

## 1. Ноль, неизвестный товар и испорченная запись

Склад передал выгрузку в виде словаря строк. Вчера последнюю пачку чая продали. Кофе не числится в каталоге. У какао в графе количества стоит буква `O`. Кассиру нужны три разных сообщения. Предскажи их до запуска. Каждый пример этой главы сохраняй отдельно в `lesson.sak` и запускай `python -m sakust run lesson.sak`.

<!-- case: {"reject":[["    Missing;","    Missing; Suspended;","non-exhaustive match; missing variants: Suspended"],["Missing { return \"нет карточки\"; }","","non-exhaustive match; missing variants: Missing"],["Value(n) { return str(n); }","Value { return \"?\"; }","variant 'Value' requires a payload binding"]]} -->
```sakust
enum Reading {
    Missing;
    Value(Int);
    Invalid(String);
}

func read(rows: Map<String, String>, name: String) -> Reading {
    if !has(rows, name) { return Reading::Missing; }
    let raw = rows[name];
    let parsed = try_parse_int(raw);
    if !parsed.ok || parsed.value < 0 { return Reading::Invalid(raw); }
    return Reading::Value(parsed.value);
}

func describe(r: Reading) -> String {
    match r {
        Value(n) { return str(n); }
        Invalid(raw) { return "проверь число: " + raw; }
        Missing { return "нет карточки"; }
    }
}

func main() {
    let rows = {"чай": "0", "какао": "O"};
    for name in ["чай", "кофе", "какао"] {
        print(name + ": " + describe(read(rows, name)));
    }
}
```

```text
чай: 0
кофе: нет карточки
какао: проверь число: O
```

Прочитай `Reading::Value(0)` по частям. Слева от `::` стоит имя типа. Справа `Value` выбирает один из трёх вариантов. В скобках лежит число. В объявлении `Value(Int);` мы указали тип этого числа. В `match` запись `Value(n)` даёт числу локальное имя `n`. У `Missing` данных нет, поэтому скобок нет ни при создании, ни в ветке. Если нужны два поля, создай структуру и передай её целиком. Именно так журнал передаёт `Event`.

`match` вычисляет выражение между `match` и `{` один раз. Ветки можно поменять местами. Здесь все три ветки возвращают строку, поэтому компилятор принимает функцию без дополнительного `return` в конце. Если в одной ветке только вызвать `print`, значение `String` на этом пути никто не вернёт.

### Упражнение. Приостановленная продажа

Впиши `Suspended;` после `Missing;` в объявлении типа. Даже если `read` пока не создаёт такой ответ, выполни:

```powershell
python -m sakust check lesson.sak --json
```

В `diagnostics[0].message` появится `non-exhaustive match; missing variants: Suspended`. Координаты укажут на `r` в `match r`. В VS Code поставь курсор после последней ветки, перед закрывающей скобкой `match`. Нажми **Ctrl+Space**. В списке вариантов останется `Suspended`.

**Решение.** Добавь `Suspended { return "продажа приостановлена"; }`. В `read` после получения `raw`, до преобразования числа, вставь `if raw == "hold" { return Reading::Suspended; }`. Замени в словаре `"O"` на `"hold"`. Последняя строка должна стать `какао: продажа приостановлена`. Оставь также проверку с `"O"`. Иначе можно случайно приостановить продажу при любой опечатке. Удали ветку `Missing`: теперь не хватает именно её. Попробуй `Value { return "?"; }` без имени числа: получишь `variant 'Value' requires a payload binding`.

## 2. Когда достаточно `Option<T>`

В [главе 7](07-types.md) функция `first` требовала запасное значение даже у того, кто собирался отдельно обработать отсутствие. В [std.option](../sakust/std/option.sak) объявлено `pub enum Option<T> { None; Some(T); }`. Для `T = Bool` существует три результата: `None`, `Some(false)` и `Some(true)`. Например, у товара может быть явный запрет на доставку или вообще не быть такой настройки.

```sakust
import std.option;

func delivery(rule: Option<Bool>) -> String {
    match rule {
        None { return "по тарифу магазина"; }
        Some(enabled) {
            if enabled { return "можно"; }
            return "нельзя";
        }
    }
}

func fallback() -> Int { print("вызван fallback"); return 9; }

func main() {
    let rules = {"чай": false, "кофе": true};
    for item in ["чай", "кофе", "какао"] {
        print(item + ": " + delivery(std.option.get(rules, item)));
    }
    let counts = [0, 8];
    print(std.option.unwrap_or(std.option.at(counts, 0), fallback()));
    for i in [-1, 2] {
        print(std.option.unwrap_or(std.option.at(counts, i), 9));
    }
}
```

```text
чай: нельзя
кофе: можно
какао: по тарифу магазина
вызван fallback
0
9
9
```

Почему перед `0` появилась строка про `fallback`? К моменту входа в `unwrap_or` программа уже вычислила оба аргумента. При найденном индексе функция выбрала `Some(0)`, а девятку отбросила. Если вместо девятки предстоит запрос по сети, перенеси сам вызов в тело `None`. Проверка: при индексе 0 строка про `fallback` исчезает; при индексе 2 появляется один раз. Отрицательные индексы у `at` дают `None`, отсчёта с конца нет.

Если касса по договору показывает одинаковый значок при отсутствии правила и при `false`, слияние этих случаев допустимо на экране. В журнал настроек запиши исходный вариант. Иначе при смене общего тарифа ты уже не выяснишь, какие товары должны унаследовать новый тариф.

## 3. Как выбрать первую ошибку при работе нескольких потоков

Представь накладную из четырёх строк: `12`, `x`, `-3`, `5`. Покупатель исправляет файл сверху вниз. Ему важна первая ошибка по номеру строки, даже если поток со следующей строкой закончил раньше. Верни номер, исходный текст и причину одной ошибки, а при успехе верни массив количеств. Для пустой накладной ожидаем пустой массив.

```sakust
import std.result;

struct Line { number: Int; raw: String; }
struct Problem { line: Line; reason: String; }

func quantity(line: Line) -> Result<Int, Problem> {
    match std.result.integer(line.raw) {
        Err(reason) { return Result<Int, Problem>::Err(Problem { line: line, reason: reason }); }
        Ok(n) {
            if n < 0 {
                return Result<Int, Problem>::Err(Problem { line: line, reason: "отрицательное количество" });
            }
            return Result<Int, Problem>::Ok(n);
        }
    }
}

func check(lines: Array<String>, workers: Int) -> Result<Array<Int>, Problem> {
    var input: Array<Line> = [];
    for i in 0..len(lines) { push(input, Line { number: i + 1, raw: lines[i] }); }
    let results = parallel_map(input, workers, quantity);
    return std.result.collect(results);
}

func show(lines: Array<String>) {
    match check(lines, 3) {
        Ok(values) { print("принято: " + str(len(values))); }
        Err(p) { print(str(p.line.number) + ": " + p.line.raw + " (" + p.reason + ")"); }
    }
}

func test_first_error() {
    for workers in [1, 2, 4] {
        match check(["12", "x", "-3", "5"], workers) {
            Ok(xs) { assert(false, "ожидали ошибку"); }
            Err(p) { assert(p.line.number == 2 && p.line.raw == "x", "порядок строк"); }
        }
    }
}

func main() {
    show(["12", "x", "-3", "5"]);
    show(["12", "0", "-3", "5"]);
    show(["12", "0", "3", "5"]);
    let empty: Array<String> = [];
    show(empty);
}
```

```text
2: x (invalid decimal Int)
3: -3 (отрицательное количество)
принято: 4
принято: 0
```

Запусти `python -m sakust test lesson.sak`. В `main` виден результат для трёх исполнителей. В тесте проверяются ещё три размера пула. На первой накладной перед `collect` логически лежит `[Ok(12), Err(строка 2), Err(строка 3), Ok(5)]`. [parallel_map](23-parallel.md) раскладывает результаты по исходным индексам. [collect](../sakust/std/result.sak) идёт слева направо. При первой ошибке он возвращает её и отбрасывает уже набранный массив. Выполненную работу потоков это не отменяет.

В памяти одновременно могут находиться строки, пронумерованный вход, массив результатов и собранные числа. Для файла в десятки гигабайт нарезай вход на партии, прибавляй к `i + 1` число строк в предыдущих партиях. Обрабатывай партии по порядку. Если потребителю нужен только целый отчёт, пиши его во временный файл и делай `commit` после проверки последней партии. В [главе 26](26-files.md) есть опыт с ошибкой в конце файла.

## 4. Задача. Необязательная колонка с обязательной проверкой

В ценнике бывает необязательная скидка в целых процентах. Нет колонки: применить тариф магазина. Явный `0`: сохранить полную цену независимо от тарифа. Переданы пустая строка, `12.5` или `101`: вернуть ошибку. Что должен означать `None`, если вернуть `Option<Int>`? Получится ли отличить пустую строку от отсутствующей колонки?

**Решение.** Сначала раздели отказ и успех. Внутри успеха раздели отсутствие и число. При таком порядке `Err` сразу означает запрет публикации. Пустую строку передай парсеру, как любое другое содержимое существующей ячейки.

```sakust
import std.option;
import std.result;

func discount(row: Array<String>) -> Result<Option<Int>, String> {
    match std.option.at(row, 1) {
        None { return Result<Option<Int>, String>::Ok(Option<Int>::None); }
        Some(text) {
            match std.result.integer(text) {
                Err(reason) { return Result<Option<Int>, String>::Err(reason); }
                Ok(n) {
                    if n < 0 || n > 100 { return Result<Option<Int>, String>::Err("вне 0..100"); }
                    return Result<Option<Int>, String>::Ok(Option<Int>::Some(n));
                }
            }
        }
    }
}

func main() {
    for row in [["a"], ["b", "0"], ["c", ""], ["d", "12.5"], ["e", "101"], ["f", "100"]] {
        match discount(row) {
            Err(problem) { print(row[0] + ": " + problem); }
            Ok(rate) { print(row[0] + ": " + str(std.option.unwrap_or(rate, 7)) + "%"); }
        }
    }
}
```

```text
a: 7%
b: 0%
c: invalid decimal Int
d: invalid decimal Int
e: вне 0..100
f: 100%
```

Поменяй магазинную скидку с 7 на 15. Измениться должна только первая строка. Имя товара здесь заранее известно. При чтении произвольного CSV отдельно проверь наличие `row[0]` до обращения к нему. Если подключаешь ещё и `std.json`, напиши полное имя `std.result.Result`: модуль JSON тоже экспортирует тип `Result`.

Верни скидку 7 и сохрани вывод. В [главе 32](32-propagation.md) ты перепишешь `discount` с одним `match` и сравнишь все шесть строк. Перед переходом отметь, где функция передаёт ошибку без изменений, а где принимает решение о скидке.

## 5. Кто отвечает за результат записи

Проследи одну продажу по исходникам. Начни с [разбора строки](../examples/ledger/src/lib.sak), затем открой [запись в SQLite](../examples/ledger_db/src/lib.sak) и [обработчик HTTP](../examples/inventory_api/src/main.sak). В `route` найди `match ledger.parse(text.value)`. Только `Valid(event)` вызывает `change`. Вторая развилка в `change` нужна уже после начала транзакции.

| Где приняли решение | Вариант | Что делает HTTP-обработчик |
|---|---|---|
| `parse` | `Invalid("zero delta")` | Возвращает 400 до `BEGIN IMMEDIATE` |
| `apply` | `Inserted` | Читает остаток внутри транзакции и пробует `COMMIT` |
| `apply` | `Replay` | Пропускает второе изменение, читает текущий остаток и пробует `COMMIT` |
| `apply` | `Conflict(reason)` | Возвращает 409 с причиной. Отложенный вызов проверяет, нужен ли откат |
| `apply` | `Failed(reason)` | Возвращает 500 с текстом `database error`, без текста ошибки SQLite. Тоже проверяет необходимость отката |

У `Inserted` и `Replay` в `match` пустые блоки. После любого из них управление попадает на одну и ту же строку `let reply = stock(db, event.item);`. Имя `Inserted` сообщает о записи **внутри открытой транзакции**. При ошибке `COMMIT` покупатель получит 500. При занятой базе можно получить 503 ещё до первого вызова `apply`. Определи, где именно это происходит, по [главе 24](24-server.md).

В [пакетной команде](../examples/ledger_db/src/main.sak) та же функция `apply` вызывается много раз до фиксации. На первой ошибке CLI дописывает номер строки. Откат касается всей партии. Проверь эти границы из корня репозитория:

```powershell
python -m sakust test examples/ledger
python -m sakust test examples/ledger_db
python -m sakust test examples/inventory_api
python -m unittest discover -s tests -p test_ledger_db.py -k deferred_constraint -v
python -m unittest discover -s tests -p test_inventory_api.py -k failed_commit -v
```

В `test_new_event_and_retry_are_distinct_before_commit` один `id` проходит дважды до фиксации. Первый ответ `Inserted`, второй `Replay`. Затем тест сам делает `rollback`. В двух проверках на Python SQLite отклоняет фиксацию после успешных записей. Если перенести отправку ответа или печать отчёта внутрь ветки `Inserted`, какой из этих тестов заметит утечку предварительного результата?

**Ответ.** Проверка HTTP ищет ложный успех и проверяет повтор с тем же номером. Проверка CLI требует пустого stdout и сверяет содержимое базы. Тест с двумя вызовами `apply` проверяет другую границу: кто имеет право завершить транзакцию. Он не видит, что отправили клиенту.

## 6. Контрольная работа. Смена публичного типа

Открой в одном окне VS Code файлы `src/main.sak` из `examples/ledger`, `examples/ledger_db` и `examples/inventory_api`. В `examples/ledger/src/lib.sak` добавь к `Parsed` вариант `Suspended;`. Отключи автосохранение до правки и пока не сохраняй файл. Найди вызовы `ledger.parse` в этих трёх программах. Какую ошибку покажет редактор? Что изменится, если сначала сохранить библиотеку, а старые lock-файлы оставить?

**Разбор.** В памяти компилятор найдёт пропущенный вариант в `record`, в цикле чтения партии и в `route`. Пока файл не сохранён, обычная команда из терминала читает прежнюю версию. После сохранения изменится контрольная сумма библиотеки. У зависимых проектов проверка остановится на lock ещё до разбора веток. Это две разные причины отказа. Верни исходный текст или работай с копией всех трёх пакетов.

При реальном переходе `0.1.0` → `0.2.0` поменялись публичные типы в двух библиотеках. Посмотри точные версии в [манифесте CLI](../examples/ledger_db/sakust.toml) и [манифесте сервера](../examples/inventory_api/sakust.toml). После изменения исходников и версий сначала обнови lock у `ledger_db`, затем у `inventory_api`. Проверь разницу в обоих файлах и запусти пять команд из предыдущего раздела. Сервер зависит сразу от двух библиотек. Схема таблиц и формат хранимых значений остались прежними, `user_version = 1`. В базу по-прежнему попадают только `id`, `item` и `delta` события. Варианты `Parsed` существуют только во время работы программы.

После [главы 31](31-outbox.md) повтори опыт с четвёртым клиентом, `examples/outbox`. В нём `ledger.parse` встречается дважды: при чтении входа в `enqueue` и при проверке ответа в `valid_receipt`. При смене версии `ledger` учти и этот [манифест](../examples/outbox/sakust.toml), обнови его lock и запусти `python -m sakust test examples/outbox`.

[Далее: передать проект на другую машину](30-bundles.md) · [Справочник](../docs/reference.ru.md#перечисления-и-match) · [Проверки компилятора](../tests/test_enums.py) · [Оглавление](README.md)
