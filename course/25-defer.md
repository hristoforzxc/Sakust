# 25. Когда выполняется `defer` и кому принадлежит ресурс

Касса из [главы 24](24-server.md) начинает транзакцию, проверяет номер продажи и считает новый остаток. В середине работы она может обнаружить повтор с другой суммой. Тогда нужно вернуть `409` и освободить право записи. Если забыть второе действие, следующий клиент упрётся в занятую базу. Первый при этом получит правдоподобный ответ.

Выполни четыре опыта. Для последнего нужна SQLite из [главы 21](21-sqlite.md). Скрипт запускает каждый пример в отдельном временном каталоге. Если запускаешь четвёртый вручную, передай путь к отдельной учебной базе.

```powershell
python tools/check_course.py --chapter 25 --export build/lesson25
```

## 1. Отдели вычисление аргументов от вызова

Предскажи, где появятся строки `arg`, `send` и `result`. Важны две точки: выполнение строки с `defer` и выход из блока, в котором она написана.

```sakust
func mark(n: Int) -> Int {
    print("arg " + str(n));
    return n;
}

func send(a: Int, b: Int) {
    print("send " + str(a) + ":" + str(b));
}

func work() -> Int {
    var n = 7;
    defer print("close");
    defer send(mark(n), mark(n + 1));
    n = 10;
    return mark(n);
}

func main() { print("result " + str(work())); }
```

```text
arg 7
arg 8
arg 10
send 7:8
close
result 10
```

При первом `defer` программа сохраняет строку `close`. Во втором она вызывает `mark(7)`, затем `mark(8)`. Обе функции печатают числа сейчас. Для `send` остаётся пара значений `7, 8`. Присваивание `n = 10` меняет локальную переменную, к которой `send` уже не обращается.

На `return` программа вычисляет `mark(10)` и сохраняет десятку. Дальше она вызывает `send`, потом `print("close")`. Только после этого `main` получает десятку и заканчивает выражение `"result " + str(work())`.

**Ошибка при переносе.** В записи `defer print(std.sqlite.rollback(db).error);` откат произойдёт сразу. Отложена печать строки. Чтобы проверить состояние базы в момент выхода, помести проверку и откат внутрь отдельной функции и отложи её вызов. Сделаем это в четвёртом опыте.

## 2. Найди закрывающую скобку

Внутри цикла нужно отметить каждую попытку, даже если проверка её прервала. Итоговую отметку партии выдай один раз. До запуска выпиши все номера, для которых сработает `defer print("end ...")`.

```sakust
func main() {
    defer print("batch closed");
    for n in 1..5 {
        defer print("end " + str(n));
        if n == 2 {
            defer print("skip");
            continue;
        }
        if n == 3 { break; }
        print("accepted " + str(n));
    }
    print("after loop");
}
```

```text
accepted 1
end 1
skip
end 2
end 3
after loop
batch closed
```

| Шаг | Какие блоки покидаем | Что остаётся активным |
|---|---|---|
| 1 | Конец тела `for` | `batch closed` |
| 2 | Ветка `if`, затем тело `for` | `batch closed` |
| 3 | Ветка с `break`, затем тело `for` | `batch closed` |
| 4 | На этот шаг не попадаем | Никакой записи `end 4` нет |

Для двух вложенных циклов `break` относится только к ближайшему. Перенеси `defer print("end " + str(n));` под обе проверки. Теперь его зарегистрирует только первая итерация. Если перенесёшь строку за цикл, компилятор не найдёт `n` в этой области видимости.

## 3. Что именно скопировала программа

Оператору нужно записать остаток на момент входа и на момент выхода. Сравни `defer print(xs[0]);` и `defer show(xs);`. После обеих регистраций мы изменим старый массив, а имя `xs` свяжем с другим массивом.

```sakust
func show(items: Array<Int>) { print(items[0]); }

func take(items: Array<Int>) -> Int {
    defer clear(items);
    return items[0];
}

func test_return_before_cleanup() {
    var a = [8];
    assert(take(a) == 8, "saved result");
    assert(len(a) == 0, "caller can see cleanup");
}

func main() {
    var xs = [7];
    {
        defer show(xs);
        defer print(xs[0]);
        xs[0] = 5;
        xs = [42];
    }
    print(take(xs));
    print(len(xs));
}
```

```text
7
5
42
0
```

`print` получил число 7. `show` получил ссылку на хранилище первого массива и прочитал оттуда 5. В `take` попал уже второй массив. Сначала `return` получил 42, затем `clear` установил длину этого массива в ноль. Встроенный тест проверяет обе части результата. Для самостоятельной проверки сохрани пример в `take.sak` и запусти `python -m sakust test take.sak`.

**Задача.** Замени тип результата `take` на `Array<Int>`, верни `items` и напечатай длину результата. Что получишь? Сохрани прежнюю функцию под другим именем, если оставляешь тест.

