# 13. Как выпустить библиотеку, не сломав потребителя

Склад и отдел доставки считают число рейсов. Вместо двух копий функции из главы 04 сделаем библиотеку `shipping` и приложение `dispatch`. В этой главе важна разница между программой, которая работает в текущей папке, и программой, которую соберёт коллега.

## Создай два соседних пакета

```powershell
python -m sakust init build/shipping --lib
python -m sakust init build/dispatch
python -m sakust check build/shipping
python -m sakust run build/dispatch
```

Сначала приложение печатает `Hello, dispatch!`. `init` берёт имена из последних частей пути. В библиотеке точка входа `src/lib.sak`, в приложении `src/main.sak`. Если каталог занят предыдущей попыткой, выбери другую родительскую папку. `init` не затрёт готовую точку входа.

Сначала проверь алгоритм в отдельном `lesson.sak`. Это позволит отделить ошибку вычисления от ошибки импорта.

```sakust
pub func trips(boxes: Int, capacity: Int) -> Int {
    assert(boxes >= 0 && capacity > 0, "invalid shipment");
    let full = boxes / capacity;
    if boxes % capacity > 0 { return full + 1; }
    return full;
}

func test_exact() { assert(trips(6, 3) == 2, "extra trip"); }
func test_partial() { assert(trips(7, 3) == 3, "lost box"); }
func test_maximum() {
    assert(trips(9223372036854775807, 2) == 4611686018427387904, "overflow");
}

func main() { print(trips(7, 3)); }
```

```text
3
```

Запусти `python -m sakust test lesson.sak`. В `build/shipping/src/lib.sak` перенеси всё из блока **до строки `func main`**. Только функция `trips` объявлена `pub`: её увидит импортирующий модуль. Тесты оставь приватными. В `build/dispatch/sakust.toml` допиши в существующую секцию `[dependencies]` одну строку:

```toml
shipping = { path = "../shipping", version = "0.1.0" }
```

Замени содержимое `build/dispatch/src/main.sak` двумя строками:

```text
import shipping;
func main() { print(shipping.trips(7, 3)); }
```

```powershell
python -m sakust test build/shipping
python -m sakust lock build/dispatch
python -m sakust check build/dispatch --json
python -m sakust run build/dispatch
```

Нужны три прошедших теста, `{"ok": true, "diagnostics": []}` и число `3`. Если проверить `build/dispatch/src/main.sak` как отдельный файл, компилятор будет искать рядом `shipping.sak`. Передавай ему корень пакета, чтобы прочитать манифест. Импорт `dispatch.route` в проекте означал бы файл `build/dispatch/src/route.sak`.

## Задача. Воспроизведи рассинхронизацию

Добавь комментарий в `shipping/src/lib.sak` и повтори `check` для `dispatch`. Версия библиотеки та же. Почему сборка остановилась? Что делать при неожиданном изменении?

**Разбор.** Сравни `sakust.lock` с [примером metrics](../examples/metrics/sakust.lock). В lock входят байты манифеста корня, версии зависимостей и отпечатки их манифестов и `.sak` из `src`. Даже смена окончаний строк меняет байты. Сначала посмотри изменения, затем запусти тесты библиотеки. Если изменение ожидаемо, обнови `lock` и проверь приложение. Если нет, верни нужную версию исходников зависимости. Бездумное обновление lock уничтожает сигнал о расхождении.

Корневой `main.sak` в отпечаток самого приложения не входит. Если поменять `7` на `10` только там, команда `run` даст 4 без нового `lock`. Сохраняй исходники и lock вместе. Для CI проверяй зафиксированную версию до любых команд, которые её перезаписывают.

## Что запускает test

```powershell
python -m sakust test examples/series --filter summary --timeout 10
python -m sakust test examples/metrics
python -m sakust test examples/ledger --filter stock
```

Имена `test_*` ищутся в точке входа и подключённых модулях собственного пакета. Компилятор собирает тестовую программу один раз, затем запускает каждый тест в новом процессе без `main` приложения. Тайм-аут действует на один тест. Фильтр ищет подстроку полного имени; отсутствие совпадений даёт ошибку. Изоляция процессов не очищает общие файлы на диске. Для тестов с записью нужны разные временные пути.

[Далее: чтение двоичных данных](14-wav.md) · [Как передать оба пакета одним файлом](30-bundles.md)
