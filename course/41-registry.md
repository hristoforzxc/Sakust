# 41. Как получить нужную версию библиотеки и передать приложение коллеге

Приёмщик дважды отсканировал накладную на семь пачек чая. На полке семь пачек. В отчёте четырнадцать. В [главе 18](18-ledger.md) ты уже решал эту задачу при обработке журнала. Теперь напиши маленькую программу для терминала приёмки и подключи к ней готовый `ledger.stock`. Передай программу в другой отдел так, чтобы там могли собрать её без сети и без твоей рабочей папки.

Понадобятся Python 3.11 или новее, компилятор C из [первой главы](01-start.md) и свободный путь `build/lesson41`. Выполняй команды в PowerShell из корня репозитория. В распакованной книге перейди в `src`. В этой главе `--registry registry` означает папку `registry` рядом с `examples`. В ней есть весь учебный каталог. Чтобы прочитать открытый каталог на GitHub, убери `--registry registry` у `search` и `fetch`.

## 1. Различи два похожих результата

```powershell
python -m sakust search ledger --registry registry
python -m sakust search ledger --registry registry --json
```

Первая команда выводит:

```text
ledger@0.2.0  Replay inventory events and detect conflicting identifiers.
ledger_db@0.2.0  Import inventory events into SQLite and query balances.
```

На терминале пока достаточно хранить номера накладных в памяти до конца смены. Для этого подходит `ledger`. В `ledger_db` есть работа с SQLite. Если понадобится узнавать повторы после перезапуска, придётся хранить принятые события на диске. См. [главу 21](21-sqlite.md).

Вторая команда возвращает массив JSON. У каждой записи есть `name`, `version`, `description`, `bytes` и `sha256`. Размер относится ко всему файлу `.sakpkg`, включая зависимости. В `ledger-0.2.0.sakpkg` лежат три исходника и внутренний индекс. Вместе с заголовками ZIP это 7904 байта.

**Задача.** Выведи размер `ledger@0.2.0`. Коллега может передать тебе результат другого запроса: `ledger_db` окажется первым, нужной версии может вообще не быть. Если последняя строка массива испорчена, не печатай найденный ранее размер.

Создай папку `New-Item -ItemType Directory -Path build/lesson41` и сохрани решение в `build/lesson41/size.sak`.

<!-- case: {"catalog":"ledger"} -->
```sakust
import std.json;

func main() -> Int {
    let doc = std.json.parse(read_stdin());
    if !doc.ok || std.json.kind(doc.value) != "array" {
        eprint("expected array");
        return 1;
    }
    var size = 0;
    for row in std.json.elements(doc.value) {
        let name = std.json.get(row, "name");
        let version = std.json.get(row, "version");
        let count = std.json.get(row, "bytes");
        if std.json.kind(name.value) != "string" || std.json.kind(version.value) != "string" || std.json.kind(count.value) != "number" {
            eprint("bad row");
            return 1;
        }
        let n = try_parse_int(std.json.text(count.value));
        if !n.ok || n.value < 1 || n.value > 67108864 {
            eprint("bad size");
            return 1;
        }
        if std.json.text(name.value) == "ledger" && std.json.text(version.value) == "0.2.0" {
            if size != 0 {
                eprint("duplicate release");
                return 1;
            }
            size = n.value;
        }
    }
    if size == 0 {
        eprint("release missing");
        return 1;
    }
    print(size);
    return 0;
}
```

```text
7904
```

```powershell
python -m sakust build build/lesson41/size.sak -o build/lesson41/size.exe
python -m sakust search ledger --registry registry --json | .\build\lesson41\size.exe
python -m sakust search ledger_db --registry registry --json | .\build\lesson41\size.exe
$LASTEXITCODE
```

Во втором конвейере получишь `release missing` в stderr и код `1`. Пустой массив даст тот же ответ. Если передать `{}`, программа напишет `expected array`: форма входа другая. При отсутствии ключа `get` возвращает результат с `ok == false`, а `kind` для его пустого значения даёт `invalid`. Поэтому последняя запись `{}` внутри массива даёт `bad row`.

