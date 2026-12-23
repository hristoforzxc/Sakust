# 34. Потоковый CSV: как сохранить `007` и перевод строки внутри поля

В магазине касса `007` и касса `7` принадлежат разным отделам. Вчера обе прислали выгрузку. После импорта в таблице осталась одна касса: программа прочитала номер как целое число. Вдобавок комментарий кассира занял две строки, и сообщение об ошибке теперь указывает на соседнюю запись.

Сделай два отчёта. В первом сложи суммы по точному имени группы. Во втором перенеси данные в JSON Lines и выбери номера касс. Для проверки испорти последнюю запись, а затем увеличь число операций в 25 раз и измерь расход памяти.

Понадобятся [синтаксис CSV](09-csv.md), [срезы и память](12-memory.md), [файловые операции](26-files.md) и [команда обработки каталога](33-directories.md). Выполняй команды из корня проекта, в офлайн-комплекте это `src`. Используй свободную папку `build/lesson34`.

## 1. Где заканчивается запись

Пусть файл на экране выглядит так:

```csv
id,note,amount
007,"shelf 1
row 2",1.00
008,null,
```

Здесь четыре физические строки и три записи с заголовком. Вторая запись содержит три поля. Внутри `note` лежит настоящий перевод строки. В последней записи запятая после `null` создаёт пустое третье поле. Если убрать запятую, полей останется два. Это разные данные.

Для опыта запишем точные байты: между `1` и `row` должны стоять CR и LF. Так ты увидишь, если при чтении один из них исчезнет. На Windows в PowerShell:

```powershell
$dir = 'build/lesson34'
New-Item -ItemType Directory -Path "$dir/incoming" | Out-Null
$csv = @('id,note,amount','007,"shelf 1','row 2",1.00','008,null,') -join "`r`n"
[IO.File]::WriteAllText("$pwd/$dir/shop.csv", $csv + "`r`n", [Text.Encoding]::ASCII)
```

В Bash:

```bash
dir=build/lesson34
mkdir -p "$dir/incoming"
printf '%s\r\n' 'id,note,amount' '007,"shelf 1' 'row 2",1.00' '008,null,' > "$dir/shop.csv"
```

### Упражнение. Разбери одно поле с переносом

Когда границы записи уже известны, можно вызвать `std.csv.read_record`. Входом служит тело записи без завершающих CR и LF. Сохрани программу как `build/lesson34/one.sak`.

```sakust
import std.csv;
import std.json;

func main() {
    var fields: Array<String> = [];
    let body = "007,\"shelf 1\r\nrow 2\",1.00";
    let parsed = std.csv.read_record(body, fields);
    assert(parsed.ok && parsed.next == len(body), "incomplete record");
    for field in fields { print(std.json.quote(field)); }
    let extra = std.csv.read_record(body + "\n008,null,", fields);
    assert(!extra.ok && extra.next == len(body), "accepted two records");
    print(len(fields));
}
```

```text
"007"
"shelf 1\r\nrow 2"
"1.00"
0
```

```bash
python -m sakust run build/lesson34/one.sak
```

Функция `std.json.quote` показывает невидимые символы. В самом поле между `1` и `row` два байта, в напечатанном представлении `\r\n` их четыре. `extra.next` указывает на первый запрещённый байт, LF вне кавычек. После ошибки массив полей пуст, поэтому предыдущую запись нельзя случайно принять за новую.

**Проверь границу.** Как отличить пустую запись от конца файла? `read_record("", fields)` разбирает явно переданное тело и создаёт одно пустое поле. В пустом файле нет ни одной записи. Для файла длиной один байт `0A` получишь пустую запись, затем конец ввода. В следующем упражнении различие показывает `done`.

## 2. Прочитай файл, не загружая его целиком

**Задача.** Проверь названия трёх столбцов. Каждая следующая запись должна содержать три поля. Выводи количество записей данных только после успешного чтения и закрытия файла. При отказе укажи номер записи с учётом заголовка.

