# 10. JSON: синтаксис, путь и смысл

В записи `{"item":"tea","delta":3}` объект связывает имена со значениями. В `{"delta":"3"}` цифра заключена в кавычки и значение уже строковое. Обе записи корректны по синтаксису. Условия склада выполняет только первая. Разделим этапы проверки.

```sakust
import std.json;

func main() {
    let doc = std.json.parse("{\"a/b\":[1.50,null],\"~1\":true}");
    assert(doc.ok, doc.error);
    let hit = std.json.pointer(doc.value, "/a~1b/0");
    assert(hit.ok, hit.error);
    print(std.json.kind(hit.value));
    print(std.json.text(hit.value));
    print(std.json.kind(std.json.pointer(doc.value, "/a~1b/1").value));
    print(std.json.get(doc.value, "other").ok);
    print(std.json.stringify(std.json.pointer(doc.value, "/~01").value));
}
```

```text
number
1.50
null
false
true
```

Пустой путь выбирает весь документ. `/` обращается к ключу с пустым именем. Внутри сегмента пути `~1` обозначает `/`, а `~0` обозначает `~`. В `/~01` сначала ищем `~1`, его нет, затем заменяем `~0`. Получаем буквальный ключ `~1`. Обратный порядок дал бы неверный `/`. Для массива `/0` допустим, `/00` отклоняется. Подробности в [RFC 6901](https://www.rfc-editor.org/rfc/rfc6901#section-4).

`null` существует: запрос успешен, `kind` равен `"null"`. У отсутствующего ключа `ok` ложен. `text` возвращает декодированную строку или запись скаляра. Для целого поддерева нужен `stringify`. Преобразование `1.50` во `Float` потеряет информацию о двух знаках после точки; считывай числовой текст, пока не определишь необходимый тип.

## Задача. Проверь поле delta

Принимай только целое в форме десятичного литерала JSON. По условию `1e0`, `1.0` и `"1"` не подходят, хотя человек может прочитать их как единицу. Для `0` выдай отдельную ошибку. Не печатай сырой текст внутри кавычек JSON: в нём самом могут находиться кавычки.

```sakust
import std.json;

func validate(s: String) -> String {
    let doc = std.json.parse(s);
    if !doc.ok { return "syntax"; }
    let field = std.json.get(doc.value, "delta");
    if !field.ok { return "missing"; }
    if std.json.kind(field.value) != "number" { return "type"; }
    let n = try_parse_int(std.json.text(field.value));
    if !n.ok { return "not Int"; }
    if n.value == 0 { return "zero"; }
    return "ok";
}

func main() {
    for s in ["{", "{}", "{\"delta\":\"1\"}", "{\"delta\":1e0}",
              "{\"delta\":0}", "{\"delta\":-3}"] {
        print(std.json.quote(validate(s)));
    }
}
```

```text
"syntax"
"missing"
"type"
"not Int"
"zero"
"ok"
```

Проверь `{"delta":1,"delta":2}`. Для воспроизводимого учёта нельзя зависеть от того, читает библиотека первое или последнее значение. `std.json` отклоняет повторные ключи, NUL, непарные суррогаты и вложенность свыше 64 контейнеров. Это ограничения данной реализации. [RFC 8259](https://www.rfc-editor.org/rfc/rfc8259#section-4) рекомендует уникальность имён, но встречаются парсеры с иным поведением.

Запусти `'{"a/b":[1.50]}' | python -m sakust run examples/json_get.sak -- /a~1b/0` в PowerShell. Ответ `1.50`. Для объекта из одной записи этого достаточно. Файл JSON Lines содержит по одному документу на строку. Применять к нему `parse(read_stdin())` нельзя: после первого объекта парсер увидит лишние данные.

[Далее: сортировка, поиск и очереди](11-algorithms.md)
