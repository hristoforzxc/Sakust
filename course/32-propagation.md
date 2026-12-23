# 32. Как передать ошибку вызывающей функции и закрыть обе базы

Кассир видит `pending: 0`. Вчера он получил три квитанции. Сегодня администратор восстановил склад из копии, где есть только первая поставка. При повторном `flush` касса не отправит ничего: все три квитанции лежат на её диске. Как узнать, какие две записи потерял склад?

К концу главы ты сможешь запустить `outbox audit`, прочитать его отчёт и объяснить два разных кода завершения: `1` при ошибке чтения и `3` при расхождении в успешно прочитанных данных. По пути разберёшь, где `?` позволяет убрать повторяющийся `match`, а где нужно самому выбрать смысл ошибки.

Понадобятся [перечисления](29-enums.md), [отложенные вызовы](25-defer.md) и [очередь кассы](31-outbox.md). Первые четыре программы запускай по отдельности из корня репозитория. Сохрани один блок в `lesson.sak`, выполни `python -m sakust run lesson.sak`. Для опыта с двумя базами нужна нативная сборка с [SQLite](21-sqlite.md).

## 1. Найти поле, на котором прервался расчёт

Для склада подготовили ценники. В каждой записи цена в копейках и количество единиц. Прими цену от 0 до 1 000 000 включительно, количество от 1 до 10 000. В случае ошибки укажи имя поля. Перед запуском предскажи, какое сообщение увидит кассир, если сразу оба поля содержат буквы.

<!-- case: {"reject":[["-> Result<String, String>","-> Result<String, Int>","type mismatch: expected Int, found String; implicit conversions are not supported"],["std.result.integer(text)","try_parse_int(text)?","'?' requires std.result.Result or std.option.Option, found IntResult"]]} -->
```sakust
import std.result;

func field(name: String, text: String, low: Int, high: Int) -> Result<Int, String> {
    match std.result.integer(text) {
        Err(why) { return ::Err(name + ": " + why); }
        Ok(n) {
            if n < low || n > high { return ::Err(name + ": outside limits"); }
            return ::Ok(n);
        }
    }
}

func label(price: String, units: String) -> Result<String, String> {
    let p = field("price", price, 0, 1000000)?;
    let n = field("units", units, 1, 10000)?;
    return ::Ok(str(p * n) + " kop");
}

func main() {
    for pair in [["125", "4"], ["0", "3"], ["X", "Y"], ["7", "0"]] {
        match label(pair[0], pair[1]) {
            Ok(text) { print(text); }
            Err(why) { print(why); }
        }
    }
}
```

```text
500 kop
0 kop
price: invalid decimal Int
units: outside limits
```

Для `"X"` функция `field` получает `Err("invalid decimal Int")`. Внутри `match` ты добавляешь имя поля. После этого `label` уже знает всё нужное для ответа. Первый `?` возвращает `Err("price: invalid decimal Int")` из `label`. До проверки `"Y"` выполнение не доходит. Цикл в `main` получает ошибку, печатает её и переходит к паре `"7", "0"`.

При успехе `p` имеет тип `Int`. В переменной нет тега `Ok`. Выражение справа от `=` вызвало `field` один раз и извлекло число. Умножать безопасно благодаря верхним границам: наибольшая сумма равна 10 000 000 000 копеек и помещается в `Int`. Если снять границы, `?` после разбора двух чисел не спасёт от переполнения их произведения.

**Почему в `field` остался `match`?** Замени весь его `match` на получение `let n = std.result.integer(text)?;`, проверку диапазона и `return ::Ok(n);`. Для `"X"` увидишь `invalid decimal Int` без `price:`. Используй `?`, когда текст или другие данные ошибки уже подходят получателю. Для смены вида ошибки нужен явный разбор.

**Два опыта с компилятором.** Делай по одной правке и возвращай исходный код после каждой. Запускай `python -m sakust check lesson.sak --json`.

1. Поменяй результат `label` на `Result<String, Int>`. На первом `?` получишь `expected Int, found String`. В исходнике `field` и `label` возвращают разные типы успеха, `Int` и `String`. Для передачи отказа у обеих функций должен совпадать второй аргумент типа.
2. В `field` замени выражение `std.result.integer(text)` на `try_parse_int(text)?`. Компилятор укажет на `?` и назовёт `IntResult`. У этой структуры есть поля `ok`, `value`, `error`. В [std.result.integer](../sakust/std/result.sak) можно увидеть, как превратить их в `Ok` и `Err`.

