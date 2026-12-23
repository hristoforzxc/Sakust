# 33. Один отчёт из нескольких выгрузок

Два магазина прислали файлы `2.jsonl` и `10.jsonl`. В каждой строке лежит показание датчика. Аналитику нужен один файл со значениями в согласованном порядке. Он открывает вчерашний отчёт, пока ты готовишь новый. Если в конце второй выгрузки пропало поле `value`, вчерашние данные должны остаться доступны.

Сначала составь список входов и объясни их порядок. Потом проверь показания, собери отчёт и испорти последнюю строку. Научись отличать три разных случая: магазин не прислал файл, прислал пустой файл или передал запись `{"value":null}`. В конце обоснуй, достаточно ли этих проверок для ежедневной выгрузки.

Команды запускай из корня проекта. Понадобятся [потоковое чтение](26-files.md), [разбор вариантов](29-enums.md) и [передача ошибок через `?`](32-propagation.md). В примере один процесс пишет отчёт, а входные файлы никто не меняет во время запуска. Для опыта возьми новый каталог `build/lesson33`.

## 1. Подготовь четыре записи каталога

Сделай два обычных файла, один подкаталог с обманчивым расширением и текстовую заметку. В первый файл, `10.jsonl`, запиши:

```jsonl
{"sensor":"A","value":1.00}
{"sensor":"B","value":null}
```

В `2.jsonl` будет одна строка:

```jsonl
{"sensor":"C","value":-2}
```

В PowerShell эти команды создают весь набор. Здесь все символы входа входят в ASCII. Указание `-Encoding ascii` позволяет избежать метки BOM и различий между версиями PowerShell. Для кириллицы используй UTF-8 без BOM.

```powershell
$dir = 'build/lesson33/inbox'
New-Item -ItemType Directory -Path "$dir/archive.jsonl" | Out-Null
Set-Content "$dir/2.jsonl" '{"sensor":"C","value":-2}' -Encoding ascii
Set-Content "$dir/10.jsonl" @('{"sensor":"A","value":1.00}', '{"sensor":"B","value":null}') -Encoding ascii
Set-Content "$dir/note.txt" 'ignore' -Encoding ascii
```

В Bash:

```bash
dir=build/lesson33/inbox
mkdir -p "$dir/archive.jsonl"
printf '%s\n' '{"sensor":"C","value":-2}' > "$dir/2.jsonl"
printf '%s\n' '{"sensor":"A","value":1.00}' '{"sensor":"B","value":null}' > "$dir/10.jsonl"
printf '%s\n' ignore > "$dir/note.txt"
```

Создали `2.jsonl` раньше, чем `10.jsonl`. Что прочитаем первым, если сравнивать имена по байтам UTF-8? А если договориться, что часть перед точкой обозначает целое число?

## 2. Проверь тип каждой записи

Сохрани программу как `build/lesson33/list.sak`. Передай путь к каталогу первым аргументом. Пока не создавай там отчёт: лимит в этом упражнении ровно четыре записи.

<!-- case: {"directory":"list"} -->
```sakust
import std.dir;
import std.json;

func label(kind: std.dir.Kind) -> String {
    match kind {
        File { return "file"; }
        Directory { return "dir"; }
        Link { return "link"; }
        Other { return "other"; }
    }
}

func main() -> Int {
    if arg_count() != 1 { eprint("usage: list DIRECTORY"); return 2; }
    let batch = std.dir.list(arg_at(0), 4);
    if !batch.ok { eprint(batch.error); return 1; }
    for entry in batch.entries {
        print(label(entry.kind) + " " + std.json.quote(entry.name));
    }
    return 0;
}
```

```text
file "10.jsonl"
file "2.jsonl"
dir "archive.jsonl"
file "note.txt"
```

```bash
python -m sakust run build/lesson33/list.sak -- build/lesson33/inbox
```

В имени `10.jsonl` первый байт равен 49, в `2.jsonl` он равен 50. Этого достаточно для решения. Для числового порядка договорись с поставщиком о фиксированной ширине: `02.jsonl`, `10.jsonl`. Если номер может вырасти до сотни, сразу выбери хотя бы три цифры. При произвольной длине потребуется разобрать номер и отдельно определить, что делать с `02` и `2`.