**Решение.** Сохрани как `build/lesson34/check.sak`. У файла и CSV есть разные владельцы состояния. `std.fs.open` открывает файл. `std.csv_stream.from_file` использует уже открытый файл и ведёт счёт записей. Закрывает файл та функция, которая его открыла.

<!-- case: {"csv_file":"id,note,amount\r\n007,\"shelf 1\r\nrow 2\",1.00\r\n008,null,\r\n"} -->
```sakust
import std.csv_stream;
import std.fs;
import std.result;

func count_rows(input: std.csv_stream.Reader) -> std.result.Result<Int, String> {
    var fields: Array<String> = [];
    var r = std.csv_stream.next(input, fields, 65536);
    while !r.done {
        if !r.ok { return ::Err("record " + str(r.record) + ": " + r.error); }
        if len(fields) != 3 {
            return ::Err("record " + str(r.record) + ": expected 3 fields, got " + str(len(fields)));
        }
        if r.record == 1 && (fields[0] != "id" || fields[1] != "note" || fields[2] != "amount") {
            return ::Err("wrong column names");
        }
        r = std.csv_stream.next(input, fields, 65536);
    }
    if r.record == 0 { return ::Err("missing header"); }
    return ::Ok(r.record - 1);
}

func main() -> Int {
    if arg_count() != 1 { eprint("usage: check FILE"); return 2; }
    let opened = std.fs.open(arg_at(0));
    if !opened.ok { eprint(opened.error); return 1; }
    let result = count_rows(std.csv_stream.from_file(opened.value));
    let closed = std.fs.close(opened.value);
    match result {
        Err(reason) { eprint(reason); return 1; }
        Ok(n) {
            if !closed.ok { eprint(closed.error); return 1; }
            print(n);
            return 0;
        }
    }
}
```

```text
2
```

```bash
python -m sakust run build/lesson34/check.sak -- build/lesson34/shop.csv
```

Проследи за четырьмя вызовами `next`:

| Вызов | `ok` | `done` | `record` | Содержимое `fields` |
|---:|---|---|---:|---|
| 1 | true | false | 1 | Заголовок из трёх имён |
| 2 | true | false | 2 | `007`, многострочный комментарий и `1.00` |
| 3 | true | false | 3 | `008`, строка `null` и пустая строка |
| 4 | true | true | 3 | Пустой массив |

При ошибке `ok == false`, `done == false`, `record` показывает номер неудачной записи. Читатель запоминает ошибку. Если превысить лимит посреди поля, следующая физическая строка может всё ещё принадлежать тому же полю. Поэтому повторный вызов вернёт тот же отказ. Для исправленного файла открой новый читатель. Копия `let other = input;` разделяет с `input` счётчик и последний результат.

В [нативной части](../sakust/runtime/csv_stream.h) распознаются четыре состояния: начало поля, обычный текст, текст внутри кавычек и позиция сразу после кавычки. Внутри поля пара `""` обозначает одну кавычку. Если сразу после закрывающей кавычки встретилась запятая, начинается следующее поле. Если встретился CR или LF, запись завершена. После CR читатель проверяет возможный LF при следующем чтении. Так процесс, который передал только CR и ждёт ответа, может сразу получить ответ. [Разбор полей](../sakust/std/csv.sak) проверяет синтаксис уже найденной записи.

## 3. Сохрани идентификаторы и проверь отказ

Универсальный [csv_to_jsonl](../examples/csv_to_jsonl.sak) берёт названия из заголовка. Он принимает любой порядок уникальных непустых имён. У учебного `check.sak` есть дополнительное требование: ровно `id,note,amount` в указанном порядке. Для выгрузки одного известного поставщика это позволяет заметить переименование колонки до импорта.

Выполни в PowerShell или Bash. В Git Bash на Windows перед вызовом `merge.exe` задай `export MSYS2_ARG_CONV_EXCL='/id'`, чтобы оболочка сохранила JSON Pointer.

```bash
python -m sakust build examples/csv_to_jsonl.sak -o build/lesson34/convert.exe
python -m sakust build examples/jsonl_dir.sak -o build/lesson34/merge.exe
./build/lesson34/convert.exe build/lesson34/shop.csv build/lesson34/incoming/shop.jsonl
```