Число `0` подходит для отметки «ещё не найдено», потому что каталог принимает размеры от 1 до 67 108 864 байт. Для остатка товара такой приём дал бы ошибку: на складе ноль имеет смысл. Программа проверяет только три поля, нужные для отчёта. Полный формат каталога проверяет [клиент Sakust](../sakust/registry.py).

## 2. Зафиксируй выпуск до загрузки

Перед сборкой договорись с коллегой о версии и контрольной сумме. Для упражнения возьми значение из этой копии главы. В рабочем проекте храни согласованную сумму в проверенном изменении репозитория. Если взять и архив, и сумму с одного изменяемого сайта, их можно заменить вместе.

```powershell
$pin = 'dd09ec20a5dfa75798618396131a1c0689570f031176ab32eabca1d26872ff45'
$app = 'build/lesson41/consumer'
python -m sakust init $app
python -m sakust fetch ledger@0.2.0 --registry registry --sha256 ('0' * 64) -o "$app/vendor/ledger"
$LASTEXITCODE
Test-Path "$app/vendor/ledger"
```

Ожидай `SHA-256 mismatch for ledger@0.2.0 in index`, код `1` и `False`. `fetch` сверил переданную сумму с записью в индексе. Если они расходятся, незачем читать ещё 7904 байта. Теперь передай правильное значение:

```powershell
python -m sakust fetch ledger@0.2.0 --registry registry --sha256 $pin -o "$app/vendor/ledger"
python -m sakust test "$app/vendor/ledger"
```

В конце будет `5 passed, 0 failed`. Посмотри в `vendor/ledger/src`: для `import ledger.stock;` нужен `stock.sak`. Сам модуль импортирует `ledger`, его точка входа в `lib.sak`. В `main.sak` лежит отдельная программа для чтения журнала. При импорте библиотеки она не запускается.

Открой `build/lesson41/consumer/sakust.toml` и под **уже существующим** заголовком `[dependencies]` добавь строку:

```toml
ledger = { path = "vendor/ledger", version = "0.2.0" }
```

`path` отсчитывается от папки манифеста. У `fetch` нет права выбора, к какому приложению ты хочешь подключить библиотеку. Он создаёт самостоятельный проект по указанному пути. Строка выше связывает два проекта.

## 3. Докажи, что повтор не увеличит остаток

Пусть на смену выделено место ровно для одной накладной. Первый раз пришла `A17` на семь пачек. Затем пришла её копия, следом `A17` на восемь пачек. Четвёртая попытка имеет новый номер `B02`. Выпиши до запуска четыре ответа и итоговый остаток.

Замени `build/lesson41/consumer/src/main.sak` этим кодом:

<!-- case: {"library":["ledger","0.2.0"],"pin":"dd09ec20a5dfa75798618396131a1c0689570f031176ab32eabca1d26872ff45"} -->
```sakust
import ledger.stock;

func receive(book: ledger.stock.Book, id: String, packs: Int) -> String {
    let before = len(book.seen);
    let error = ledger.stock.apply(book, id, "tea", packs);
    if error != "" {
        return error;
    }
    if len(book.seen) == before {
        return "repeat";
    }
    return "accepted";
}

func test_conflict_keeps_original() {
    let book = ledger.stock.empty(1);
    assert(receive(book, "A17", 7) == "accepted", "first delivery");
    assert(receive(book, "A17", 8) == "event id conflict", "different count");
    assert(receive(book, "A17", 7) == "repeat", "lost original");
    assert(book.totals["tea"] == 7, "stock changed");
}

func main() {
    let book = ledger.stock.empty(1);
    print(receive(book, "A17", 7));
    print(receive(book, "A17", 7));
    print(receive(book, "A17", 8));
    print(receive(book, "B02", 1));
    print("tea=" + str(book.totals["tea"]));
}
```

```text
accepted
repeat
event id conflict
event limit reached
tea=7
```

```powershell
python -m sakust lock $app
python -m sakust test $app
python -m sakust run $app
```

`test` запустит один тест приёмки. Пять тестов самой библиотеки ты запускал отдельно. Открой [код apply](../examples/ledger/src/stock.sak). Проверка номера идёт перед проверкой лимита. Для уже принятой `A17` программа может сравнить содержимое, даже когда места для новой записи нет. При конфликте `apply` возвращает ошибку до изменения словарей. В `receive` важно проверить ошибку до сравнения длин: при конфликте размер словаря тоже останется прежним.

