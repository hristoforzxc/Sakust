# 50. Как отличить нулевой остаток от пропущенного поля JSON

Магазин скрывает товар, когда на складе осталось ноль штук. Вчера поставщик прислал `{"stock":0}`, сегодня прислал `{}`. В обоих случаях твоя программа вывела `0`. Можно ли по сегодняшней выгрузке утверждать, что товар закончился?

В [главе 49](49-interpolation.md) ты проверял, что количество при записи в JSON осталось числом. Теперь ты читаешь чужую выгрузку. Сначала воспроизведи ошибку на одной строке. Затем проверь карточку с вложенным остатком, посчитай стоимость заказа и напиши команду, которая решает, какую запись кассы нужно проверить. Для разбора понадобятся [JSON](10-json.md), [оператор `?`](32-propagation.md) и [суммы в копейках](42-money.md).

Работай в одной сессии PowerShell из корня репозитория или папки `src` комплекта Windows. Сохраняй каждый пример в отдельный файл в новой папке.

```powershell
$dir = (New-Item -ItemType Directory -Path ("build/lesson50-" + [guid]::NewGuid().ToString('N')) -Force).FullName
$dir
```

## 1. Поймай ошибку, пока у тебя есть исходная строка

Сохрани код как `probe.sak`. Слева от черты программа пытается получить число из текста и оставляет ноль при неудаче. Справа `std.json_field.value` проверяет наличие поля, а `std.json.stringify` показывает найденное значение в формате JSON. Попробуй предсказать обе колонки для `{}`, `{"stock":0}` и `{"stock":"0"}`.

<!-- case: {"stdin":"{}\n{\"stock\":null}\n{\"stock\":false}\n{\"stock\":0}\n{\"stock\":\"\"}\n{\"stock\":\"0\"}\n{\"stock\":\"unknown\"}\n{\"stock\":\"missing\"}\n{\"stock\":unknown}\n{\"stock\":0,\"future\":1}\n"} -->
```sakust
import std.json;
import std.json_field;
import std.result;

func inspect(line: String) {
    let doc = std.json.parse(line);
    if !doc.ok {
        print("invalid JSON");
        return;
    }
    let field = std.json.get(doc.value, "stock");
    let parsed = try_parse_int(std.json.text(field.value));
    var stock = 0;
    if parsed.ok {
        stock = parsed.value;
    }
    match std.json_field.value(doc.value, "stock") {
        Err(why) {
            print(str(stock) + " | " + why);
        }
        Ok(v) {
            print(str(stock) + " | " + std.json.stringify(v));
        }
    }
}

func main() {
    for line in lines(read_stdin()) {
        inspect(line);
    }
}
```

```text
0 | field "stock": missing
0 | null
0 | false
0 | 0
0 | ""
0 | "0"
0 | "unknown"
0 | "missing"
invalid JSON
0 | 0
```

```powershell
python -m sakust build "$dir/probe.sak" -o "$dir/probe.exe"
@(
    '{}'
    '{"stock":null}'
    '{"stock":false}'
    '{"stock":0}'
    '{"stock":""}'
    '{"stock":"0"}'
    '{"stock":"unknown"}'
    '{"stock":"missing"}'
    '{"stock":unknown}'
    '{"stock":0,"future":1}'
) | & "$dir/probe.exe"
```

В первой строке `std.json.get` вернул `ok == false`. Для служебного значения `field.value` функция `std.json.kind` возвращает `invalid`, а `std.json.text` выдаёт пустую строку. При настоящей пустой строке в пятой записи текст точно такой же. Если оставить один текст, различие уже потеряно. Число `0` и строка `"0"` тоже дают один текст.

| Что пришло | Что мы знаем |
|---|---|
| `{}` | Ключа нет. Слово `missing` в сообщении описывает результат поиска. |
| `{"stock":null}` | Ключ есть. Значение `null` может означать «остаток неизвестен», если так договорились с поставщиком. |
| `false`, `0`, `""` в поле | Это три разных значения. Только `0` подходит для целого остатка. |
| `"unknown"` или `"missing"` | Обе строки пришли от поставщика. Значение каждой определяет его договор с магазином. |
| `unknown` без кавычек | Такого значения в JSON нет. Ошибка возникает до поиска поля. |