При успехе команда завершится с кодом 0. Открой `incoming/shop.jsonl`:

```jsonl
{"id":"007","note":"shelf 1\r\nrow 2","amount":"1.00"}
{"id":"008","note":"null","amount":""}
```

`"null"`, `""` и отсутствие свойства имеют разный смысл. Пустая сумма может означать «кассир ещё не ввёл стоимость». Превращать её в ноль можно только по согласованному правилу. Числовой тип нужен там, где предстоит арифметика. Для копирования документа сохраняем точный текст каждого поля.

**Опыт с повреждением.** Сохрани копию за пределами `incoming`. Добавь запись `009,one`, в которой нет второй запятой. Выполни по одной команде. PowerShell:

```powershell
Copy-Item "$dir/incoming/shop.jsonl" "$dir/before.jsonl"
Add-Content "$dir/shop.csv" '009,one' -Encoding ascii
./build/lesson34/convert.exe "$dir/shop.csv" "$dir/incoming/shop.jsonl"
$LASTEXITCODE
fc.exe /b .\build\lesson34\before.jsonl .\build\lesson34\incoming\shop.jsonl
$LASTEXITCODE
```

Bash:

```bash
cp "$dir/incoming/shop.jsonl" "$dir/before.jsonl"
printf '009,one\r\n' >> "$dir/shop.csv"
./build/lesson34/convert.exe "$dir/shop.csv" "$dir/incoming/shop.jsonl"
echo $?
cmp "$dir/before.jsonl" "$dir/incoming/shop.jsonl"
echo $?
```

Ожидаемые коды: `1` у конвертера, `0` у сравнения. Диагностика:

```text
record 4: expected 3 fields, got 2
```

Физически это пятая строка. Четвёртая запись провалила проверку, когда две строки JSON уже попали во временный файл. `defer` удаляет его при выходе. Пока данные исправляют, проверь, какие номера видит потребитель старой версии:

```bash
./build/lesson34/merge.exe build/lesson34/incoming build/lesson34/ids.ndjson /id
```

Открой `build/lesson34/ids.ndjson`:

```jsonl
"007"
"008"
```

В рабочем процессе запускай следующий этап только при коде `0` у конвертера. Старый файл остаётся правильной копией прошлой выгрузки. Его наличие ничего не говорит о дате обновления. Чтобы завершить опыт, верни вторую запятую в `009,one,`, сохрани CSV и повтори проверку, преобразование и выборку. Должны добавиться строка `"009"` и третья запись данных.

### Почему у конвертера два лимита

`csv_to_jsonl` принимает запись до 65 536 байт и проверяет размер полученного JSON перед добавлением LF. В эти же 65 536 байт должна поместиться строка, которую читает `jsonl_dir`.

**Задача.** Название единственной колонки `x`. В значении только обратные косые черты. Сколько их можно записать, чтобы объект ещё прошёл обе проверки?

**Решение.** Пустой объект с этим полем `{"x":""}` занимает восемь байт. На каждую косую черту потребуется два байта: JSON экранирует её второй чертой. Остаётся `(65536 − 8) / 2 = 32764`. Добавь к такому значению одну букву `a`. Вход всё ещё короче лимита. Готовый объект займёт 65 537 байт. Получишь `record 2: JSON line exceeds byte limit`, старая версия сохранится. Это проверяет `test_convert_checks_encoded_json_size_before_publishing` в [тестах](../tests/test_csv_stream.py).

## 4. Сложи суммы по группам и измерь память

**Задача.** Заголовок теперь `group,amount`. Суммы заданы целым числом копеек. Сохрани порядок первого появления групп. Распечатай результат после проверки всех записей. Вывод не должен меняться от размера пробелов вокруг числа. Внутри имени пробелы значимы.

**Решение для stdin.** Сохрани как `build/lesson34/totals.sak`. Сложение двух `Int` может переполниться. У Sakust это ошибка исполнения с кодом `70`. При неверной десятичной записи `try_parse_int` позволяет вернуть код `1` вместе с номером записи.