`entry.name` содержит одно имя. `std.json.quote` добавляет кавычки и экранирует перевод строки. На Linux в имени файла может встретиться настоящий LF. Так один файл займёт одну строку журнала диагностики. Для открытия передавай исходное имя через `std.dir.child`, без кавычек.

**Опыт с лимитом.** Поменяй `4` на `3` и повтори запуск. Получишь код `1`, пустой stdout и `directory entry limit exceeded` в stderr. Лимит учитывает `note.txt` и `archive.jsonl` до фильтрации. Если бы функция вернула три произвольных имени, сортировка такого обрезанного списка уже не вернула бы потерянную запись. При ошибке `entries` пуст. Пустой каталог при лимите `0` даст такой же размер массива, но `ok` будет `true`.

Верни `4`. После публикации отчёта внутри `inbox` записей станет пять, и этот вариант программы снова откажет. Для следующего упражнения возьмём больший лимит.

## 3. Отличи отсутствующее поле от `null`

**Задание.** Выведи число обработанных строк. При первой ошибке покажи имя и номер строки внутри файла. Если ошибка возникла после двух хороших строк, в stdout не должно попасть число `2`. Для входа подходят обычные файлы с точным окончанием `.jsonl`, в том числе `.part.jsonl`. Достаточно одного уровня каталога. Считай явное `null` показанием, которое датчик не смог измерить. Отсутствие `value` считай ошибкой формата.

**Решение.** Сохрани в `build/lesson33/check.sak`. Функция `rows` владеет одним открытым файлом. `check` суммирует результаты и передаёт первую ошибку наружу. Только `main` решает, что печатать.

<!-- case: {"directory":"validate"} -->
```sakust
import std.dir;
import std.fs;
import std.json;
import std.result;
import std.utf8;

func rows(folder: String, entry: std.dir.Entry) -> std.result.Result<Int, String> {
    let source = std.dir.child(folder, entry);
    let prefix = std.json.quote(entry.name) + ": ";
    let input = std.fs.open(source);
    if !input.ok { return ::Err(prefix + input.error); }
    defer std.fs.close(input.value);
    var n = 0;
    while true {
        let line = std.fs.line(input.value, 65536);
        let where = prefix + "line " + str(n + 1) + ": ";
        if !line.ok { return ::Err(where + line.error); }
        if line.done { break; }
        n = n + 1;
        let doc = std.json.parse(line.value);
        if !doc.ok { return ::Err(where + doc.error); }
        let field = std.json.get(doc.value, "value");
        if !field.ok { return ::Err(where + "missing value"); }
    }
    return ::Ok(n);
}

func check(folder: String) -> std.result.Result<Int, String> {
    let batch = std.dir.list(folder, 65536);
    if !batch.ok { return ::Err(batch.error); }
    var files = 0;
    var total = 0;
    for entry in batch.entries {
        if !std.dir.is_file(entry) { continue; }
        if !std.utf8.ends_with(entry.name, ".jsonl") { continue; }
        files = files + 1;
        total = total + rows(folder, entry)?;
    }
    if files == 0 { return ::Err("no .jsonl files"); }
    return ::Ok(total);
}

func main() -> Int {
    if arg_count() != 1 { eprint("usage: check DIRECTORY"); return 2; }
    match check(arg_at(0)) {
        Ok(n) { print(n); return 0; }
        Err(reason) { eprint(reason); return 1; }
    }
}
```

```text
3
```

```bash
python -m sakust run build/lesson33/check.sak -- build/lesson33/inbox
```

Проследи за второй строкой `10.jsonl`. `get` нашёл ключ, поэтому `field.ok == true`. Выражение `std.json.kind(field.value)` вернуло бы `"null"`. Для `{}` `get` вернул бы ошибку. Здесь проверяем только наличие, поэтому строка `{"value":"нет связи"}` тоже пройдёт. Если потребитель принимает только число или `null`, добавь проверку типа после `field.ok`.