**Упражнение.** Поменяй в `main` лимит с `1` на `2`. Четвёртый ответ станет `accepted`, в конце увидишь `tea=8`. Для следующего раздела верни `1`. Почему не понадобился новый `lock`? Ты изменил собственный `main.sak`. Корневой lock следит за манифестом приложения и содержимым его зависимостей. Изменение `vendor/ledger/src/stock.sak` даже на один перевод строки даст `missing or stale`. Не обновляй lock, пока не проверил причину.

## 4. Передай приложение вместе с библиотекой

```powershell
$team = 'build/lesson41/team'
python -m sakust publish $app --registry $team --description 'Приёмка чая'
python -m sakust search ЧАЯ --registry $team
Get-ChildItem $team -Name
```

Поиск выдаст `consumer@0.1.0  Приёмка чая`. В папке два файла: `index.json` и `consumer-0.1.0.sakpkg`. В индексе одна запись. Закрой доступ к папке после получения приложения:

```powershell
$copy = 'build/lesson41/received'
python -m sakust fetch consumer@0.1.0 --registry $team -o $copy
Rename-Item $team disconnected
python -m sakust test $copy
python -m sakust run $copy
python -m sakust pack $copy -o build/lesson41/again.sakpkg
$a = (Get-FileHash build/lesson41/disconnected/consumer-0.1.0.sakpkg).Hash
$b = (Get-FileHash build/lesson41/again.sakpkg).Hash
$a -eq $b
```

Ожидай прежние пять строк и `True`. Восстановленный `consumer` ссылается на свою папку `vendor/ledger`. Отдельно загружать `ledger` не пришлось. Для наглядности открой `python -m sakust inspect build/lesson41/again.sakpkg`: увидишь оба пакета и зависимость `consumer` от `ledger`.

## 5. Ошибка после выпуска

Верни каталог: `Rename-Item build/lesson41/disconnected team`. Измени лимит в `main` на `2`. Выполни `python -m sakust publish $app --registry $team --description 'Приёмка чая'`. Получишь `consumer@0.1.0 is immutable; use a new version`, код `1`. Сравни старый файл с `$a`. Даже смена одного описания потребует другого номера.

**Решение.** В `consumer/sakust.toml` поменяй `version` в разделе `[package]` на `0.1.1`. Оставь зависимость `ledger` на `0.2.0`. Теперь поменялся манифест, поэтому обнови lock:

```powershell
python -m sakust lock $app
python -m sakust test $app
python -m sakust publish $app --registry $team --description 'Приёмка двух накладных'
python -m sakust search consumer --registry $team
python -m sakust fetch consumer@0.1.1 --registry $team -o build/lesson41/new
python -m sakust run build/lesson41/new
python -m sakust run $copy
```

В поиске две строки в порядке `0.1.0`, `0.1.1`. У новой программы `tea=8`, у сохранённой копии `tea=7`. Обрати внимание: один и тот же тест прошёл для обеих версий, потому что он сам задаёт лимит `1`. Проверку настройки в `main` покрыл запуск с наблюдением четвёртой строки.

**Контрольная работа.** В каталоге остался только `consumer-0.1.0.sakpkg`. Можно ли его восстановить? `fetch` нужен индекс. Когда файл уже у тебя, выполни `python -m sakust unpack build/lesson41/team/consumer-0.1.0.sakpkg --sha256 $a -o build/lesson41/fallback`. Запусти копию и проверь `tea=7`. Для повторения опыта не нужно удалять индекс.

Проверки из репозитория: `python tools/check_course.py --chapter 41` собирает оба решения и запускает переданное приложение с отключённым каталогом. `python tools/check_registry.py` сравнивает все шесть архивов с исходниками. Затем он проверяет отчёт `metrics` на 4096 строках с помощью Python. Добавь `--public` для проверки загрузок с GitHub при совпадении локального и опубликованного каталогов.

[Глава 40](40-search.md) · [Оглавление](README.md) · [Справочник команд каталога](../docs/reference.ru.md#каталог-пакетов) · [Далее: комиссии и возвраты](42-money.md)