В последней записи поставщик добавил незнакомое поле `future`. Программа его не спрашивает и спокойно читает `stock`. Если завтра поставщик переименует сам `stock`, программа справа сообщит о пропуске. Скрывать товар на основании такого пропуска нельзя.

**Проверь себя.** Передай `{"stock":12}` и `{"stock":"12"}`. Слева дважды будет `12`. Справа кавычки выдадут строку. Как отвергнуть её без сравнения печатного вывода?

## 2. Проверь вложенную карточку и остановись на первой ошибке

Теперь поставщик присылает объект `stock`. Внутри него ключ `available` хранит целое неотрицательное число. У карточки также есть непустой артикул `sku`, признак приостановки продаж `paused` и обязательное примечание `note`. Пустое примечание разрешено.

Попробуй написать `label` самостоятельно. В случае успеха верни одну строку для сотрудника магазина. При ошибке назови первое поле, которое не получилось прочитать. Проверь решение двумя тестами из `offer.sak`.

<!-- case: {"stdin":"{\"sku\":\"007\",\"stock\":{\"available\":0},\"paused\":false,\"note\":\"\",\"future\":1}\n{\"sku\":\"007\",\"stock\":null}\n{\"sku\":\"007\",\"stock\":{}}\n{\"sku\":\"007\",\"stock\":{\"available\":\"0\"}}\n{\"sku\":\"007\",\"stock\":{\"available\":2},\"paused\":\"false\",\"note\":\"\"}\n","reject":[["let doc = std.json.parse(text);","let doc = std.json.parse(text)?;","'?' requires std.result.Result or std.option.Option, found std.json.Result"]]} -->
```sakust
import std.json;
import std.json_field;
import std.result;

func label(text: String) -> std.result.Result<String, String> {
    let doc = std.json.parse(text);
    if !doc.ok {
        return ::Err("JSON byte " + str(doc.offset) + ": " + doc.error);
    }
    let sku = std.json_field.string(doc.value, "sku")?;
    let n = std.json_field.integer(std.json_field.object(doc.value, "stock")?, "available")?;
    let paused = std.json_field.boolean(doc.value, "paused")?;
    let note = std.json_field.string(doc.value, "note")?;
    if sku == "" || n < 0 {
        return ::Err("empty sku or negative stock");
    }
    return ::Ok(std.json.quote(sku) + " stock=" + str(n) + " paused=" + str(paused) + " note=" + std.json.quote(note));
}

func test_zero_is_valid() {
    let text = "{\"sku\":\"007\",\"stock\":{\"available\":0},\"paused\":false,\"note\":\"\"}";
    match label(text) {
        Ok(s) {
            assert(s == "\"007\" stock=0 paused=false note=\"\"", s);
        }
        Err(why) {
            assert(false, why);
        }
    }
}

func test_wrong_parent_stops_before_reading_paused() {
    match label("{\"sku\":\"007\",\"stock\":null}") {
        Ok(s) {
            assert(false, s);
        }
        Err(why) {
            assert(why == "field \"stock\": expected object, got null", why);
        }
    }
}

func main() {
    for line in lines(read_stdin()) {
        match label(line) {
            Ok(s) {
                print(s);
            }
            Err(why) {
                print(why);
            }
        }
    }
}
```

```text
"007" stock=0 paused=false note=""
field "stock": expected object, got null
field "available": missing
field "available": expected number, got string
field "paused": expected bool, got string
```

```powershell
python -m sakust test "$dir/offer.sak"
python -m sakust build "$dir/offer.sak" -o "$dir/offer.exe"
@(
    '{"sku":"007","stock":{"available":0},"paused":false,"note":"","future":1}'
    '{"sku":"007","stock":null}'
    '{"sku":"007","stock":{}}'
    '{"sku":"007","stock":{"available":"0"}}'
    '{"sku":"007","stock":{"available":2},"paused":"false","note":""}'
) | & "$dir/offer.exe"
```

Разбери строку `let n = …` изнутри наружу.

