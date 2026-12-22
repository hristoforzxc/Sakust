# 22. Как получить остаток по HTTP и не принять обрыв за ответ

Вчера на складе было 50 наборов. Сегодня твоя программа получила один байт `5`. Это правильная запись целого числа в JSON. Но если сервер обещал два байта, выводить остаток рано: второй байт мог быть нулём. В этой главе ты воспроизведёшь такой обрыв на своём компьютере.

Для [std.http](../sakust/std/http.sak) нужна нативная сборка. В Windows достаточно WinHTTP из Windows SDK. В Ubuntu выполни `sudo apt-get install libcurl4-openssl-dev`. Примеры не обращаются к внешним сайтам. Открой два терминала в корне репозитория. В первом запусти [учебный сервер](../tools/course_api.py):

```powershell
python tools/course_api.py
```

Сервер напечатает `http://127.0.0.1:8765`. Адрес `127.0.0.1` ведёт на этот же компьютер. Число после двоеточия выбирает порт. Если порт занят, запусти `python tools/course_api.py --port 0` и подставляй напечатанный адрес в команды. Остановить сервер можно сочетанием Ctrl+C.

Во втором терминале сохрани очередной блок `sakust` целиком в `lesson.sak` и выполняй его так:

```powershell
python -m sakust run lesson.sak -- http://127.0.0.1:8765
```

Первый аргумент после `--` попадёт в `arg_at(0)`. Проверить все решения одной командой можно через `python tools/check_course.py --chapter 22`. Скрипт сам выберет свободные порты.

## 1. Передай название товара целиком

Поставщик назвал набор `чай + кофе`. В запросе `/stock?item=...` вопросительный знак отделяет путь от параметров. Учебный сервер читает их как поля формы: `+` переводит в пробел, а `&` начинает следующее поле. Если передать название без подготовки, сервер будет искать другой товар.

Сначала предскажи результат для строки `a+b c`. Как отличить плюс от пробела? Какие части адреса нужно оставить как есть?

<!-- case: {"http":true} -->
```sakust
import std.url;

func main() {
    let part = std.url.encode_component("a+b c");
    print(part);
    let decoded = std.url.decode_component(part);
    assert(decoded.ok, decoded.error);
    print(decoded.value);
    let url = std.url.parse_http(arg_at(0) + "/stock?item=" + std.url.encode_component("чай + кофе"));
    assert(url.ok, url.error);
    print(url.target);
    print(std.url.decode_component("%FF").ok);
}
```

```text
a%2Bb%20c
a+b c
/stock?item=%D1%87%D0%B0%D0%B9%20%2B%20%D0%BA%D0%BE%D1%84%D0%B5
false
```

`%2B` обозначает байт 43, `%20` обозначает 32. У `ч` два байта UTF-8, поэтому ты видишь `%D1%87`. Запись `%FF` содержит допустимые шестнадцатеричные цифры, но байт `FF` не может входить в UTF-8. `decode_component` проверяет и синтаксис, и получившийся текст. Сам по себе `+` эта функция не меняет. Правило про пробел принадлежит формату формы на сервере.

Передавай в `encode_component` исходное значение ровно один раз. Если передать уже готовое `%2B`, получишь `%252B`. Если закодировать весь адрес, потеряешь разделители `://`, `?` и `=`.

## 2. Прочитай остаток и проверь его тип

Договоримся с поставщиком: `GET /stock?item=...` возвращает статус `200`, название товара и неотрицательное целое количество единиц. Вызов `get` ждёт завершения обмена. Вторым аргументом ограничим тело ответа до 4096 байт, третьим зададим ожидание в миллисекундах. Возьми неизвестный товар и повтори опыт после первого успешного запуска.

<!-- case: {"http":true} -->
```sakust
import std.http;
import std.json;
import std.url;

func main() -> Int {
    let item = "чай + кофе";
    let url = arg_at(0) + "/stock?item=" + std.url.encode_component(item);
    let r = std.http.get(url, 4096, 3000);
    if !r.ok { eprint(r.error); return 1; }
    if r.status != 200 { eprint("HTTP " + str(r.status)); return 1; }
    let text = try_decode_utf8(r.body);
    if !text.ok { eprint(text.error); return 1; }
    let doc = std.json.parse(text.value);
    if !doc.ok { eprint("JSON byte " + str(doc.offset) + ": " + doc.error); return 1; }
    let name = std.json.get(doc.value, "item");
    if !name.ok || std.json.kind(name.value) != "string" || std.json.text(name.value) != item {
        eprint("unexpected item");
        return 1;
    }
    let field = std.json.get(doc.value, "stock");
    if !field.ok || std.json.kind(field.value) != "number" {
        eprint("expected numeric stock");
        return 1;
    }
    let stock = try_parse_int(std.json.text(field.value));
    if !stock.ok || stock.value < 0 { eprint("invalid stock"); return 1; }
    print(item + ": " + str(stock.value));
    return 0;
}
```

```text
чай + кофе: 5
```

При замене названия на `вода` получишь `HTTP 404` в stderr, пустой stdout и код выхода 1. Ноль на складе и неизвестная позиция требуют разных решений: в первом случае можно заказать пополнение, во втором нужно проверить справочник.