## 2. Сохранить нулевую скидку

В [задаче из главы 29](29-enums.md) у строки `a` отсутствует колонка со скидкой, у `b` есть явный ноль, у `c` есть пустая ячейка. По правилам магазина эти строки означают три разных действия: взять тариф магазина, сохранить полную цену, отклонить ценник. Перепиши решение, оставив внутри `discount` один `match`. Проверь те же шесть примеров.

<!-- case: {"reject":[["match std.option.at(row, 1) {","match std.option.at(row, 1)? {","'?' requires a function returning std.option.Option, found std.result.Result<std.option.Option<Int>, String>"]]} -->
```sakust
import std.option;
import std.result;

func discount(row: Array<String>) -> Result<Option<Int>, String> {
    match std.option.at(row, 1) {
        None { return ::Ok(::None); }
        Some(text) {
            let n = std.result.integer(text)?;
            if n < 0 || n > 100 { return ::Err("вне 0..100"); }
            return ::Ok(::Some(n));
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

Прочитай `return ::Ok(::Some(n));` снаружи внутрь. Функция обещала `Result<Option<Int>, String>`. У `Ok` есть одно поле типа `Option<Int>`, поэтому `::Some` относится к `Option<Int>`. Внутри `Some` компилятор ждёт `Int`. Полная запись выглядела бы так: `return Result<Option<Int>, String>::Ok(Option<Int>::Some(n));`.

Поставь `?` после `std.option.at(row, 1)`. Теперь отсутствие колонки потребовало бы выполнить `return ::None;` из `discount`. У внешнего `Result` такого варианта нет. Выбор `::Ok(::None)` отражает правило магазина: товар без отдельной скидки можно продавать. Если бы колонка стала обязательной, здесь можно было бы вернуть `::Err("нет колонки скидки")`.

## 3. Два поиска с одним исходом при отсутствии

Для отчёта нужен первый ценник на полке. Неизвестная полка и пустая полка означают одно и то же: показывать нечего. Цена `0` допустима. Сначала запиши решение двумя `match`, затем проверь этот вариант.

<!-- case: {"reject":[["let missing: Option<Int> = ::None;","let missing = ::None;","cannot infer the enum type for '::None'; specify the enum type or add a type annotation"]]} -->
```sakust
import std.option;

struct Price { cents: Int; }

func first(shelves: Map<String, Array<Price>>, name: String) -> Option<Int> {
    let prices = std.option.get(shelves, name)?;
    return ::Some(std.option.at(prices, 0)?.cents);
}

func main() {
    let shelves: Map<String, Array<Price>> = {
        "tea": [Price { cents: 0 }], "milk": [], "bread": [Price { cents: 49 }]
    };
    for key in ["tea", "milk", "soda", "bread"] {
        match first(shelves, key) {
            None { print(key + ": absent"); }
            Some(n) { print(key + ": " + str(n)); }
        }
    }
}