1. `object(doc.value, "stock")` проверяет наличие ключа и вид значения. Для `null` внутренний `?` сразу возвращает из `label` ошибку с именем `stock`. До чтения `paused` дело не доходит. Именно это проверяет второй тест.
2. Для `"stock":{}` внутренний `?` извлекает пустой объект. Теперь `integer` ищет `available` внутри него. Ошибка указывает на `available`. Если передать имя `"stock.available"` напрямую, библиотека будет искать один ключ с точкой в имени.
3. Внешний `?` отдаёт переменной `n` значение типа `Int`. Дальше действуют правила магазина. Библиотека умеет прочитать `-1`, а магазин запрещает отрицательный остаток.

В первых трёх программах главы каждая строка ввода содержит отдельный документ JSON. Для сравнения программа печатает в stdout и успехи, и ошибки отдельных записей. В разделе 4 мы перейдём к команде, которая принимает один документ и сообщает о неудаче кодом выхода.

**Разбери диагностику.** Замени `let doc = std.json.parse(text);` на `let doc = std.json.parse(text)?;` в `offer.sak` и выполни `python -m sakust check "$dir/offer.sak"`. Компилятор укажет на знак `?` и сообщит `'?' requires std.result.Result or std.option.Option, found std.json.Result`.

Имена похожи. `std.json.Result` — структура с полями `ok`, `value`, `offset` и `error`. Ветвь `if !doc.ok` сохраняет байтовую позицию синтаксической ошибки. Функции `std.json_field` возвращают `std.result.Result<T, String>` с вариантами `Ok` и `Err`, поэтому к ним применим `?`. Восстанови исходную строку и запусти тесты ещё раз.

**Упражнение.** Передай первую карточку с остатком `-1`, затем удали из неё `note`, сохранив `-1`. Что выведет программа?

**Решение.** Сначала `empty sku or negative stock`, затем `field "note": missing`. Вторая карточка не доходит до проверки знака. Порядок проверок определяет, какую ошибку увидит поставщик первой.

## 3. Выбери, что сохранить от числа

Сравни `1`, `1.0` и `1e0`. Для счётчика кассы поставщик обещал целую запись. Для графика температуры тебе достаточно приближённого значения. Для повторной выгрузки нужно сохранить каждую цифру и вид экспоненты. Стоит ли выбирать один способ чтения для всех трёх задач?

В `numbers.sak` первый столбец показывает исходную запись, второй — результат `integer`, третий — результат `decimal`. Оба преобразования вызываются через `match`. Что ты не увидишь, если поставить `?` сразу после `integer`?

<!-- case: {"stdin":"{\"n\":1}\n{\"n\":1.0}\n{\"n\":1e0}\n{\"n\":9007199254740993}\n{\"n\":9223372036854775808}\n{\"n\":1e400}\n{\"n\":\"1\"}\n"} -->
```sakust
import std.json;
import std.json_field;
import std.result;

func describe(row: std.json.Value) -> std.result.Result<String, String> {
    let raw = std.json_field.number_text(row, "n")?;
    var exact = "";
    match std.json_field.integer(row, "n") {
        Ok(n) {
            exact = str(n);
        }
        Err(why) {
            exact = why;
        }
    }
    var decimal = "";
    match std.json_field.decimal(row, "n") {
        Ok(n) {
            decimal = float_text(n);
        }
        Err(why) {
            decimal = why;
        }
    }
    return ::Ok(raw + " | " + exact + " | " + decimal);
}

func main() {
    for line in lines(read_stdin()) {
        let doc = std.json.parse(line);
        if !doc.ok {
            print(doc.error);
            continue;
        }
        match describe(doc.value) {
            Ok(s) {
                print(s);
            }
            Err(why) {
                print(why);
            }
        }
    }
}
```

```text
1 | 1 | 1
1.0 | field "n": invalid decimal Int | 1
1e0 | field "n": invalid decimal Int | 1
9007199254740993 | 9007199254740993 | 9007199254740992
9223372036854775808 | field "n": Int parsing overflow | 9.2233720368547758e+18
1e400 | field "n": invalid decimal Int | field "n": Float parsing overflow
field "n": expected number, got string
```