Попробуй в копии сервера заменить `5` на `"5"`, `5.5`, `-1` и `0`. После каждой правки перезапускай сервер. Строку отклонит проверка `kind`, дробное число отклонит `try_parse_int`, отрицательное число нарушит условие задачи. Ноль пройдёт. Такой клиент также отклонит запись `5.0`: по договору поставщик передаёт целое число без дробной части и показателя степени.

## 3. Проверь отказ до разбора JSON

Сравни три случая. Попроси неизвестный товар. Повтори запрос с лимитом в один байт. Затем обратись к `/cut`: сервер объявит длину 2, отправит `5` и закроет соединение.

<!-- case: {"http":true} -->
```sakust
import std.http;

func inspect(r: std.http.Response) {
    print(str(r.ok) + " " + str(r.status) + " " + str(std.http.success(r)) + " " + str(len(r.body)));
    if !r.ok { assert(len(r.error) > 0, "missing diagnostic"); }
}

func main() {
    let base = arg_at(0);
    inspect(std.http.get(base + "/stock?item=water", 4096, 3000));
    inspect(std.http.get(base + "/stock?item=water", 1, 3000));
    inspect(std.http.get(base + "/cut", 4096, 3000));
}
```

```text
true 404 false 21
false 0 false 0
false 0 false 0
```

Столбцы: обмен завершён, код HTTP, статус в диапазоне 200–299, число принятых байтов в доступном теле. В первой строке ты получил все 21 байт `{"error":"not found"}`. Во второй ответ превысил лимит. В третьей передача оборвалась. Для двух последних случаев напечатай `r.error` через `eprint`: текст системной ошибки может отличаться между Windows и Linux. Код `0` выставляет клиент. Такого кода сервер не присылал.

Что произойдёт, если сервер не укажет длину и закончит сообщение закрытием соединения? Тогда одиночная `5` может быть полным телом. Клиент не узнает замысел отправителя по одному байту. В предыдущем решении дополнительную защиту даёт форма документа: число без полей `item` и `stock` не пройдёт проверку.

## 4. Отправь JSON с кавычками внутри строки

Поставщик хочет получить номер операции и название товара с кавычками. Сначала проверь, что сервер восстановит исходное название. Затем отправь незакрытый объект. Сервер `/echo` возвращает разобранный документ, ничего не записывая на склад.

<!-- case: {"http":true} -->
```sakust
import std.http;
import std.json;

func main() {
    let url = arg_at(0) + "/echo";
    let item = "чай \"Утро\"";
    let body = "{\"id\":\"s1\",\"item\":" + std.json.quote(item) + "}";
    let r = std.http.post_json(url, body, 4096, 3000);
    assert(r.ok, r.error);
    assert(r.status == 200, "unexpected status");
    let doc = std.json.parse(decode_utf8(r.body));
    assert(doc.ok, doc.error);
    let field = std.json.get(doc.value, "item");
    assert(field.ok, field.error);
    print(std.json.text(field.value));
    let broken = std.http.post_json(url, "{", 4096, 3000);
    assert(broken.ok, broken.error);
    print(broken.status);
    print(decode_utf8(broken.body));
}
```

```text
чай "Утро"
400
{"error":"invalid JSON"}
```

`std.json.quote` добавляет внешние кавычки и экранирует внутренние. `post_json` отправляет готовый текст в UTF-8 с `Content-Type: application/json`. Синтаксис проверил сервер. Для произвольных байтов используй `std.http.post(url, "application/octet-stream", data, 4096, 3000)`. Проверь на `/echo`: ожидай `415`, потому что этот обработчик принимает только JSON.

## 5. Проверь команду для конвейера

В [fetch_json.sak](../examples/fetch_json.sak) второй аргумент выбирает поддерево через JSON Pointer из [главы 10](10-json.md). Проверь, что в первом случае в трубу попадёт единственная строка `5`, а во втором не попадёт даже перевод строки:

```powershell
python -m sakust run examples/fetch_json.sak -- "http://127.0.0.1:8765/stock?item=%D1%87%D0%B0%D0%B9%20%2B%20%D0%BA%D0%BE%D1%84%D0%B5" /stock
python -m sakust run examples/fetch_json.sak -- http://127.0.0.1:8765/cut
python -m unittest discover -s tests -p test_http.py -v
```

У команды лимит тела 1 МиБ и ожидание 5000 мс. Если принять документ размером ровно 1 МиБ, памяти понадобится больше: парсер строит дерево и хранит значения. При загрузке большого файла выбери другой интерфейс с потоковым чтением. `std.http.get` выдаёт тело целиком.

**Задача для ревью.** В реальном сервисе `POST` списывает две единицы товара. Клиент отправил `s1`, ждал три секунды и получил ошибку. Можно ли показать старый остаток и повторить списание под номером `s2`?

**Разбор.** Сравни две истории. В первой запрос не дошёл. Во второй сервер зафиксировал `s1`, а ответ потерялся. Клиент увидит одинаковую ошибку. Новый номер во второй истории разрешит списать товар ещё раз. Если сервер хранит идентификатор и изменение в одной транзакции, как в [главе 21](21-sqlite.md), повтори те же данные с `s1` и запроси актуальный остаток. Если такой гарантии нет, оставь операцию в состоянии «исход неизвестен» до сверки с журналом. Уточни, сколько времени сервер помнит номера: после очистки истории прежний повтор может снова стать новой операцией.

[Далее: параллельная обработка](23-parallel.md) · [Справочник](../docs/reference.ru.md) · [Тесты обмена](../tests/test_http.py) · [Оглавление](README.md)
