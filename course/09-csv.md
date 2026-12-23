# 09. CSV: граница записи проходит за закрывающей кавычкой

Поставщик прислал таблицу. В первой колонке бывает название `Чай, 100 г`. В заметке может быть перевод строки. Если применить `split` по запятой, одно название превратится в два поля. Если начать с `lines`, разорвётся заметка. Сначала разберём синтаксис CSV, затем проверим число колонок и типы.

```sakust
import std.csv;

func main() {
    let s = "item,note\r\n\"Чай, 100 г\",\"полка 1\nряд 2\"\r\n";
    let table = std.csv.parse(s);
    assert(table.ok, table.error);
    print(len(table.value));
    print(table.value[1][0]);
    print(replace(table.value[1][1], "\n", " / "));
    print(std.csv.row(["чай, 100 г", "он сказал \"да\""]));
}
```

```text
2
Чай, 100 г
полка 1 / ряд 2
"чай, 100 г","он сказал ""да"""
```

Обрати внимание на два уровня экранирования. В исходнике Sakust пишем `\"`, чтобы положить кавычку в строку. В самом CSV удвоенная кавычка внутри поля означает одну кавычку данных. `std.csv.row` выполняет второе преобразование, а `print` добавляет перевод строки.

## Запись за записью

`parse` держит массив всех строк таблицы. Для группировки удобнее `read_row`. Ему передают исходный текст, позицию **в байтах** и массив под поля. На каждом шаге он очищает переданный массив. Если запомнить его в другой переменной, к следующей итерации там уже окажутся другие значения.

## Задача. Проверь журнал и посчитай итог

В первой записи обязательны названия `group,amount`. Дальше ровно два поля, второе целочисленное. Для упражнения ограничим его диапазон от −1000 до 1000, а число записей данных до миллиона. Тогда модуль любой промежуточной суммы не превысит миллиарда. В PowerShell передай `@('group,amount', '"a,b",5', '"a,b",-2') | python -m sakust run lesson.sak`.

<!-- case: {"stdin":"group,amount\r\n\"a,b\",5\n\"a,b\",-2"} -->
```sakust
import std.csv;

func main() -> Int {
    let input = try_read_stdin();
    if !input.ok { eprint(input.error); return 1; }
    var fields: Array<String> = [];
    let head = std.csv.read_row(input.value, 0, fields);
    if !head.ok || len(fields) != 2 || fields[0] != "group" || fields[1] != "amount" {
        eprint("bad header"); return 1;
    }
    var pos = head.next;
    var count = 0;
    var total = 0;
    while pos < len(input.value) {
        let row = std.csv.read_row(input.value, pos, fields);
        if !row.ok || len(fields) != 2 { eprint("bad row at byte " + str(pos)); return 1; }
        let amount = try_parse_int(trim(fields[1]));
        if !amount.ok || amount.value < -1000 || amount.value > 1000 || count == 1000000 {
            eprint("out of contract at byte " + str(pos)); return 1;
        }
        total = total + amount.value;
        count = count + 1;
        pos = row.next;
    }
    print(total);
    return 0;
}
```

```text
3
```

Нуль в поле суммы разрешён. Пустое поле отклоняется. При незакрытой кавычке парсер вернёт `ok == false`, а `row.next` укажет байт ошибки. Здесь мы выводим начало проблемной записи `pos`, чтобы её можно было перечитать. При успехе `row.next > pos`, поэтому цикл завершится.

Для отчёта по группам замени `total` на словарь из главы 06. Готовый пример [csv_totals.sak](../examples/csv_totals.sak) для того же ввода напечатает заголовок и `"a,b",3`. В упражнении `try_read_stdin()` хранит в памяти весь вход. Готовая команда читает по одной записи длиной до 16 МиБ и хранит сумму типа `Int` для каждой группы. В [главе 34](34-streaming-csv.md) проверишь, сколько памяти занимает такой словарь и почему короткий ключ может удерживать длинную запись.

[Далее: значения JSON и точная запись числа](10-json.md)