**Решение.** Ноль. Программа успевает сохранить ссылку, затем очищает общее хранилище. Чтобы вернуть независимый список, создай новый `var out: Array<Int> = [];`, перенеси элементы циклом `for item in items { push(out, item); }` и верни `out`. Для вложенных массивов такой цикл скопирует только внешнюю последовательность. Внутренние массивы останутся общими.

## 4. Проверь откат вторым соединением

Первая касса вставит строку и отменит продажу. Сразу после неё вторая касса попытается вставить строку с тем же номером. Дадим второй кассе нулевое время ожидания. Если первая оставила транзакцию открытой, вторая не сможет начать запись. Если первая зафиксировала отменённую продажу, вторая нарушит уникальность номера.

<!-- case: {"args":["lesson25.db"]} -->
```sakust
import std.sqlite;

func rollback_pending(db: std.sqlite.Database) {
    if std.sqlite.in_transaction(db) {
        let s = std.sqlite.rollback(db);
        if !s.ok { eprint(s.error); }
    }
}

func sale(db: std.sqlite.Database, count: Int, confirmed: Bool) -> String {
    let begin = std.sqlite.begin(db);
    if !begin.ok { return begin.error; }
    defer rollback_pending(db);
    let row = std.sqlite.exec(db, "INSERT INTO sales VALUES(1, ?)", [std.sqlite.integer(count)]);
    if !row.ok { return row.error; }
    if !confirmed { return "cancelled"; }
    return std.sqlite.commit(db).error;
}

func main() {
    let a = std.sqlite.open(arg_at(0));
    assert(a.ok, a.error);
    defer std.sqlite.close(a.value);
    let schema = std.sqlite.exec(a.value, "CREATE TABLE sales(id INTEGER PRIMARY KEY, n INTEGER)", []);
    assert(schema.ok, schema.error);
    let b = std.sqlite.open_timeout(arg_at(0), 0);
    assert(b.ok, b.error);
    defer std.sqlite.close(b.value);
    print(sale(a.value, 9, false));
    assert(!std.sqlite.in_transaction(a.value), "first cashier still writing");
    let issue = sale(b.value, 2, true);
    assert(issue == "", issue);
    let result = std.sqlite.query(a.value, "SELECT n FROM sales WHERE id=1", [], 1);
    assert(result.ok && len(result.rows) == 1, result.error);
    print(result.rows[0][0].i);
}
```

```text
cancelled
2
```

После экспорта из начала главы:

```powershell
$db = Join-Path $PWD ("build/sale-" + [guid]::NewGuid() + ".db")
python -m sakust run build/lesson25/25-defer-4.sak -- $db
```

Два соединения с `:memory:` создали бы две разные базы. Здесь мы передаём один путь. На первом соединении `sale` возвращает `cancelled`. В этот момент `rollback_pending` видит активную транзакцию и отменяет вставку. На втором `sale` сначала проверяет результат `commit`. При успехе отложенной функции уже нечего отменять. Чтение через первое соединение доказывает, что второе успело зафиксировать именно 2.

**Зачем проверка перед `defer`?** Представь, что вызывающий код уже начал транзакцию. Попытка второго `BEGIN` на том же соединении завершится ошибкой. Если бы мы зарегистрировали откат до проверки `begin.ok`, при выходе отменили бы работу вызывающего кода. Правило для этой функции: она отвечает только за транзакцию, которую открыла сама.

## 5. Что делать, если очистка не удалась

Возвращаемое значение отложенного вызова программа отбрасывает. `defer std.sqlite.commit(db);` скрывает ошибку фиксации и вдобавок пытается сохранить данные даже при выходе из-за ошибки. В `sale` вызывающий код получает сообщение о сбое `commit`, а отложенный вызов проверяет, осталась ли транзакция. При провале самого отката учебный пример сообщает об этом в stderr. Проверка после `sale` останавливает опыт, если первое соединение по-прежнему в транзакции.

В [рабочем сервисе](../examples/inventory_api/src/main.sak) найди `change`, `rollback_pending` и `handle`. После `route` и до отправки ответа `handle` заново проверяет `in_transaction`, затем закрывает соединение с базой. Если транзакция осталась открыта или само закрытие не удалось, клиент получит ошибку. Для следующего запроса обработчик откроет новое соединение.

Запусти проверку, которая откладывает проверку внешнего ключа до `COMMIT`. Затем проверь порядок выполнения `defer`:

```powershell
python -m unittest discover -s tests -p test_inventory_api.py -k failed_commit -v
python -m unittest discover -s tests -p test_defer.py -v
```

**Граница механизма.** `return`, `break`, `continue` и конец блока дают программе возможность выполнить `defer`. Неудачный `assert`, переполнение целого или принудительная остановка процесса могут прервать работу до этих точек. В [следующей главе](26-files.md) сохраним старый отчёт даже при остановке посередине записи.

[Справочник](../docs/reference.ru.md#отложенный-вызов) · [Оглавление](README.md)