```powershell
python -m sakust build "$dir/numbers.sak" -o "$dir/numbers.exe"
@(
    '{"n":1}'
    '{"n":1.0}'
    '{"n":1e0}'
    '{"n":9007199254740993}'
    '{"n":9223372036854775808}'
    '{"n":1e400}'
    '{"n":"1"}'
) | & "$dir/numbers.exe"
```

Вторая строка объясняет выбор `match`. После ошибки `invalid decimal Int` нам ещё интересно, что получится в третьей колонке. А для строки `"1"` не подходит даже `number_text`, поэтому там срабатывает `?` и печатается одно сообщение.

* `number_text` возвращает текст числа без преобразования. Для `1e400` этот путь по-прежнему работает.
* `integer` читает целую запись в пределах от `-9223372036854775808` до `9223372036854775807`. У `1.0` и `1e0` не подходит форма записи. У `9223372036854775808` подходящая форма, но не хватает диапазона.
* `decimal` возвращает `Float`. Сравни последние цифры в четвёртой строке. У `2^53 + 1` уже нет точного представления в этом типе. Программа успешно прочитала число и потеряла единицу. Для `1e400` преобразование вернуло ошибку переполнения.

**Опыт.** Передай `{"n":1e-500}`. Первый столбец сохранит запись. В третьем появится `Float parsing underflow`, потому что ненулевое значение округлилось бы до нуля. Для артикула `"007"` выбери `string`. В JSON запись числа `007` с ведущими нулями вообще недопустима.

## 4. Посчитай заказ и укажи ошибочную позицию

В одном документе лежит заказ `order` с номером `id` и массивом `items`. Первая позиция — две пачки по `1.25` рубля, вторая — одна за `1.00`. Цену поставщик передаёт строкой. Все цены в рублях, количество целое и положительное. Подарок по цене `"0.00"` разрешён. Пустой заказ, пустой номер и отрицательная цена запрещены.

Сохрани решение как `invoice.sak`. Сначала прочитай `test_bad_second_price`. Чем в нём вторая позиция отличается от правильной? Напиши `line_cost` так, чтобы она работала с одной позицией и ничего не знала о её номере.

<!-- case: {"stdin":"{\"order\":{\"id\":\"007\",\"items\":[{\"qty\":2,\"price\":\"1.25\"},{\"qty\":1,\"price\":\"1.00\"}]}}\n","reject":[["std.money.parse(std.json_field.string(row, \"price\")?)?","std.money.parse(std.json_field.decimal(row, \"price\")?)?","type mismatch: expected String, found Float; implicit conversions are not supported"]]} -->
```sakust
import std.json;
import std.json_field;
import std.money;
import std.result;

func line_cost(row: std.json.Value) -> std.result.Result<std.money.Amount, String> {
    let qty = std.json_field.integer(row, "qty")?;
    if qty < 1 {
        return ::Err("expected positive qty");
    }
    let price = std.money.parse(std.json_field.string(row, "price")?)?;
    if price.cents < 0 {
        return ::Err("negative price");
    }
    return std.money.multiply(price, qty);
}

func invoice(text: String) -> std.result.Result<String, String> {
    let doc = std.json.parse(text);
    if !doc.ok {
        return ::Err("JSON byte " + str(doc.offset) + ": " + doc.error);
    }
    let order = std.json_field.object(doc.value, "order")?;
    let id = std.json_field.string(order, "id")?;
    let items = std.json_field.array(order, "items")?;
    if id == "" || len(items) == 0 {
        return ::Err("empty order or id");
    }
    var sum = std.money.Amount { cents: 0 };
    for i, row in items {
        match line_cost(row) {
            Err(why) {
                return ::Err("item " + str(i + 1) + ": " + why);
            }
            Ok(cost) {
                sum = std.money.add(sum, cost)?;
            }
        }
    }
    return ::Ok(std.json.quote(id) + " total=" + std.money.format(sum));
}

func test_bad_second_price() {
    let items = "[{\"qty\":2,\"price\":\"1.25\"},{\"qty\":1,\"price\":1.00}]";
    match invoice("{\"order\":{\"id\":\"007\",\"items\":" + items + "}}") {
        Ok(s) {
            assert(false, s);
        }
        Err(why) {
            assert(why == "item 2: field \"price\": expected string, got number", why);
        }
    }
}

func main() -> Int {
    let input = try_read_stdin();
    if !input.ok {
        eprint(input.error);
        return 1;
    }
    match invoice(input.value) {
        Ok(s) {
            print(s);
            return 0;
        }
        Err(why) {
            eprint(why);
            return 1;
        }
    }
}
```

