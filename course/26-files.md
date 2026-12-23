# 26. Как обновить большой отчёт и не потерять вчерашний

Вчера бухгалтер получил два остатка: три пачки кофе и пять пачек чая. Сегодня в журнале 10 000 правильных строк и оборванная последняя. Если открыть вчерашний файл для записи с обнулением, бухгалтер увидит пустой отчёт или часть сегодняшней выгрузки. По условию задачи обе ситуации считаются ошибкой.

Сделаем две вещи. Сначала научимся читать файл, не загружая его целиком. Потом дадим читателям доступ к новому результату только после успешной обработки. Каждый пример создаёт учебные файлы в рабочем каталоге. Для проверки в изолированных папках выполни:

```powershell
python tools/check_course.py --chapter 26
```

## 1. Не спутай пустую запись с концом файла

**Задача.** Прочти записи с ограничением в четыре байта. Покажи пустую строку, сообщи о слишком длинной и продолжи со следующей. Последняя запись может завершиться без перевода строки.

```sakust
import std.fs;

func main() {
    write_text("records.txt", "ёж\r\n\n12345\rtea");
    let opened = std.fs.open("records.txt");
    assert(opened.ok, opened.error);
    defer std.fs.close(opened.value);
    var number = 0;
    while true {
        let row = std.fs.line(opened.value, 4);
        if row.ok && row.done { break; }
        number = number + 1;
        if !row.ok {
            assert(row.error == "line exceeds byte limit", row.error);
            print(str(number) + ": too long");
            continue;
        }
        print(str(number) + ": [" + row.value + "] " + str(len(row.value)));
    }
}
```

```text
1: [ёж] 4
2: [] 0
3: too long
4: [tea] 3
```

`ё` занимает два байта UTF-8, `ж` тоже два. Символы CR и LF после них заканчивают запись и в четыре байта не входят. Следующий LF заканчивает уже пустую строку. Если бы мы проверяли `len(row.value) == 0`, то потеряли бы всё, что идёт после неё.

При чтении `12345` программа доходит до пятого байта, понимает, что предел превышен, и пропускает остаток до разделителя. Следующий вызов читает `tea`. Ещё один, пятый вызов, возвращает `ok && done`. Для файла, который заканчивается на `tea\n`, результат такой же. После `tea\n\n` была бы ещё одна пустая запись.

Это упражнение намеренно разрешает пропустить одну ошибку формата. Для финансового отчёта пропуск изменил бы сумму. Там возвращай ошибку, как только увидишь `!row.ok`. Не делай безусловный `continue` на любой ошибке чтения: при неполадке диска можно зациклиться на той же позиции.

## 2. Перейди с заголовка на двоичное тело

Небольшой датчик выдаёт текстовый заголовок `pcm` и байты. Первый отсчёт содержит ноль. Если прочесть весь файл как `String`, проверка текста отвергнет NUL. Если поделить его по байту LF, разделитель внутри звука испортит сигнал.

```sakust
import std.fs;
import std.binary;

func main() {
    let payload = bytes_from([0, 255, 10, 13, 128]);
    write_bytes("capture.bin", encode_utf8("pcm\r\n") + payload);
    let f = std.fs.open("capture.bin");
    assert(f.ok, f.error);
    defer std.fs.close(f.value);
    let tag = std.fs.line(f.value, 3);
    assert(tag.ok && !tag.done && tag.value == "pcm", "expected pcm");
    var total = 0;
    while true {
        let part = std.fs.read(f.value, 2);
        assert(part.ok, part.error);
        if part.done { break; }
        print(std.binary.hex(part.value));
        total = total + len(part.value);
    }
    print(total);
}
```

```text
00ff
0a0d
80
5
```

`line` и `read` используют одну позицию. После CR читатель откладывает проверку следующего байта. Если это LF, он относится к окончанию заголовка. Иначе он станет первым байтом следующего чтения. Заголовок с одиночным CR и тело, которое начинается с LF, дали бы те же байты, что и CRLF. Для нового формата задай одно строгое окончание или явную длину заголовка.

Последняя порция содержит один байт. Сначала обработай его, затем дождись `done`. Для настоящего копирования выбирай порцию крупнее, например 32 768 байт. В [проверке копирования](../tests/test_fs.py) программа читает 8 388 613 байт, хотя счётчик в [heap_meter.h](../tests/heap_meter.h) отказывает в запросе, который увеличил бы учтённую живую память свыше 2 МиБ. Он учитывает вызовы выделения памяти из сгенерированного C. Внутренние буферы системной библиотеки, стек и страницы ОС в эту величину не входят.

