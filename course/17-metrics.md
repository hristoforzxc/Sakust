# 17. Потоковая статистика без хранения всех измерений

Есть журнал датчиков [records.jsonl](../examples/metrics/records.jsonl). Для каждого `group` нужны число наблюдений, минимум, максимум и среднее. Группа может появиться снова после многих других. Вывод отсортирован по имени. Ошибка на последней строке должна оставить stdout пустым.

```powershell
python -m sakust test examples/series
python -m sakust test examples/metrics
Get-Content examples/metrics/records.jsonl | python -m sakust run examples/metrics
```

```text
{"group":"east","count":1,"min":-2,"max":-2,"mean":-2}
{"group":"west","count":2,"min":8.75,"max":13.25,"mean":11}
```

На Linux последнюю команду замени на `python -m sakust run examples/metrics < examples/metrics/records.jsonl`. Посчитай вручную: на западе `13.25 + 8.75 = 22`, среднее `11`. На востоке одно наблюдение −2. Если начать максимум каждой группы с нуля, ответ по востоку окажется неверным. Начинай с первого значения.

## Выведи формулу обновления

Пусть до очередной записи было `n − 1` чисел со средним `m`. После добавления `x` среднее станет `((n − 1) × m + x) / n`. Раскрыв скобки, получаем `m + (x − m) / n`. Теперь можно хранить два числа и не накапливать большую сумму. Число `n` берётся **после** увеличения счётчика.

```sakust
struct Mean { count: Int; value: Float; }

func add(old: Mean, x: Float) -> Mean {
    let count = old.count + 1;
    let n = to_float(count);
    let diff = x - old.value;
    var mean = old.value;
    if is_finite(diff) { mean = mean + diff / n; }
    else { mean = (mean - mean / n) + x / n; }
    return Mean { count: count, value: mean };
}

func test_extreme() {
    let s = Mean { count: 1, value: 1.7e308 };
    assert(add(s, -1.7e308).value == 0.0, "nonfinite subtraction");
}

func main() {
    let start = Mean { count: 1, value: 13.25 };
    print(float_text(add(start, 8.75).value));
}
```

```text
11
```

В тесте оба аргумента конечны, а `−1.7 × 10^308 − 1.7 × 10^308` выходит за диапазон `Float`. В запасной ветке деление происходит до сложения. Эта форма решает конкретное переполнение. Округление остаётся: результат длинного ряда может зависеть от порядка. Для финансового баланса используй целые минимальные единицы.

## Раздели вычисление и формат

Открой [series/src/lib.sak](../examples/series/src/lib.sak). В библиотеке нет сведений о JSON. `first` создаёт `Summary`, `add` возвращает новую структуру. Вызов без присваивания потерял бы изменение. В [metrics/src/main.sak](../examples/metrics/src/main.sak) найди `groups[key] = series.add(groups[key], reading.value)`.

Проследи путь второй записи `west`. Сначала `std.json.parse` создаёт дерево, `get` и `kind` проверяют поле, затем `try_parse_float` отклоняет число вне диапазона. Только теперь можно изменить словарь. Для нового имени приложение копирует короткий ключ. Для существующего меняет значение, сохраняя первоначальный ключ. После EOF имена сортируются, `std.json.quote` экранирует текст, `float_text` печатает до 17 значащих цифр для обратного чтения.

## Задача. Объедини два частичных отчёта

У группы в первой партии один замер со средним 10. Во второй три замера со средним 2. Уточни ошибку выражения `(10 + 2) / 2`. Реализуй объединение при положительных количествах до миллиона и средних по модулю до миллиарда.

```sakust
struct Batch { n: Int; mean: Float; }

func merge(a: Batch, b: Batch) -> Batch {
    assert(a.n > 0 && b.n > 0 && a.n <= 1000000 && b.n <= 1000000, "count");
    assert(a.mean >= -1e9 && a.mean <= 1e9 && b.mean >= -1e9 && b.mean <= 1e9, "mean");
    let n = a.n + b.n;
    let weight = to_float(b.n) / to_float(n);
    return Batch { n: n, mean: a.mean + (b.mean - a.mean) * weight };
}

func main() {
    let result = merge(Batch { n: 1, mean: 10.0 }, Batch { n: 3, mean: 2.0 });
    print(result.n);
    print(result.mean);
}
```

```text
4
4
```

Равные веса дали бы 6. Полная сумма `10 + 3 × 2 = 16`, делим на 4. Для проверки сравни объединение с обработкой исходной последовательности `[10, 1, 2, 3]`. Для произвольных дробей задай абсолютную и относительную погрешность. В [независимом тесте](../tests/test_data_tools.py) Python формирует 4000 записей, сверяет каждую группу с `statistics.fmean`, а в другой проверке подаёт 60 000 записей одной группы.

Память растёт с суммарной длиной разных имён, количеством групп и размером самой большой записи. `try_read_line` внутри `metrics` не задаёт предела. Для внешнего потока следующим требованием станет бюджет на размер записи и число ключей. В [журнале склада](18-ledger.md) введём оба ограничения.