func test_empty_shelf() {
    let missing: Option<Int> = ::None;
    let empty: Map<String, Array<Price>> = {"tea": []};
    match first(empty, "tea") {
        None { assert(std.option.unwrap_or(missing, 17) == 17, "fallback"); }
        Some(n) { assert(false, "invented a price: " + str(n)); }
    }
}
```

```text
tea: 0
milk: absent
soda: absent
bread: 49
```

На `soda` функция вернёт `None` при первом поиске. На `milk` она получит массив длины ноль и вернёт `None` при поиске по индексу. На `tea` второй `?` извлекает структуру `Price`, после этого `.cents` читает её поле. Выражение `prices[0]` на пустой полке завершило бы процесс с ошибкой индекса. За проверку границ отвечает `std.option.at`.

Запусти `python -m sakust test lesson.sak`. Удали `: Option<Int>` из объявления `missing`. У `::None` нет данных, из которых можно было бы узнать тип элемента. Даже если дальше стоит `unwrap_or(missing, 17)`, в точке объявления компилятор ещё не знает тип. Восстанови аннотацию либо напиши `let missing = Option<Int>::None;`.

**Проверка в редакторе.** Открой второй пример по инструкции [главы 27](27-editor.md). После `return ::` нажми **Ctrl+Space**: у `Ok` увидишь `Option<Int>`, у `Err` увидишь `String`. Внутри скобок `::Ok(::` варианты сменятся на `Some(Int)` и `None`. Восстанови программу и наведи курсор на `?`: подсказка покажет тип числа и ранний возврат с `Err(String)`. **F12** на этом знаке откроет объявление `Err` в стандартной библиотеке.

## 4. Проверить, успел ли зарегистрироваться `defer`

У отложенного вызова есть два момента: сначала программа вычисляет и сохраняет аргументы, потом при выходе из блока вызывает функцию. Что произойдёт, если ошибка случится между первым и вторым аргументами? Выпиши ожидаемый вывод для `"bad"`, затем для `"4"`.

```sakust
import std.result;

func mark(s: String) -> String { print("read " + s); return s; }
func log_pair(a: String, n: Int) { print(a + "=" + str(n)); }

func process(text: String) -> Result<Bool, String> {
    defer print("close");
    {
        defer print("release");
        defer log_pair(mark("qty"), std.result.integer(text)?);
        print("accepted");
    }
    return ::Ok(true);
}

func main() {
    for s in ["bad", "4"] {
        match process(s) { Err(why) { print(why); } Ok(done) { print(done); } }
    }
}
```

```text
read qty
release
close
invalid decimal Int
read qty
accepted
qty=4
release
close
true
```

В первом запуске `mark` уже напечатала строку. Второй аргумент привёл к раннему возврату до регистрации `log_pair`. Остались два действия: сначала `release` из внутреннего блока, затем `close` из внешнего. Вызывающая функция увидела ошибку после обоих действий.

Во втором запуске `log_pair` зарегистрирован последним внутри блока. У закрывающей скобки он напечатал `qty=4` перед `release`. Внешний `close` выполнился уже при возврате `true` внутри `Ok`.

**Проверь порядок.** Перенеси `defer print("release");` под строку с `log_pair`. В первом запуске `release` исчезнет, во втором окажется перед `qty=4`. При работе с файлом или соединением регистрируй закрытие сразу после успешного открытия. Иначе следующая операция с `?` может завершить функцию до регистрации закрытия.

**Задача для разработчика компилятора.** При вычислении второго аргумента первый занимал 1,1 МБ. Во время `defer` нужно прочесть ещё одну строку такого размера. Что должен сохранить сборщик мусора при раннем возврате? Проверь свой ответ командой:

```powershell
python -m unittest discover -s tests -p test_memory.py -k propagat -v
```

В [тесте](../tests/test_memory.py) на память выделено 2 МиБ. Оба буфера одновременно туда не поместятся. При ошибке незавершённый вызов уже не понадобится, поэтому его аргументы можно убрать из корней. Остаются корни вызывающего кода, сохранённые аргументы зарегистрированных `defer` и возвращаемая ошибка. Если сама ошибка хранит срез первой строки, весь исходный буфер останется жив. Когда нужна короткая самостоятельная копия, используй `copy_text`. Посмотри, где именно [генератор C](../sakust/codegen.py) в `_emit_propagation` сохраняет ошибку до `_cleanup(0)`.

## 5. Сверить чеки после восстановления склада

Возьми новый каталог `build/lesson32` и [учебные данные](../examples/ledger/events.jsonl). Для повторного опыта выбери другой свободный каталог: касса помнит квитанции между запусками. Сначала собери программы. Команды одинаковы в PowerShell и Bash:

```sh
python -m sakust build examples/outbox -o build/lesson32/till.exe
python -m sakust build examples/ledger_db -o build/lesson32/import.exe
python -m sakust build examples/inventory_api -o build/lesson32/api.exe
```

Сохрани на кассе все события. В `partial.db` запиши только первую поставку, как если бы ты восстановил склад из старой копии. Мы создаём два учебных склада с нуля. Рабочую базу для этого опыта открывать не нужно.

В PowerShell:

```powershell
Get-Content examples/ledger/events.jsonl | .\build\lesson32\till.exe enqueue build/lesson32/q.db
Get-Content examples/ledger/events.jsonl -TotalCount 1 | .\build\lesson32\import.exe build/lesson32/partial.db
.\build\lesson32\till.exe audit build/lesson32/q.db build/lesson32/partial.db
$LASTEXITCODE
```

В Bash:

```bash
./build/lesson32/till.exe enqueue build/lesson32/q.db < examples/ledger/events.jsonl
head -n 1 examples/ledger/events.jsonl | ./build/lesson32/import.exe build/lesson32/partial.db
./build/lesson32/till.exe audit build/lesson32/q.db build/lesson32/partial.db
echo $?
```

Касса примет три разных номера. В `partial.db` есть только `s1`. Для `audit` ожидай код `0` и такой отчёт:

<!-- audit: before -->
```json
{"pending":{"recorded":1,"missing":2,"conflict":0},"confirmed":{"recorded":0,"missing":0,"conflict":0},"first_issue":null}
```

Сейчас `s2` и `s3` ещё ждут отправки. Отсутствие на складе допустимо. Запусти сервер с **новой** базой `full.db` в первой консоли. В Bash для исполняемых файлов используй префикс `./build/lesson32/`.

```powershell
.\build\lesson32\api.exe build/lesson32/full.db 0 3
```

Во второй консоли подставь адрес из первой вместо примера с портом `51423`. Передавай его только в `flush`. Для `audit` нужны пути к файлам.

```powershell
.\build\lesson32\till.exe flush build/lesson32/q.db http://127.0.0.1:51423
.\build\lesson32\till.exe audit build/lesson32/q.db build/lesson32/full.db
$LASTEXITCODE
.\build\lesson32\till.exe audit build/lesson32/q.db build/lesson32/partial.db
$LASTEXITCODE
```

В Bash узнай код каждой команды через `echo $?` сразу после её выполнения. Сервер завершится после трёх запросов. Касса напечатает три квитанции. Сверка с `full.db` даст код `0`:

<!-- audit: full -->
```json
{"pending":{"recorded":0,"missing":0,"conflict":0},"confirmed":{"recorded":3,"missing":0,"conflict":0},"first_issue":null}
```

Сверка с `partial.db` даст код `3`:

<!-- audit: restored -->
```json
{"pending":{"recorded":0,"missing":0,"conflict":0},"confirmed":{"recorded":1,"missing":2,"conflict":0},"first_issue":{"id":"s2","confirmed":true,"state":"missing"}}
```

Оба раза в `partial.db` не хватало одних и тех же двух событий. Изменилась касса: она уже сохранила квитанции. `first_issue` содержит первый проблемный номер по порядку `seq`. Счётчики учитывают и остальные строки.

| Квитанция на кассе | Состояние на складе | Решение оператора |
|---|---|---|
| `pending` | `missing` | Дождаться отправки. Текущих данных недостаточно, чтобы судить о прошлых попытках |
| `pending` | `recorded` | Проверить, что выбран тот же склад. Повторить с исходным номером, получить квитанцию |
| `pending` | `conflict` | Остановить отправку, сверить номер, товар и количество с первичным документом |
| `confirmed` | `recorded` | Для этого номера данные совпали |
| `confirmed` | `missing` | Проверить выбор базы и дату резервной копии. Обычный `flush` пропустит эту запись |
| `confirmed` | `conflict` | Сохранить обе версии события для разбора. Проверить историю восстановления и правила выдачи номеров |

Код `3` дают оба конфликта и `confirmed.missing`. При ошибке открытия, неподдерживаемой версии схемы, неверном типе `confirmed_ms` или ошибке запроса получишь код `1`, пояснение в stderr и пустой stdout. Для неверного числа аргументов код `2`. Если программа завершилась с кодом `0`, ещё проверь `pending`: очередь может ждать отправки.

**Проверь два отказа.** Замени последний аргумент `build/lesson32/partial.db` на путь к отсутствующему `build/lesson32/absent.db`. Проверь код `1`, начало сообщения `ledger open:` и отсутствие файла после запуска. Теперь убери последний аргумент целиком. Получишь код `2` и подсказку `usage: outbox …`. В обоих случаях отчёта нет. Нельзя подставлять в него нулевые счётчики: ты ещё ничего не узнал о складе.

## 6. Получить оба потерянных номера

В отчёте есть число `2` и один номер `s2`. Угадывать следующий номер по порядку нельзя: кассир мог выдать чек `return-7` или `sale-100`. Выпиши все номера, для которых касса сохранила квитанцию, а в складской таблице `events` нет строки. Выведи каждый номер отдельной строкой JSON, чтобы перевод строки внутри номера не разделил чек надвое.

**Решение для учебных копий.** Здесь происхождение и схема файлов известны, писатели остановлены. Возьмём до 10 000 подтверждённых записей. Для каждого номера выполним один запрос с параметром. `query` возвращает структуру `std.sqlite.Result`. Преобразуем её в `std.result.Result` в одном месте и добавим к ошибке имя базы. Так `?` в цикле сможет передать ошибку без потери причины.

<!-- case: {"audit":true} -->
```sakust
import std.json;
import std.result;
import std.sqlite;

func open_copy(path: String, name: String) -> std.result.Result<std.sqlite.Database, String> {
    let r = std.sqlite.open_readonly(path, 1000);
    if !r.ok { return ::Err(name + " open: " + r.error); }
    return ::Ok(r.value);
}

func rows(r: std.sqlite.Result, name: String) -> std.result.Result<Array<Array<std.sqlite.Value>>, String> {
    if !r.ok { return ::Err(name + " query: " + r.error); }
    return ::Ok(r.rows);
}

func lost(queue_path: String, shop_path: String) -> std.result.Result<Array<String>, String> {
    let q = open_copy(queue_path, "queue")?;
    defer std.sqlite.close(q);
    let shop = open_copy(shop_path, "ledger")?;
    defer std.sqlite.close(shop);
    let sql = "SELECT id FROM outbox WHERE confirmed_ms IS NOT NULL ORDER BY seq";
    let receipts = rows(std.sqlite.query(q, sql, [], 10000), "queue")?;
    var missing: Array<String> = [];
    for receipt in receipts {
        let id = receipt[0];
        if id.kind != "text" { return ::Err("invalid receipt id"); }
        let found = rows(std.sqlite.query(shop, "SELECT 1 FROM events WHERE id=?", [id], 1), "ledger")?;
        if len(found) == 0 { push(missing, id.text); }
    }
    return ::Ok(missing);
}

func main() -> Int {
    if arg_count() != 2 { eprint("usage: lost QUEUE LEDGER"); return 2; }
    match lost(arg_at(0), arg_at(1)) {
        Err(reason) { eprint(reason); return 1; }
        Ok(ids) {
            for id in ids { print(std.json.quote(id)); }
            return 0;
        }
    }
}
```

```text
"s2"
"s3"
```

Сохрани решение в `build/lesson32/lost.sak`. Запусти с двумя разными копиями:

```sh
python -m sakust run build/lesson32/lost.sak -- build/lesson32/q.db build/lesson32/partial.db
python -m sakust run build/lesson32/lost.sak -- build/lesson32/q.db build/lesson32/full.db
```

Второй вызов завершится без вывода. Сравни результаты с [исходным файлом](../examples/ledger/events.jsonl). Склад из старой копии потерял поставку трёх пачек кофе и продажу двух пачек чая. Поэтому на нём ещё семь пачек чая, а в полной базе пять. Повтор `s3` в файле не создаёт вторую квитанцию.

**Проверь предел решения.** Создай третью базу, в которой номер `s1` есть, но количество равно восьми. Используй команду из [главы 31](31-outbox.md) с путями `build/lesson32/import.exe` и `build/lesson32/other.db`. Программа `lost` снова напечатает только `s2` и `s3`: запрос `SELECT 1` проверяет существование номера. Касса при `audit` обнаружит ещё и конфликт `s1`, поскольку сверяет товар и количество. По списку `lost` нельзя принимать решение о повторном списании.

## 7. Проверить границы отчёта по коду

Открой [audit.sak](../examples/outbox/src/audit.sak) рядом с учебным решением. Найди четыре места с `?` внутри `compare`. Для каждого запиши, какие соединения уже открыты и в каком порядке они закроются при отказе.

| Место отказа | Что произойдёт |
|---|---|
| `reader(queue, "queue")?` | В `compare` ещё нет `defer`. Если открытие удалось, а `begin_read` отказал, `reader` сам закроет соединение |
| `reader(shop, "ledger")?` | В `compare` уже зарегистрировано закрытие очереди |
| `page(q, after)?` или `lookup(db, batch)?` | Сначала закроется склад, потом очередь. Незавершённые транзакции чтения закончатся при закрытии |

На успешном пути программа проверяет оба `commit` и только потом отдаёт `Ok(report)`. В `run` она собирает JSON. Если последняя страница повреждена, первые счётчики не попадут в вывод. Внутри отчёта `first_issue` имеет тип `Option<Issue>`. Значение JSON `null` появляется только при печати.

### Какие строки видит читатель

`open_readonly` открывает существующий файл только для чтения. `begin_read` выполняет `BEGIN DEFERRED`. Снимок закрепляет первое чтение базы. В [тесте с WAL](../tests/test_sqlite.py) писатель успевает добавить строку между `BEGIN` и первым `SELECT`, затем добавляет ещё одну между двумя `SELECT`. Получается `2, 2, 3`: читатель увидел третью строку после завершения транзакции. Проверь:

```sh
python -m unittest discover -s tests -p test_sqlite.py -k first_read_pins -k open_readonly -v
```

Касса читает метаданные очереди раньше метаданных склада. Между чтениями другой процесс может подтвердить продажу. Увидишь старое `pending` в очереди и новое `recorded` на складе. Для отчёта на определённый момент останови писателей или подготовь согласованные копии. Длительное чтение может задержать фиксацию записи при обычном журнале SQLite или очистку WAL. Проверка `application_id` различает форматы склада и очереди. Два магазина с одной схемой она не различит.

### Как обработать 10 002 строки

В первой выборке нет нижней границы: иначе повреждённый `seq=0` мог бы исчезнуть из отчёта. Остальные страницы используют `WHERE seq>? ORDER BY seq LIMIT 256`. Знак `?` внутри кавычек обозначает параметр SQLite. В него передают последний обработанный `seq`. Даже при `9223372036854775807` прибавлять единицу не требуется.

Получится 39 полных страниц, одна на 18 строк и пустая выборка для завершения цикла. Для каждой непустой страницы `lookup` запрашивает все номера одним `IN`. SQLite не обязана возвращать их по порядку очереди. Сложи результаты в `Map` по номеру и пройди исходную страницу по `seq`. Так первый конфликт останется первым, даже если склад вернул его последним.

**Контрольная работа.** Придумай вход, на котором программа ошибочно покажет успех, если разработчик пропустит проверку последней страницы. Затем запусти проверки:

```sh
python -m unittest discover -s tests -p test_outbox.py -k audit -k commit_before -v
python tools/check_course.py --chapter 32
```

**Разбор.** В [проверке границ](../tests/test_outbox.py) у последней строки максимальный `seq`. Сначала она корректна, и сумма всех шести счётчиков обязана равняться 10 002. Затем в `confirmed_ms` этой строки записывают текст. Теперь нужен отказ без JSON. Только второй опыт не поймает программу, которая отвергает все большие очереди. Первый проверяет, что она способна прочитать такую очередь до конца.

Ещё один тест оставляет конфликт на первой странице и 4096 совпадений после него. При сборке мусора на каждой безопасной точке идентификатор первой ошибки должен дожить до печати. Лимит в 2 МиБ относится к запросам памяти сгенерированной программы, которые видит [счётчик](../tests/heap_meter.h). Внутренние выделения системной библиотеки SQLite и общий объём памяти процесса он не измеряет.

Сверка отвечает на вопрос о номерах, которые **остались на кассе**. Потерянную строку самой очереди, чужую продажу на складе и неправильную сумму в `balances` ищут другими проверками. Для последней пересчитай журнал `events` и сравни результат по каждому товару, как в [проекте с остатками](18-ledger.md).

## 8. Защита проекта: восстановить журнал и проверить откат

У тебя есть исходный журнал смены, касса с тремя квитанциями и склад с одной поставкой. В этом опыте журнал полный: его четыре строки описывают все операции единственной кассы, начальные остатки нулевые. Сохрани `q.db`, `full.db` и `partial.db` без изменений. Работай с новой базой `candidate.db`. Сначала воспроизведи в ней состояние старой копии.

### Сможешь ли ты заметить частичную запись?

Отправь за один вызов импортёра две строки. Первая добавит три пачки кофе под номером `s2`. Вторая попытается изменить уже известную поставку `s1` с семи пачек на восемь. До запуска запиши, какие номера должен напечатать `lost`, если импортёр по ошибке зафиксирует первую строку отдельно.

В PowerShell:

```powershell
$dir = 'build/lesson32'
$journal = 'examples/ledger/events.jsonl'
Get-Content $journal -TotalCount 1 | & "$dir/import.exe" "$dir/candidate.db"
@('{"id":"s2","item":"coffee","delta":3}', '{"id":"s1","item":"tea","delta":8}') | & "$dir/import.exe" "$dir/candidate.db"
$LASTEXITCODE
& "$dir/till.exe" audit "$dir/q.db" "$dir/candidate.db"
$LASTEXITCODE
```

В Bash:

```bash
dir=build/lesson32
journal=examples/ledger/events.jsonl
head -n 1 "$journal" | "$dir/import.exe" "$dir/candidate.db"
printf '%s\n' '{"id":"s2","item":"coffee","delta":3}' '{"id":"s1","item":"tea","delta":8}' | "$dir/import.exe" "$dir/candidate.db"
echo $?
"$dir/till.exe" audit "$dir/q.db" "$dir/candidate.db"
echo $?
```

Первый импорт напечатает `{"item":"tea","stock":7}`. Второй вернёт `1` с сообщением `line 2: event id conflict` в stderr. Сверка вернёт `3` и тот же отчёт, что для `partial.db`: `confirmed.recorded` равен 1, `confirmed.missing` равен 2, первое расхождение у `s2`. Повтори запуск `lost.sak` из раздела 6 с `candidate.db`. Если увидишь один `s3`, значит, импортёр сохранил `s2` из неудавшейся партии. При полном откате увидишь оба номера.

Открой [код импортёра](../examples/ledger_db/src/main.sak). Найди начало транзакции в `process`, выход из `write_batch` при `Conflict` и откат в `process`. Первая строка успела изменить и `events`, и `balances` внутри транзакции. Теперь проверь, что после отката кофе исчез и из остатков. Пустой ввод заставит импортёр показать текущее состояние учебной базы.

### Как отличить восстановление от двойного списания?

Проверь остатки после отказа. Затем дважды подай исходный журнал. В той же консоли PowerShell:

```powershell
@() | & "$dir/import.exe" "$dir/candidate.db"
Get-Content $journal | & "$dir/import.exe" "$dir/candidate.db"
Get-Content $journal | & "$dir/import.exe" "$dir/candidate.db"
& "$dir/till.exe" audit "$dir/q.db" "$dir/candidate.db"
$LASTEXITCODE
```

В Bash:

```bash
"$dir/import.exe" "$dir/candidate.db" < /dev/null
"$dir/import.exe" "$dir/candidate.db" < "$journal"
"$dir/import.exe" "$dir/candidate.db" < "$journal"
"$dir/till.exe" audit "$dir/q.db" "$dir/candidate.db"
echo $?
```

Сначала должна остаться только строка с семью пачками чая. Оба последующих импорта должны вернуть код `0` и одинаковые две строки:

<!-- audit: balances -->
```jsonl
{"item":"coffee","stock":3}
{"item":"tea","stock":5}
```

Проверь расчёт вручную. На первом проходе `s1` уже есть. `s2` даёт три пачки кофе, `s3` уменьшает семь пачек чая до пяти. В четвёртой строке снова `s3` с теми же данными. Если списать его повторно, останется три пачки чая. На втором проходе все номера уже известны. Последняя сверка должна вернуть `0` и отчёт как у `full.db`. Теперь `lost` завершится без вывода.

**Что передать следующей смене.** Запиши, из какого журнала ты восстанавливал данные, на какой момент он полон и какие кассы в него входят. Приложи отчёт до восстановления, оба результата импорта, сверку после повтора и путь к сохранённой старой копии. Объясни, какой результат заставит остановить переключение. Например, если у второй кассы есть продажи после конца твоего журнала, все три проверенных номера могут совпасть, а остатки магазина окажутся неверными. Сначала получи недостающий журнал и согласуй время отсечения. В этом опыте рабочую базу мы не заменяем.

[Оглавление](README.md) · [Справочник](../docs/reference.ru.md) · [Тесты компилятора](../tests/test_propagation.py) · [Код сверки](../examples/outbox/src/audit.sak) · [Далее: отчёт из нескольких файлов](33-directories.md)