```text
"007" total=3.50
```

```powershell
python -m sakust test "$dir/invoice.sak"
python -m sakust build "$dir/invoice.sak" -o "$dir/invoice.exe"
$order = '{"order":{"id":"007","items":[{"qty":2,"price":"1.25"},{"qty":1,"price":"1.00"}]}}'
$order | & "$dir/invoice.exe"
```

`array` возвращает элементы в порядке выгрузки. Внутри `line_cost` первый `?` на строке с ценой извлекает `String`, второй получает `std.money.Amount`. Умножение даёт `250` и `100` копеек, сложение даёт `350`. Только перед выводом `format` расставляет точку и дописывает ноль.

Цикл в `invoice` знает индекс `i` и в ветви `Err` дописывает к сообщению `i + 1`. Если заменить этот `match` на `let cost = line_cost(row)?;`, ошибка дойдёт до вызывающего кода без номера. Тест заметит потерю.

Проверь, что программа не напечатает сумму за первую позицию, если вторая испорчена. Запусти по очереди три вызова.

```powershell
$order.Replace('"1.00"', '1.00') | & "$dir/invoice.exe"
$LASTEXITCODE
$order.Replace('"1.00"', '"1.000"') | & "$dir/invoice.exe"
$LASTEXITCODE
$order.Replace('"1.00"', '"92233720368547758.07"') | & "$dir/invoice.exe"
$LASTEXITCODE
```

Во всех трёх случаях stdout пуст, код выхода равен `1`. В stderr по очереди появятся следующие сообщения.

```text
item 2: field "price": expected string, got number
item 2: invalid amount
amount overflow
```

Первая ошибка возникла при выборе типа поля. Во втором случае строка прочитана, но в ней три дробных знака. В третьем обе позиции по отдельности помещаются в `Amount`. Сбой произошёл на `add`, поэтому в сообщении нет номера позиции. Чтобы добавить номер и туда, обработай результат `add` через `match` по образцу `line_cost`.

**Разбери диагностику.** Временно замени `std.json_field.string(row, "price")?` на `std.json_field.decimal(row, "price")?` и запусти `python -m sakust check "$dir/invoice.sak"`. Получишь `type mismatch: expected String, found Float; implicit conversions are not supported`. Преобразование через `float_text` не вернёт исходную запись с тремя нулями. Восстанови `string` и снова запусти тест.

## 5. Реши, что делать с отчётом кассы

Вернись к [очереди кассы](31-outbox.md). Пока касса не получила подтверждение, запись может отсутствовать в журнале. Если подтверждение уже получено, пропуск требует проверки. Разные данные под одним номером требуют проверки в обоих случаях.

Команда [audit_summary](../examples/audit_summary.sak) читает полный отчёт `outbox audit`. Она считает число ожидающих событий `pending`, подтверждённых `confirmed` и проблем `issues`. Для первой проблемы она сверяет вид расхождения со счётчиками и переносит номер события в `first_id`. Если проблем нет, она пишет `"first_id":null`.

Напиши потребителя этой сводки в `decision.sak`. На входе один документ. Прими решение по первому подходящему правилу.

| Условие для корректной сводки | Вывод | Код |
|---|---|---|
| Есть расхождения | `check` и первый номер в кавычках | `3` |
| Расхождений нет, остались ожидающие события | `pending` и их число | `0` |
| Все события подтверждены и расхождений нет | `clear` | `0` |

Прежде чем писать `main`, разбери два случая с `issues == 0`. В одном документе `first_id` равен `null`, в другом его забыли передать. Первый годится для решения. Второй может оказаться неполным отчётом. Какая функция проверяет наличие ключа и разрешает `null`?

