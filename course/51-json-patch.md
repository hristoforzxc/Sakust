# 51. Как обновить часть карточки товара по JSON

Магазин продаёт до пяти пачек чая в одни руки. Сотрудник изменил примечание к товару и нажал «Сохранить». Через минуту касса разрешила продать одному покупателю десять пачек. В запросе было только `{"note":"summer"}`. Почему изменился лимит?

В [главе 50](50-json-fields.md) ты читал полный отчёт и требовал все обязательные поля. Теперь клиент присылает **только изменения**. Начни с вопроса, что именно просит клиент. Затем примени запрос к карточке в памяти и проверь, что произойдёт, если два сотрудника открыли одну версию.

Все три программы можно выполнить в [редакторе](https://hristoforzxc.github.io/Sakust/play.html). В полной версии курса нажми «В редактор» над исходником. Данные уже будут в поле «Ввод». Нажми Ctrl+Enter. Каждая строка ввода содержит отдельный запрос. Для работы в терминале сохрани пары блоков JSON Lines и Sakust в указанные файлы в кодировке UTF-8.

## 1. Реши, что делать с лимитом

Сначала договоримся, как касса должна реагировать на разные значения поля `limit`.

| Запрос | Нужное действие | Сколько пачек можно купить после запроса |
|---|---|---|
| `{}` | Сохранить прежний лимит | До пяти |
| `{"limit":null}` | Снять лимит | Сколько есть в наличии |
| `{"limit":0}` | Установить ноль | Ни одной |
| `{"limit":"0"}` | Отклонить запрос | До пяти |

Во всех четырёх опытах исходный лимит равен пяти. Значение `null` снимает ограничение по договорённости с магазином. В другом сервисе такое действие могут запретить.

Сохрани вход как `limit.jsonl`. До запуска реши, на каком этапе отклонить `1.0`, `-2` и повторяющийся ключ.

```jsonl
{}
{"limit":null}
{"limit":0}
{"limit":3}
{"limit":"0"}
{"limit":1.0}
{"limit":-2}
[]
{"limit":1,"limit":2}
```

В `limit.sak` функция `action` только называет действие. Карточка появится во втором примере.

<!-- case: {"stdin":"{}\n{\"limit\":null}\n{\"limit\":0}\n{\"limit\":3}\n{\"limit\":\"0\"}\n{\"limit\":1.0}\n{\"limit\":-2}\n[]\n{\"limit\":1,\"limit\":2}\n","reject":[["        Null {\n            return ::Ok(\"clear\");\n        }\n","","non-exhaustive match; missing variants: Null"]]} -->
```sakust
import std.json;
import std.json_field;
import std.result;

func action(row: std.json.Value) -> std.result.Result<String, String> {
    match std.json_field.optional_integer(row, "limit")? {
        Missing {
            return ::Ok("keep");
        }
        Null {
            return ::Ok("clear");
        }
        Present(n) {
            if n < 0 {
                return ::Err("negative limit");
            }
            return ::Ok(f"set {n}");
        }
    }
}

func main() {
    for line in lines(read_stdin()) {
        let doc = std.json.parse(line);
        if !doc.ok {
            print(f"JSON byte {doc.offset}: {doc.error}");
            continue;
        }
        match action(doc.value) {
            Ok(change) {
                print(change);
            }
            Err(why) {
                print(why);
            }
        }
    }
}
```

```text
keep
clear
set 0
set 3
field "limit": expected number, got string
field "limit": invalid decimal Int
negative limit
field "limit": expected object as parent, got array
JSON byte 11: duplicate member name
```

```powershell
Get-Content -Encoding utf8 limit.jsonl | python -m sakust run limit.sak
```

У `std.json_field.optional_integer` два уровня результата. Снаружи `std.result.Result` сообщает об успехе или ошибке. Оператор `?` при ошибке сразу возвращает `Err` из `action`. При успехе остаётся `std.json_field.Field<Int>`. Его разбирает `match`.

- `Missing` означает, что в объекте нет ключа `limit`.
- `Null` сообщает, что ключ есть и клиент передал `null`.
- `Present(n)` даёт целое число, в том числе ноль.

В строке с повтором ключа ошибку находит уже `std.json.parse`. Число `11` указывает смещение в байтах от начала строки, с нуля. В `[]` разбор проходит, но искать именованное поле можно только в объекте. Запись `1.0` допустима в JSON, однако для `Int` требуется целая форма. Число `-2` проходит обе проверки. Его отвергает правило магазина в ветке `Present`.

**Проверь полноту ветвления.** Временно удали ветку `Null` целиком. Нажми «Проверить» или выполни `python -m sakust check limit.sak`. В сообщении `non-exhaustive match` компилятор назовёт пропущенный вариант. Верни ветку и попробуй `{"limti":0}`. Получишь `keep`. Здесь программа спрашивает только про ключ `limit` и игнорирует все прочие ключи. Если опечатка должна останавливать обновление, на входе нужна отдельная проверка допустимых имён.

## 2. Сохрани карточку целиком или откажись от правки

В начале лимит равен пяти, примечание содержит `tea`. Теперь каждая следующая строка относится к результату предыдущей. В файле `card.jsonl` у второго запроса правильный лимит и ошибочное примечание. Запиши ожидаемые значения **обоих** полей после отказа.

```jsonl
{}
{"limit":0,"note":false}
{"limit":0,"note":""}
{"note":"null"}
{"note":null}
{"limit":null}
{"limit":null}
```

Для сохранённого значения достаточно `std.option.Option<T>`. Например, `Some(5)` означает лимит в пять пачек, а `None` означает, что лимит снят. Запросу дополнительно нужно действие «оставь как было». Попробуй до чтения решения написать функцию `choose`, которая получает прежнее значение и одну из трёх команд `Field<T>`.

Сохрани решение как `card.sak`.

<!-- case: {"stdin":"{}\n{\"limit\":0,\"note\":false}\n{\"limit\":0,\"note\":\"\"}\n{\"note\":\"null\"}\n{\"note\":null}\n{\"limit\":null}\n{\"limit\":null}\n","reject":[["std.json_field.optional_string(doc.value, \"note\")?","std.json_field.optional_boolean(doc.value, \"note\")?","type mismatch: expected String, found Bool; implicit conversions are not supported"]]} -->
```sakust
import std.json;
import std.json_field;
import std.option;
import std.result;

struct Card {
    limit: std.option.Option<Int>;
    note: std.option.Option<String>;
}

func choose<T>(old: std.option.Option<T>, change: std.json_field.Field<T>) -> std.option.Option<T> {
    match change {
        Missing {
            return old;
        }
        Null {
            return ::None;
        }
        Present(value) {
            return ::Some(value);
        }
    }
}

func update(old: Card, line: String) -> std.result.Result<Card, String> {
    let doc = std.json.parse(line);
    if !doc.ok {
        return ::Err(doc.error);
    }
    let limit = choose(old.limit, std.json_field.optional_integer(doc.value, "limit")?);
    if std.option.unwrap_or(limit, 0) < 0 {
        return ::Err("negative limit");
    }
    let note = choose(old.note, std.json_field.optional_string(doc.value, "note")?);
    return ::Ok(Card { limit: limit, note: note });
}

func show_limit(limit: std.option.Option<Int>) -> String {
    match limit {
        None {
            return "null";
        }
        Some(n) {
            return str(n);
        }
    }
}

func show_note(note: std.option.Option<String>) -> String {
    match note {
        None {
            return "null";
        }
        Some(s) {
            return std.json.quote(s);
        }
    }
}

func describe(card: Card) -> String {
    return f"limit={show_limit(card.limit)} note={show_note(card.note)}";
}

func test_empty_note_is_present() {
    let card = Card { limit: ::Some(5), note: ::None };
    match update(card, "{\"note\":\"\"}") {
        Ok(next) {
            assert(describe(next) == "limit=5 note=\"\"", describe(next));
        }
        Err(why) {
            assert(false, why);
        }
    }
}

func main() {
    var card = Card { limit: ::Some(5), note: ::Some("tea") };
    for line in lines(read_stdin()) {
        match update(card, line) {
            Ok(next) {
                card = next;
            }
            Err(why) {
                print(f"rejected: {why}");
            }
        }
        print(describe(card));
    }
}
```

```text
limit=5 note="tea"
rejected: field "note": expected string, got bool
limit=5 note="tea"
limit=0 note=""
limit=0 note="null"
limit=0 note=null
limit=null note=null
limit=null note=null
```

```powershell
python -m sakust test card.sak
Get-Content -Encoding utf8 card.jsonl | python -m sakust run card.sak
```

Проследи за вторым запросом. Внутри `update` переменная `limit` уже содержит `Some(0)`. Чтение `note` возвращает ошибку, потому что `false` имеет тип `Bool`. Оператор `?` завершает функцию раньше создания новой карточки. Присваивание `card = next` находится только в ветке `Ok`. После сообщения об отказе ты видишь прежние `5` и `"tea"`. Эта гарантия относится к одной карточке в памяти. Предыдущие успешные запросы сохраняют силу.

Функция `unwrap_or(limit, 0)` нужна лишь для сравнения с нулём. При снятом лимите проверка на отрицательное число проходит, а в саму карточку по-прежнему попадает `None`. В примечании `""`, `"null"` и `null` тоже сохраняют разный смысл. В первых двух случаях `show_note` добавляет кавычки через `std.json.quote`.

**Вернись к первой продаже.** Запусти программу с единственной строкой `{"note":"summer"}`. Ожидаемый ответ — `limit=5 note="summer"`. Если в `choose` вернуть `::None` для `Missing`, касса потеряет лимит при любом изменении примечания. Воспроизведи ошибку и верни `return old;`. Тест `test_empty_note_is_present` тоже заметит потерю пятёрки.

**Две проверки.** Замени `optional_string` на `optional_boolean` в вызове `choose` для `note`. Компилятор определил `T` по типу `old.note` и ожидает `String`. После проверки верни `optional_string`. Затем повтори последнюю строку входа ещё раз. Повторное снятие лимита даёт то же состояние. Это свойство называется *идемпотентностью*. Оно полезно при потере ответа, но у повторного запроса есть ещё один риск.

## 3. Останови запоздавшее обновление

Два сотрудника открыли настройки самовывоза в версии 7. Первый оставил обычную выдачу и отключил ускоренную. Второй отправил старую форму с просьбой отключить самовывоз целиком. Как узнать, что он ещё не видел правку коллеги?

В этом примере каждый запрос обязан содержать `version`. Успешный запрос увеличивает версию на единицу, даже если состояние осталось прежним. При отказе версия сохраняется.

| Изменение | Действие |
|---|---|
| Ключ `pickup` пропущен или передан `"pickup":{}` | Сохранить текущий режим |
| `"pickup":null` | Отключить самовывоз |
| `"pickup":{"express":false}` | Оставить доступной только обычную выдачу |
| `"pickup":{"express":true}` | Включить обычную и ускоренную выдачу |
| `"pickup":{"express":null}` | Отклонить запрос, поскольку для скорости нужен явный выбор |

Сохрани вход как `pickup.jsonl`. Перед какими запросами версия в памяти будет равна 8?

```jsonl
{"version":7,"pickup":{"express":false}}
{"version":7,"pickup":null}
{"version":8,"pickup":{"express":null}}
{"version":8,"pickup":null}
{"version":9,"pickup":{}}
{"version":10,"pickup":{"express":true}}
```

В `pickup.sak` посмотри, где читается вложенное поле `express`. Какое сообщение получил бы сотрудник, если бы программа попыталась искать его внутри `null`?

<!-- case: {"stdin":"{\"version\":7,\"pickup\":{\"express\":false}}\n{\"version\":7,\"pickup\":null}\n{\"version\":8,\"pickup\":{\"express\":null}}\n{\"version\":8,\"pickup\":null}\n{\"version\":9,\"pickup\":{}}\n{\"version\":10,\"pickup\":{\"express\":true}}\n","reject":[["return ::Ok(::On(flag));","return ::Ok(::On(\"false\"));","type mismatch: expected Bool, found String; implicit conversions are not supported"]]} -->
```sakust
import std.json;
import std.json_field;
import std.result;

enum Pickup {
    Off;
    On(Bool);
}

func describe(pickup: Pickup) -> String {
    match pickup {
        Off {
            return "off";
        }
        On(express) {
            return f"on express={express}";
        }
    }
}

func accept(old: Pickup, version: Int, line: String) -> std.result.Result<Pickup, String> {
    let doc = std.json.parse(line);
    if !doc.ok {
        return ::Err(doc.error);
    }
    let expected = std.json_field.integer(doc.value, "version")?;
    if expected != version {
        return ::Err(f"stale version {expected}");
    }
    match std.json_field.optional_object(doc.value, "pickup")? {
        Missing {
            return ::Ok(old);
        }
        Null {
            return ::Ok(::Off);
        }
        Present(settings) {
            match std.json_field.optional_boolean(settings, "express")? {
                Missing {
                    return ::Ok(old);
                }
                Null {
                    return ::Err("express cannot be null");
                }
                Present(flag) {
                    return ::Ok(::On(flag));
                }
            }
        }
    }
}

func test_stale_request() {
    match accept(::On(false), 8, "{\"version\":7,\"pickup\":null}") {
        Ok(value) {
            assert(false, describe(value));
        }
        Err(why) {
            assert(why == "stale version 7", why);
        }
    }
}

func main() {
    var pickup = Pickup::On(true);
    var version = 7;
    for line in lines(read_stdin()) {
        match accept(pickup, version, line) {
            Ok(next) {
                pickup = next;
                version = version + 1;
            }
            Err(why) {
                print(f"rejected: {why}");
            }
        }
        print(f"v{version} {describe(pickup)}");
    }
}
```

```text
v8 on express=false
rejected: stale version 7
v8 on express=false
rejected: express cannot be null
v8 on express=false
v9 off
v10 off
v11 on express=true
```

```powershell
python -m sakust test pickup.sak
Get-Content -Encoding utf8 pickup.jsonl | python -m sakust run pickup.sak
python tools/check_course.py --chapter 51
```

Перед вторым, третьим и четвёртым запросами в памяти хранится версия 8. Второй отклонён из-за устаревшей версии 7. Третий дошёл до вложенного поля, где магазин запретил `null`. Четвёртый сбросил весь объект, поэтому до чтения `express` дело не дошло. Если искать ключ в `null`, библиотека сообщит `expected object as parent, got null`. В пятом запросе пришёл пустой объект, и самовывоз остался выключенным.

**Проверь типы.** Замени `return ::Ok(::On(flag));` на `return ::Ok(::On("false"));`. Для `On` нужен `Bool`. Строку в кавычках компилятор отклонит. Верни исходную ветку и передай `{"version":7,"pickup":{"express":"false"}}` единственной строкой. Теперь программа соберётся, а ошибку в документе обнаружит `optional_boolean` при запуске.

**Самостоятельная работа.** Вставь копию первой строки сразу после неё. Какой ответ получит клиент, если ответ на исходную команду потерялся? Затем попробуй тот же повтор в конце файла. Убедись, что ускоренная выдача осталась включённой. По одному сообщению `stale version 7` клиент не узнает, кто успел изменить карточку. Для точного ответа на повтор потребуется сохранять идентификатор запроса вместе с его содержимым и результатом, как в [журнале операций](18-ledger.md).

Здесь один цикл обрабатывает строки последовательно. В сервисе два рабочих потока могут прочитать версию 7 одновременно. Проверку версии и запись нового состояния нужно выполнить одной операцией в хранилище. Для упражнения с [SQLite](21-sqlite.md) добавь в условие `UPDATE` номер карточки и ожидаемую версию, увеличь версию в том же запросе и проверь число изменённых строк. Если оно равно нулю, возможны как минимум две причины. Карточка могла измениться или исчезнуть.

[Глава 50](50-json-fields.md) · [Оглавление](README.md) · [Справочник](../docs/reference.ru.md#необязательные-поля)