## 3. Опубликуй результат только после последней проверки

**Задача.** Преврати список количеств в строки вида `номер:количество`. При отрицательном количестве оставь прежнюю версию. Не накапливай новый отчёт в массиве.

```sakust
import std.fs;

func convert(r: std.fs.Reader, w: std.fs.Writer) -> String {
    var i = 0;
    while true {
        let row = std.fs.line(r, 32);
        if !row.ok { return row.error; }
        if row.done { break; }
        i = i + 1;
        let n = try_parse_int(row.value);
        if !n.ok || n.value < 0 { return "bad quantity at " + str(i); }
        let written = std.fs.text(w, str(i) + ":" + str(n.value) + "\n");
        if !written.ok { return written.error; }
    }
    return "";
}

func publish(source: String, dest: String) -> String {
    let out = std.fs.stage(dest);
    if !out.ok { return out.error; }
    defer std.fs.discard(out.value);
    let input = std.fs.open(source);
    if !input.ok { return input.error; }
    let error = convert(input.value, out.value);
    let closed = std.fs.close(input.value);
    if error != "" { return error; }
    if !closed.ok { return closed.error; }
    return std.fs.commit(out.value).error;
}

func main() {
    write_text("report.txt", "yesterday\n");
    write_text("counts.txt", "3\n5\n-2");
    print(publish("counts.txt", "report.txt"));
    write_stdout(read_text("report.txt"));
    write_text("counts.txt", "3\n5\n0");
    let error = publish("counts.txt", "report.txt");
    assert(error == "", error);
    write_stdout(read_text("report.txt"));
}
```

```text
bad quantity at 3
yesterday
1:3
2:5
3:0
```

Проследи первый запуск по файлам:

| Момент | Что доступно по `report.txt` | Что успели передать для записи в черновик |
|---|---|---|
| `stage` создал отдельный файл в том же каталоге | `yesterday` | Пока ничего |
| `convert` обработал вторую строку | `yesterday` | `1:3` и `2:5` с переводами строк |
| `convert` вернул ошибку третьей строки | `yesterday` | Те же две строки, возможно ещё в буфере |
| `publish` закрыл вход и вернул ошибку | `yesterday` | `defer` вызвал `discard`, который закрыл и удалил черновик |

Во втором запуске `commit` проверяет запись, сбрасывает буфер, закрывает файл и только потом запрашивает замену. Ошибка записи может обнаружиться при сбросе буфера. Поэтому одного `written.ok` недостаточно. Вызов `commit` расходует дескриптор и при успехе, и при отказе. Последующий `discard` получает уже закрытый дескриптор и не удаляет новый отчёт. Результат этого вызова мы намеренно отбрасываем.

Вход закрываем явно. В Windows открытый файл может помешать замене, если пути входа и выхода совпадают. При `defer std.fs.close(input.value);` в том же блоке мы попытались бы выполнить `commit` раньше закрытия: вспомни порядок вычисления выражения `return` из [главы 25](25-defer.md).

**Если данные уже в памяти.** Для небольшого файла настроек используй `std.fs.replace_text(path, text)` или `std.fs.replace_bytes(path, bytes)`. Они возвращают `Status`. Поэтапный вариант нужен, когда записей много и последняя способна отменить публикацию всех предыдущих.

## 4. Повтори опыт с готовыми командами

`jsonl_get` из главы 23 печатает корректный префикс. Это подходит потребителю, который умеет остановиться и сохранить позицию. [jsonl_file](../examples/jsonl_file.sak) нужен потребителю, который открывает один файл и считает его целым отчётом. Запусти команды из корня репозитория.

```powershell
python -m sakust build examples/jsonl_file.sak -o build/jsonl_file.exe
.\build\jsonl_file.exe examples/metrics/records.jsonl build/values.jsonl /value
Get-Content build/values.jsonl
$before = (Get-FileHash build/values.jsonl).Hash
.\build\jsonl_file.exe examples/metrics/records.jsonl build/values.jsonl /missing
$LASTEXITCODE
(Get-FileHash build/values.jsonl).Hash -eq $before
```

