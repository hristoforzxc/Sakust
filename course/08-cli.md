# 08. Ввод, вывод и коды завершения

У команды есть три потока: stdin для входа, stdout для результата и stderr для диагностики. В конвейере `A | B` оболочка передаёт stdout первой команды во вход второй. Если `A` напечатает туда `Загрузка...`, `B` может принять это за данные. Используй `eprint` для сообщений об ошибке.

## Получи имя из аргумента

Запуск: `python -m sakust run lesson.sak -- tea`. Программа получает один аргумент с индексом 0. Путь к программе в их число не входит.

<!-- case: {"args":["tea"]} -->
```sakust
func main() -> Int {
    if arg_count() != 1 { eprint("usage: label NAME"); return 2; }
    print("item=" + arg_at(0));
    return 0;
}
```

```text
item=tea
```

Без `tea` ответ появится в stderr. Проверь код выхода сразу после команды: `$LASTEXITCODE` в PowerShell, `echo $?` в Bash. Здесь 0 означает успех, 2 означает ошибку аргументов. Для испорченных данных дальше используем 1. Это договорённость программы. Код 70 зарезервируем для срабатывания проверок среды исполнения.

## Пустая строка не завершает поток

Направь три записи `ok`, пустую и `last` во вход программы. В PowerShell: `@('ok', '', 'last') | python -m sakust run lesson.sak`. В Bash: `printf 'ok\n\nlast' | python -m sakust run lesson.sak`.

<!-- case: {"stdin":"ok\r\n\nlast"} -->
```sakust
func main() -> Int {
    while true {
        let line = try_read_line_limit(4);
        if !line.ok { eprint(line.error); return 1; }
        if line.done { break; }
        print("[" + line.value + "]");
    }
    return 0;
}
```

```text
[ok]
[]
[last]
```

`done` означает конец потока без очередной записи. Строку без завершающего перевода программа тоже прочитает. Предел 4 измеряется в байтах без разделителя: `ёж` поместится, `чай` займёт 6 байт. При превышении лимита среда пропускает остаток записи. Можно обработать следующую, если таков контракт. Для ошибки самого устройства безусловный повтор чтения может зациклить программу.

## Контрольная работа. Сложи цены

Для `12`, `0`, `3` ожидается `15`. На первом нарушении нужен номер строки, пустой stdout и код 1. Цены целые, без пробелов, неотрицательные. Пустой поток стоит 0. Не допускай переполнения, даже если обе цены отдельно помещаются в `Int`.

<!-- case: {"stdin":"12\n0\n3\n"} -->
```sakust
func main() -> Int {
    var total = 0;
    var number = 0;
    while true {
        let row = try_read_line_limit(32);
        if row.done { break; }
        number = number + 1;
        let prefix = "line " + str(number) + ": ";
        if !row.ok { eprint(prefix + row.error); return 1; }
        let amount = try_parse_int(row.value);
        if !amount.ok || amount.value < 0 {
            eprint(prefix + "invalid amount");
            return 1;
        }
        if amount.value > 9223372036854775807 - total {
            eprint(prefix + "sum overflow");
            return 1;
        }
        total = total + amount.value;
    }
    print(total);
    return 0;
}
```

```text
15
```

Инвариант: `total` содержит сумму принятых строк и лежит между нулём и максимумом `Int`. Поэтому разность `MAX - total` вычисляется безопасно. Проверка `total + amount.value > MAX` сработала бы слишком поздно. `print` находится за циклом, так что `12`, `-1` даст только `line 2: invalid amount` в stderr. Проверь ещё `9223372036854775807`, `1` и пустую строку между двумя правильными.

Для небольшого файла можно использовать `try_read_text(path)` и `try_write_text(path, text)`. Запись заменяет содержимое; ошибка после открытия может оставить неполный файл. Для большого потока перенаправь stdin и обрабатывай записи, как выше. В [tail_lines.sak](../examples/tail_lines.sak) очередь ограничивает число хранимых строк, но длина каждой отдельно не ограничена.

[Далее: почему CSV не стоит разбивать по запятой](09-csv.md)
