# 04. Функции: как договориться о результате

На складе надо заранее заказать машину. Вопрос «сколько рейсов?» возникает в нескольких местах. Дадим вычислению имя и опишем контракт: `boxes >= 0`, `capacity > 0`, результат равен наименьшему целому числу рейсов, которых хватит.

```sakust
func trips(boxes: Int, capacity: Int) -> Int {
    assert(boxes >= 0 && capacity > 0, "invalid shipment");
    let full = boxes / capacity;
    if boxes % capacity == 0 { return full; }
    return full + 1;
}

func main() {
    print(trips(0, 3));
    print(trips(6, 3));
    print(trips(7, 3));
}
```

```text
0
2
3
```

`boxes` и `capacity` называют параметрами. В вызове `trips(7, 3)` аргумент 7 становится `boxes`, а 3 становится `capacity`. Стрелка задаёт тип ответа. Любой путь, по которому функция заканчивает работу, должен вернуть `Int`. Удали последнее `return full + 1;` и прочти диагностику. `assert` проверяет обещание вызывающего кода, при нарушении завершает процесс. Для опечатки в пользовательском вводе лучше вернуть понятный результат.

Почему не написать `(boxes + capacity - 1) / capacity`? При максимальном `Int` и вместимости 2 промежуточная сумма не помещается. Наш `full + 1` выполняется только при ненулевом остатке, а значит, вместимость хотя бы 2 и частное меньше максимума.

## Результат разбора

```sakust
func describe(raw: String) -> String {
    let n = try_parse_int(trim(raw));
    if !n.ok { return "не число"; }
    if n.value < 0 { return "отрицательное"; }
    return "принято: " + str(n.value);
}

func main() {
    print(describe(" 0 "));
    print(describe("-4"));
    print(describe("7кг"));
}
```

```text
принято: 0
отрицательное
не число
```

`try_parse_int` возвращает `IntResult`. Сначала читай поле `ok`. При успехе используй `value`, при отказе смотри `error`. Нельзя выбирать ветку по `value == 0`: ноль бывает правильным ответом. `trim` разрешает по краям пробелы ASCII. Строку `7кг` парсер отклонит целиком. Для ввода с единицами надо отдельно определить допустимые суффиксы.

## Задача. Можно ли отпустить товар?

Функция принимает остаток и запрос, оба записаны текстом. Разреши только положительный запрос, не превышающий неотрицательный остаток. Напиши проверку без вычитания. Добавь тест на ровную границу и испорченную строку.

```sakust
func can_ship(stock: String, request: String) -> Bool {
    let have = try_parse_int(stock);
    let need = try_parse_int(request);
    return have.ok && need.ok && need.value > 0 && need.value <= have.value;
}

func test_bounds() {
    assert(can_ship("3", "3"), "exact stock");
    assert(!can_ship("3", "4"), "overdraft");
    assert(!can_ship("3", "3x"), "malformed request");
    assert(!can_ship("3", "0"), "empty shipment");
}

func main() { print(can_ship("3", "3")); }
```

```text
true
```

Сохрани решение, запусти `python -m sakust test lesson.sak`. Получишь `PASS test_bounds`. Замени `<=` на `<` и повтори. Должен упасть тест `exact stock`. Верни правильное сравнение. Условие `have.value >= 0` следует из двух последних сравнений: запрошено больше нуля, а на складе не меньше запрошенного.

[Далее: почему строку нельзя делить по произвольному индексу](05-text.md)