После первого запуска в файле три числа: `13.25`, `-2`, `8.75`. Во втором случае путь `/missing` не найдётся уже в первой записи. Ищи `line 1: pointer` в stderr, затем `1` и `True` в консоли. Для ошибки в конце файла запусти тест ниже. Он подставляет после 10 000 правильных строк по очереди оборванный JSON, объект без ключа, байт `FF`, длинную и пустую запись. Каждый раз он сравнивает старый файл с заранее известными байтами.

```powershell
python -m unittest discover -s tests -p test_fs.py -k jsonl_file -v
```

Теперь проверь задачу из [главы 19](19-reliability.md) с настоящим складским журналом. В PowerShell:

```powershell
python -m sakust build examples/ledger -o build/ledger.exe
Get-Content examples/ledger/events.jsonl | .\build\ledger.exe --output build/stock.jsonl 3
$before = (Get-FileHash build/stock.jsonl).Hash
Get-Content examples/ledger/events.jsonl | .\build\ledger.exe --output build/stock.jsonl 2
$LASTEXITCODE
(Get-FileHash build/stock.jsonl).Hash -eq $before
Get-Content build/stock.jsonl
```

В Bash:

```bash
python3 -m sakust build examples/ledger -o build/ledger
build/ledger --output build/stock.jsonl 3 < examples/ledger/events.jsonl
cp build/stock.jsonl build/before.jsonl
build/ledger --output build/stock.jsonl 2 < examples/ledger/events.jsonl
echo "$?"
cmp build/before.jsonl build/stock.jsonl
cat build/stock.jsonl
```

Для первого запуска лимита на три уникальных номера хватает. Во втором третья запись превышает бюджет. Код выхода 1, `cmp` при совпадении молчит, строки кофе и чая сохраняются. `ledger` сначала накапливает словари и проверяет журнал, затем создаёт временный файл. Для него всё ещё нужна память на уникальные номера. В `jsonl_file` хватает памяти на текущую запись, её дерево и строку результата, потому что строки независимы.

## 5. Найди границу обещания

1. **Обрыв до замены.** В [тесте `abrupt_exit`](../tests/test_fs.py) C-адаптер вызывает `_Exit(42)` после 4096 записей. Старый отчёт остаётся доступным. В каталоге остаётся и незаконченный файл. Код `defer` не запускался. После перезапуска читай только согласованное имя отчёта. Для уборки черновиков сначала убедись, что их владелец остановлен.
2. **Ошибка записи.** В Linux тест `short_write` ограничивает размер файла 256 байтами и пытается записать 512 и 131 072 байта. Эти размеры позволяют встретить ошибку как при сбросе буфера, так и во время записи. В обоих случаях `commit` обязан вернуть отказ, старый путь должен вести к прежним байтам.
3. **Читатель уже открыл файл.** В Linux после успешной замены открытый дескриптор продолжает читать старую версию, новое открытие видит новую. В Windows читатель `std.fs.open` может помешать замене. Закрой его и повтори всю публикацию с новым `Writer`.
4. **Два автора.** Оба могут подготовить корректный файл в своём черновике. Последняя успешная замена выиграет, даже если её данные старее. Для строгого порядка назначь единственного писателя или веди поколения в транзакциях SQLite. Само переименование не проверяет номер поколения.

Здесь рассматриваем обычные файлы в стабильном каталоге на файловой системе с атомарной заменой имени. При замене создаётся новый объект со своими правами. Данные и запись каталога могут ещё находиться в кэше ОС. Успех `commit` не доказывает, что файл переживёт сбой питания.

**Контрольная задача.** Перед началом выгрузки сеть оборвалась, и на вход поступило ноль байт. Что увидит бухгалтер? Как отличить аварию от дня без продаж?

**Решение.** У `jsonl_file` и `ledger` пустой вход допустим. Оба опубликуют пустой файл. Из этих байтов причину не восстановить. Договорись с поставщиком о завершающей записи с номером выгрузки и ожидаемым числом строк. Считай строки до неё, сравни количество, проверь отсутствие лишних записей после неё и только тогда вызывай `commit`. В тестах раздели четыре случая: нет завершающей записи, подтверждённый ноль, несовпадение счётчика и лишняя запись. Один лишь счётчик не заметит подмену строки другой строкой.

[Справочник `std.fs`](../docs/reference.ru.md#stdfs) · [Все проверки файлов](../tests/test_fs.py) · [Далее: VS Code](27-editor.md) · [Оглавление](README.md)