`defer` в учебном счётчике закрывает файл на каждом пути выхода, но оставляет без проверки результат закрытия. При подготовке отчёта используем [append_file](../examples/jsonl_file.sak): она проверяет и последнюю операцию чтения, и `close`. При двух ошибках сообщает первую.

**Зачем отдельная функция для суффикса.** Строка `🐈xxx` занимает семь байт. У `.jsonl` их шесть. Вычисление `slice(name, 1, 7)` попадает внутрь четырёхбайтного символа и прерывает программу. [ends_with](../sakust/std/utf8.sak) сравнивает срез `Bytes` и возвращает `false`. При отрицательной начальной позиции правую часть `&&` вообще не вычисляем.

## 4. Опубликуй результат один раз

Собери [jsonl_dir](../examples/jsonl_dir.sak). При копировании исходников оставь рядом [jsonl_file.sak](../examples/jsonl_file.sak), откуда импортируется `append_file`. В собранной программе уже есть обе функции. Запускать второй процесс для каждого файла не нужно.

В **Git Bash на Windows** перед запуском выполни `export MSYS2_ARG_CONV_EXCL='/value'` в этом же окне. Иначе оболочка может заменить указатель `/value` путём к файлу внутри установки Git. Признак этой ошибки: `pointer byte 0: expected '/' in pointer`. В PowerShell и Bash на Linux переменная не нужна.

```bash
python -m sakust build examples/jsonl_dir.sak -o build/lesson33/merge.exe
./build/lesson33/merge.exe build/lesson33/inbox build/lesson33/inbox/values.ndjson /value
```

Открой `build/lesson33/inbox/values.ndjson` в редакторе. В терминале при успехе тишина, код выхода `0`. После каждой строки файла стоит LF:

```jsonl
1.00
null
-2
```

Число `1.00` сохранило две цифры после точки. JSON-парсер оставляет исходную запись числа. При преобразовании в `Float` и обратной печати такая точность оформления могла бы потеряться. Если опустить `/value`, результатом станут целые документы без необязательных пробелов. Для поля с именем `a/b` нужен указатель `/a~1b`.

Повтори команду. Список теперь содержит и `values.ndjson`, но суффикс отличается. Выход снова состоит из трёх строк. Если разрешить `values.jsonl`, при следующем запуске программа прочитает собственный отчёт. Без указателя число строк начнёт расти. С `/value` первый же скаляр `1.00` вызовет ошибку поиска поля. Поэтому команда требует суффикс `.ndjson` даже для пути вне входного каталога.

Порядок действий в [publish](../examples/jsonl_dir.sak):

1. Получить полный список, затем создать один временный файл рядом с отчётом. Временного имени ещё нет в списке.
2. Для каждого подходящего имени открыть файл, разобрать строки, записать результат во временный файл и закрыть вход. Нумерация строк начинается заново для каждого файла.
3. При ошибке вернуть её вызывающему коду. `defer` вызовет `discard` при выходе из `publish`. Старый отчёт по-прежнему лежит по прежнему пути.
4. После последнего файла вызвать `commit`. Операция потребляет `Writer`, поэтому последующий отложенный `discard` уже не может удалить готовый отчёт. Условия замены и последствия аварии разбираются в [главе 26](26-files.md).

## 5. Воспроизведи отказ после записи трёх значений

Сохрани копию за пределами `inbox`. Добавь строку `{}` в конец `2.jsonl`. Выполни команды по одной. Код выхода проверяй сразу после запуска программы.

PowerShell:

```powershell
$dir = 'build/lesson33/inbox'
Copy-Item "$dir/values.ndjson" build/lesson33/before.ndjson
Add-Content "$dir/2.jsonl" '{}' -Encoding ascii
./build/lesson33/merge.exe $dir "$dir/values.ndjson" /value
$LASTEXITCODE
fc.exe /b .\build\lesson33\before.ndjson .\build\lesson33\inbox\values.ndjson
$LASTEXITCODE
Set-Content "$dir/2.jsonl" '{"sensor":"C","value":-2}' -Encoding ascii
./build/lesson33/merge.exe $dir "$dir/values.ndjson" /value
$LASTEXITCODE
```

Bash:

```bash
dir=build/lesson33/inbox
cp "$dir/values.ndjson" build/lesson33/before.ndjson
printf '%s\n' '{}' >> "$dir/2.jsonl"
./build/lesson33/merge.exe "$dir" "$dir/values.ndjson" /value
echo $?
cmp build/lesson33/before.ndjson "$dir/values.ndjson"
echo $?
printf '%s\n' '{"sensor":"C","value":-2}' > "$dir/2.jsonl"
./build/lesson33/merge.exe "$dir" "$dir/values.ndjson" /value
echo $?
```

Ожидаемые коды: `1`, `0`, `0`. При первом запуске в stderr попадёт:

```text
"2.jsonl": line 2: pointer byte 1: pointer target not found
```

`line 2` относится к файлу `2.jsonl`. По всей партии это четвёртая строка. `pointer byte 1` указывает на `v` в `/value`. Смещение внутри указателя начинается с нуля. По нему нельзя искать ошибку в тексте `{}`: сам JSON корректен. Для сравнения замени `{}` на `{` и проверь, что теперь диагностика начинается с `JSON byte` после номера строки.

## 6. Реши, можно ли отдавать отчёт

| Вход | Код | Что останется по пути отчёта |
|---|---:|---|
| Нет обычных файлов `.jsonl` | 1 | Прошлый файл либо ничего, если его не было |
| Есть только пустые `.jsonl` | 0 | Файл длиной ноль байт |
| Единственная запись `{"value":null}`, указатель `/value` | 0 | Пять байт: `null` и LF |
| Пустая строка внутри файла | 1 | Старая версия |
| Путь результата оканчивается на `.jsonl` | 2 | Старая версия, входы не открывались |

**Задача.** Потеряли `2.jsonl`, зато в `10.jsonl` по ошибке дважды повторили строку с датчиком B. В отчёте три строки. Можно ли считать выгрузку полной?

**Решение.** Нет. Проверь отдельно состав файлов и состав записей. Если ожидаешь два магазина, зафиксируй их номера и номер выгрузки до запуска. Сверь список с ожидаемым набором. Если один магазин передаёт данные нескольких датчиков, сверь уникальные пары «магазин, датчик» с расписанием. Суммарное число строк пропажу C не выдаст.

**Задача.** Оператор копирует новую выгрузку поверх старой во время чтения. Хватит ли сортировки и одной замены результата?

**Решение.** Нет. `list` сохраняет имена и типы. К моменту `open` по тому же пути может оказаться другой файл, ссылка или канал. Даже без замены имени можно успеть прочитать файл, который ещё дописывают. Попроси поставщика готовить каждую партию в отдельной папке, закрывать все файлы и только потом передавать её читателю. Исключи запись в эту папку до окончания обработки. Для отчёта в таком режиме выдели другой каталог. Не обрабатывай этим примером произвольно изменяемое дерево постороннего пользователя.

**Оцени память.** В памяти остаются имена и типы всех записей каталога. При чтении файла добавляются текущая строка, её JSON-дерево и строка для записи. Лимит 65 536 записей каталога и лимит 65 536 байт одной строки отвечают за разные расходы. В тесте две выгрузки содержат по 32 строки длиной 65 536 байт. Объём полезных данных 4 МиБ. Тест ограничивает выделения программы через `malloc`, `calloc` и `realloc` двумя МиБ. Это не лимит памяти всего процесса. Множество коротких элементов массива в одной строке потребует больше узлов, чем одна длинная строка JSON того же размера.

Проверь себя в чистом временном каталоге:

```bash
python tools/check_course.py --chapter 33
python -m unittest discover -s tests -p test_dir.py -v
```

Первая команда берёт обе выгрузки и ожидаемый отчёт из этой главы, проверяет повтор, отказ, неверный путь и исправление. Вторая дополнительно сравнивает 2 048 значений с реализацией на Python. Для проверки WebAssembly нужны Zig, Node.js и пакет `wasmtime` из [справочника](../docs/reference.ru.md#stddir).

[Глава 32](32-propagation.md) · [Оглавление](README.md) · [Тесты каталогов](../tests/test_dir.py) · [Далее: потоковый CSV](34-streaming-csv.md)