<!-- case: {"stdin":"{\"pending\":1,\"confirmed\":0,\"issues\":1,\"first_id\":\"s1\"}\n","code":3} -->
```sakust
import std.json;
import std.json_field;
import std.result;

enum Decision {
    Clear;
    Wait(Int);
    Check(String);
}

func decide(text: String) -> std.result.Result<Decision, String> {
    let doc = std.json.parse(text);
    if !doc.ok {
        return ::Err("JSON byte " + str(doc.offset) + ": " + doc.error);
    }
    let pending = std.json_field.integer(doc.value, "pending")?;
    let confirmed = std.json_field.integer(doc.value, "confirmed")?;
    let issues = std.json_field.integer(doc.value, "issues")?;
    let first = std.json_field.value(doc.value, "first_id")?;
    if pending < 0 || confirmed < 0 || issues < 0 {
        return ::Err("negative counter");
    }
    if issues > pending && issues - pending > confirmed {
        return ::Err("more issues than events");
    }
    if issues > 0 {
        if std.json.kind(first) != "string" || std.json.text(first) == "" {
            return ::Err("expected nonempty first_id");
        }
        return ::Ok(::Check(std.json.text(first)));
    }
    if std.json.kind(first) != "null" {
        return ::Err("expected null first_id");
    }
    if pending > 0 {
        return ::Ok(::Wait(pending));
    }
    return ::Ok(::Clear);
}

func test_missing_id_is_not_null() {
    match decide("{\"pending\":0,\"confirmed\":1,\"issues\":0}") {
        Err(why) {
            assert(why == "field \"first_id\": missing", why);
        }
        Ok(action) {
            assert(false, "accepted incomplete summary");
        }
    }
}

func main() -> Int {
    let input = try_read_stdin();
    if !input.ok {
        eprint(input.error);
        return 1;
    }
    match decide(input.value) {
        Err(why) {
            eprint(why);
            return 1;
        }
        Ok(action) {
            match action {
                Clear {
                    print("clear");
                }
                Wait(n) {
                    print("pending " + str(n));
                }
                Check(id) {
                    print("check " + std.json.quote(id));
                    return 3;
                }
            }
            return 0;
        }
    }
}
```

```text
check "s1"
```

```powershell
python -m sakust test "$dir/decision.sak"
python -m sakust build "$dir/decision.sak" -o "$dir/decision.exe"
'{"pending":1,"confirmed":0,"issues":1,"first_id":"s1"}' | & "$dir/decision.exe"
$LASTEXITCODE
```

Получишь `check "s1"` и код `3`. У этого события ещё нет подтверждения, но расхождение уже найдено. Проверка расхождений должна стоять раньше ветви `Wait`.

`value` требует, чтобы ключ присутствовал. Дальше при `issues > 0` мы требуем непустую строку, при `issues == 0` принимаем только `null`. Строка `"null"` годится в качестве номера при наличии проблемы. Кавычки в выводе добавляет `std.json.quote`.

**Почему условие такое длинное?** Попытка вычислить `pending + confirmed` может вызвать переполнение, даже когда каждое число помещается в `Int`. Сначала программа отвергает отрицательные счётчики. Если `issues <= pending`, проблем заведомо не больше, чем событий. Иначе можно безопасно вычесть `pending` из `issues` и сравнить остаток с `confirmed`. Эта проверка выявляет невозможные числа. Восстановить по сводке содержимое журнала нельзя.

## 6. Получи сводку из двух настоящих баз

Собери [кассу](../examples/outbox/src/main.sak), [импорт журнала](../examples/ledger_db/src/main.sak) и команду для сводки. В очереди появится событие `s1` о семи пачках чая. В журнал пока занеси только другое событие `init`. Сервер для опыта не нужен. Используй новую папку с начала главы, чтобы не затронуть рабочие базы.

```powershell
python -m sakust build examples/outbox -o "$dir/till.exe"
if ($LASTEXITCODE -ne 0) { throw 'outbox build failed' }
python -m sakust build examples/ledger_db -o "$dir/import.exe"
if ($LASTEXITCODE -ne 0) { throw 'ledger build failed' }
python -m sakust build examples/audit_summary.sak -o "$dir/summary.exe"
if ($LASTEXITCODE -ne 0) { throw 'summary build failed' }
$sale = '{"id":"s1","item":"tea","delta":7}'
$sale | & "$dir/till.exe" enqueue "$dir/q.db"
if ($LASTEXITCODE -ne 0) { throw 'enqueue failed' }
'{"id":"init","item":"tea","delta":1}' | & "$dir/import.exe" "$dir/store.db"
if ($LASTEXITCODE -ne 0) { throw 'import failed' }
```