<!-- case: {"stdin":"group,amount\r\n\"east,1\", 120 \r\nwest,0\n\"east,1\",-35\n"} -->
```sakust
import std.csv;
import std.csv_stream;

func main() -> Int {
    let input = std.csv_stream.stdin();
    var row: Array<String> = [];
    var sums: Map<String, Int> = {};
    while true {
        let r = std.csv_stream.next(input, row, 16777216);
        if !r.ok { eprint("record " + str(r.record) + ": " + r.error); return 1; }
        if r.done {
            if r.record == 0 { eprint("missing header"); return 1; }
            break;
        }
        if len(row) != 2 { eprint("record " + str(r.record) + ": expected two fields"); return 1; }
        if r.record == 1 {
            if row[0] != "group" || row[1] != "amount" { eprint("wrong header"); return 1; }
            continue;
        }
        let n = try_parse_int(trim(row[1]));
        if !n.ok { eprint("record " + str(r.record) + ": " + n.error); return 1; }
        let key = row[0];
        if has(sums, key) { sums[key] = sums[key] + n.value; }
        else { sums[copy_text(key)] = n.value; }
    }
    print("group,amount");
    for name, total in sums { print(std.csv.row([name, str(total)])); }
    return 0;
}
```

```text
group,amount
"east,1",85
west,0
```

```powershell
@('group,amount','"east,1", 120 ','west,0','"east,1",-35') | python -m sakust run build/lesson34/totals.sak
```

```bash
printf '%s\n' 'group,amount' '"east,1", 120 ' 'west,0' '"east,1",-35' | python -m sakust run build/lesson34/totals.sak
```

`row[0]` часто ссылается на байты исходной записи. Допустим, имя `g0` занимает два байта, затем идёт запятая, 65 536 пробелов и цифра `1`. Если положить в словарь срез `g0`, сборщик мусора сохранит весь буфер, пока живёт ключ. Для 64 таких имён одни пробелы займут 4 МиБ. `copy_text` создаёт отдельное хранилище для ключа. При повторной встрече обновляется только сумма. Копировать ключ ещё раз незачем.

Запусти измерение [готовой команды](../examples/csv_totals.sak):

```bash
python benchmarks/csv_memory.py
```

Скрипт собирает команду с [измерителем](../tests/heap_meter.h) и подаёт 64 длинные записи с разными именами. Затем добавляет 20 000 или 500 000 повторов `g0,2`. В первом опыте итог `g0` равен 40 001, во втором 1 000 001. Скрипт сверяет все 64 суммы и порядок вывода. `normal` использует обычное расписание сборки мусора. `stress` запускает её на каждой безопасной точке. Подробные [результаты](../docs/comparison.ru.md#потоковый-csv) зависят от платформы.

**Контрольная работа.** В конце измерения скрипт подаёт 8 193 разных имени. Объясни, почему здесь ожидается сообщение `out of memory` у `csv_totals` и код `0` у `csv_totals_db`. Какие данные стоит перенести на диск, если нужно отчитаться по десяткам миллионов касс?

**Разбор.** Чтение по одной записи освобождает обработанный текст. Словарь продолжает расти с числом групп и суммарной длиной их имён. Понадобятся ещё массив полей и место для самой широкой записи. Когда словарь перестанет помещаться в памяти, можно вынести ключи, суммы и порядковые номера первого появления в SQLite. Вывод упорядочи по первому номеру. Заранее выбери правило переполнения суммы и проверь его на `9223372036854775807 + 1`: переход SQLite к вещественному числу изменит результат. Перенос такого отчёта на диск требует отдельной проверки.

```bash
python tools/check_course.py --chapter 34
python -m unittest discover -s tests -p test_csv_stream.py -v
```

Первая команда запускает три решения и передаёт результат конвертера в `jsonl_dir` после ошибки. Вторая дополнительно сверяет поля с Python, проверяет границы, сохранность предыдущей версии и работу при бюджете выделений 2 МиБ.

[Глава 33](33-directories.md) · [Оглавление](README.md) · [Справочник](../docs/reference.ru.md#stdcsv_stream) · [Далее: временная база SQLite](35-csv-sqlite.md)