Сохрани результат каждой команды и сразу запомни её код. Если просто соединить три команды через `|`, в конце `$LASTEXITCODE` покажет код последней. Здесь и `0`, и `3` разрешают передать отчёт дальше. При другом коде прерви обработку.

```powershell
function Show-Lesson50Audit {
    $raw = & "$dir/till.exe" audit "$dir/q.db" "$dir/store.db"
    $auditCode = $LASTEXITCODE
    if ($auditCode -notin 0, 3) { throw "audit failed ($auditCode)" }
    $raw
    $summary = $raw | & "$dir/summary.exe"
    $summaryCode = $LASTEXITCODE
    if ($summaryCode -notin 0, 3) { throw "summary failed ($summaryCode)" }
    $summary
    $summary | & "$dir/decision.exe"
    $decisionCode = $LASTEXITCODE
    if ($decisionCode -notin 0, 3) { throw "decision failed ($decisionCode)" }
    "codes $auditCode $summaryCode $decisionCode"
}
Show-Lesson50Audit
```

```text
{"pending":{"recorded":0,"missing":1,"conflict":0},"confirmed":{"recorded":0,"missing":0,"conflict":0},"first_issue":null}
{"pending":1,"confirmed":0,"issues":0,"first_id":null}
pending 1
codes 0 0 0
```

В `pending` ключ `missing` присутствует, его значение равно `1`. Это число ожидающих событий, которых ещё нет в журнале. В сообщении `field "missing": missing` последнее слово означало бы, что в отчёте забыли сам счётчик.

Теперь занеси в журнал событие `s1` с восемью пачками. Предскажи, какой счётчик уменьшится, какой возрастёт и изменится ли общее число ожидающих событий.

```powershell
'{"id":"s1","item":"tea","delta":8}' | & "$dir/import.exe" "$dir/store.db"
if ($LASTEXITCODE -ne 0) { throw 'second import failed' }
Show-Lesson50Audit
```

После вывода импорта увидишь четыре строки.

```text
{"pending":{"recorded":0,"missing":0,"conflict":1},"confirmed":{"recorded":0,"missing":0,"conflict":0},"first_issue":{"id":"s1","confirmed":false,"state":"conflict"}}
{"pending":1,"confirmed":0,"issues":1,"first_id":"s1"}
check "s1"
codes 3 3 3
```

Число ожидающих событий `pending` осталось равным единице. У записи изменилось состояние. Поле `confirmed` внутри `first_issue` содержит настоящее логическое `false`. Оно указывает, в какой группе искать конфликт.

**Последняя проверка.** Сравни два коротких документа. Во втором не хватает ровно одного поля.

```powershell
'{"pending":0,"confirmed":1,"issues":0,"first_id":null}' | & "$dir/decision.exe"
$LASTEXITCODE
'{"pending":0,"confirmed":1,"issues":0}' | & "$dir/decision.exe"
$LASTEXITCODE
```

Первая команда выведет `clear` и завершится с кодом `0`. У второй stdout пуст, в stderr появится `field "first_id": missing`, код равен `1`. В этом случае нельзя делать вывод о состоянии кассы. Код `3` в предыдущем опыте означал, что отчёт удалось прочитать и в нём найдено конкретное расхождение.

**Для самостоятельной работы.** В `decision.sak` добавь тест, который передаёт `{"pending":0,"confirmed":1,"issues":1,"first_id":"null"}` и проверяет именно вариант `Check` с номером `"null"`. Затем замени строку на `null`. Программа должна вернуть `Err("expected nonempty first_id")`. Прогони `python -m sakust test "$dir/decision.sak"`. Если оба входа дают один ответ, проверь, не потерял ли ты вид значения раньше вызова `std.json.kind`.

[Глава 49](49-interpolation.md) · [Оглавление](README.md) · [Глава 51. Частичное обновление по JSON](51-json-patch.md) · [Справочник](../docs/reference.ru.md#stdjson_field)
