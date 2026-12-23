# 30. Передать проект на другую машину

В отделе учёта есть Python, Sakust и компилятор C. Доступа к твоей рабочей папке нет. Коллега получил `inventory_api`, вызвал `check` и видит жалобу на `ledger/sakust.toml`. У него даже есть `sakust.lock`. Какого файла не хватает на самом деле?

Открой [манифест сервера](../examples/inventory_api/sakust.toml). Относительный путь `../ledger` ведёт **за пределы** каталога, который ты отправил. В соседнем каталоге должны быть и манифест, и библиотека. Следом понадобится `../ledger_db`. [Эта библиотека](../examples/ledger_db/sakust.toml) тоже импортирует `ledger`. Lock позволяет заметить подмену исходников, но восстановить из него их содержимое нельзя.

Задача: передать шесть файлов Sakust из трёх пакетов, собрать сервер в другой папке и доказать, что у обеих программ одна версия `ledger`. Второе упражнение покажет, как взять одну библиотеку и написать для неё нового клиента.

## 1. Что положить в поставку

Работай из корня репозитория в PowerShell. Для упражнений выбери свободный каталог `build/lesson30`. На Linux команды `python -m sakust` работают так же с установленным Python 3.11+; для оболочки используй варианты под блоками. Для `test` и `build` нужны [инструменты C11](01-start.md), для сервера на Linux ещё и заголовки SQLite.

```powershell
python -m sakust check examples/inventory_api
python -m sakust pack examples/inventory_api -o build/lesson30/shop.sakpkg
python -m sakust inspect build/lesson30/shop.sakpkg
```

В этой редакции исходников получишь:

```text
root inventory_api
sha256 964d64ade92a750d872231bfa4d133a530dff21a7fc6a640f33236d0ef646ed4
inventory_api 0.1.0 (1 source) -> ledger, ledger_db
ledger 0.2.0 (3 sources) -> -
ledger_db 0.2.0 (2 sources) -> ledger
```

Стрелка обозначает прямую зависимость. Сложи числа в скобках: `1 + 3 + 2 = 6`. В `ledger` есть `lib.sak`, `stock.sak` и `main.sak`. Сервер не вызывает команду из `main.sak`, но получатель сможет собрать её отдельно. Поэтому `pack` проверяет ещё и такие точки входа. Если `check` прошёл, а `pack` указывает на ошибку в другой программе, открой файл из сообщения.

Разработчику передай `shop.sakpkg` и версию компилятора из `python -m sakust --version`. Для повторения конкретной сборки запиши ещё ревизию `git rev-parse HEAD`: разные снимки разработки могут иметь один номер версии. Оператору, который только запускает сервер, нужен собранный файл для его ОС. Путь к базе он задаст при запуске.

База, `events.jsonl`, C-адаптеры, wheel компилятора и промежуточные файлы сборки в `.sakpkg` не попадают. Проверь себя: где окажется набросок `src/experiment.sak`, который никто не импортирует? В комплекте. Если он не должен уйти получателю, держи его вне `src`. При наличии `extern` заранее передай исходники для `--link-c` и команду из [главы 15](15-ffi.md).

## 2. Как получатель проверит файл

Запиши SHA-256 из вывода `pack` в карточку выпуска. Откуда получателю брать ожидаемое значение? Из согласованной карточки. Если прочитать отпечаток только что скачанного файла и тут же сравнить файл с этим же отпечатком, можно принять другой исправный выпуск.

Для опыта ниже используй отпечаток из раздела 1. Если исходники менялись, подставь значение, которое записал отправитель. Передай `--sha256` обеим командам: между просмотром и распаковкой файл могут заменить.

```powershell
$expected = '964d64ade92a750d872231bfa4d133a530dff21a7fc6a640f33236d0ef646ed4'
python -m sakust inspect build/lesson30/shop.sakpkg --sha256 $expected
python -m sakust unpack build/lesson30/shop.sakpkg -o build/lesson30/received --sha256 $expected
```

В Bash присваивание выглядит так: `expected='964d64ade92a750d872231bfa4d133a530dff21a7fc6a640f33236d0ef646ed4'`. Аргумент команды тот же: `--sha256 "$expected"`.

`inspect` сверяет формат, состав и байты файлов, не запускает компилятор Sakust над содержимым. Во время `unpack` компилятор проверяет код во временной папке рядом с местом назначения. При успехе ты увидишь новый каталог `received`. Имя каталога можно выбирать, имя пакета останется `inventory_api`.

```text
received/
  sakust.toml
  sakust.lock
  src/main.sak
  vendor/
    ledger/
      sakust.toml
      sakust.lock
      src/lib.sak
      src/main.sak
      src/stock.sak
    ledger_db/
      sakust.toml
      sakust.lock
      src/lib.sak
      src/main.sak
```

Посмотри на три пути в новых манифестах. Из `received` путь к библиотеке расчётов теперь `vendor/ledger`, к хранилищу `vendor/ledger_db`. Изнутри `vendor/ledger_db` тот же каталог расчётов виден как `../ledger`. Пройди по каждому пути от файла, в котором он записан. Два пути к расчётам должны привести в одно и то же место.

```powershell
python -m sakust test build/lesson30/received/vendor/ledger
python -m sakust test build/lesson30/received/vendor/ledger_db
python -m sakust test build/lesson30/received
python -m sakust build build/lesson30/received -o build/lesson30/shop.exe
```

Ожидай 5, 2 и 3 прошедших теста соответственно. Тесты корневого пакета не запускают тесты библиотек. Чтобы проверить ещё и чтение чужой записи, собери `vendor/ledger_db` и дай приложению новую базу:

```powershell
python -m sakust build build/lesson30/received/vendor/ledger_db -o build/lesson30/load.exe
'{"id":"in-1","item":"tea","delta":7}' | .\build\lesson30\load.exe build/lesson30/day.db
.\build\lesson30\shop.exe build/lesson30/day.db 0 1
```

`load` напечатает `{"item":"tea","stock":7}`. Сервер напечатает адрес с назначенным системой портом и дождётся одного соединения. Во втором окне PowerShell выполни `$url = Read-Host 'URL'`, вставь напечатанный адрес, затем выполни `Invoke-RestMethod "$url/stock?item=tea"`. Должны вернуться `tea` и `7`, а первый терминал должен освободиться. На Linux можно оставить имена `.exe`: запусти `./build/lesson30/load.exe` с тем же вводом, затем `./build/lesson30/shop.exe build/lesson30/day.db 0 1`. Во втором окне Bash введи `read -r url`, вставь адрес и выполни `curl "$url/stock?item=tea"`.

## 3. Проверить версии программой на Sakust

Коллега готов принять только согласованный набор: сервер `0.1.0` и обе библиотеки `0.2.0`. Если кто-то передаст отдельно комплект `ledger_db`, в нём будут обе нужные библиотеки, но не будет сервера. Поэтому начни с проверки `root`.

Сохрани решение в `build/lesson30/verify.sak`. На вход приходит один документ от `inspect --json`. Содержимое `packages` удобно читать через `std.json.get`: имена пакетов здесь служат ключами объекта.

<!-- case: {"inspection":"inventory_api"} -->
```sakust
import std.json;

func version(packages: std.json.Value, name: String) -> String {
    let pkg = std.json.get(packages, name);
    if !pkg.ok { return ""; }
    let v = std.json.get(pkg.value, "version");
    if !v.ok || std.json.kind(v.value) != "string" { return ""; }
    return std.json.text(v.value);
}

func problem(report: String) -> String {
    let doc = std.json.parse(report);
    if !doc.ok { return "bad JSON"; }
    let root = std.json.get(doc.value, "root");
    if !root.ok || std.json.text(root.value) != "inventory_api" { return "wrong application"; }
    let packages = std.json.get(doc.value, "packages");
    if !packages.ok { return "no packages"; }
    if version(packages.value, "inventory_api") != "0.1.0" { return "check inventory_api"; }
    for name in ["ledger", "ledger_db"] {
        if version(packages.value, name) != "0.2.0" { return "check " + name; }
    }
    return "";
}

func test_other_delivery() {
    assert(problem("{") == "bad JSON", "incomplete input");
    assert(problem("{\"root\":\"ledger_db\"}") == "wrong application", "library only");
    let partial = "{\"root\":\"inventory_api\",\"packages\":{\"inventory_api\":{\"version\":\"0.1.0\"}}}";
    assert(problem(partial) == "check ledger", "missing dependency");
}

func main() -> Int {
    let error = problem(read_stdin());
    if error != "" { eprint(error); return 1; }
    print("inventory_api 0.1.0: ledger 0.2.0, ledger_db 0.2.0");
    return 0;
}
```

```text
inventory_api 0.1.0: ledger 0.2.0, ledger_db 0.2.0
```

```powershell
python -m sakust test build/lesson30/verify.sak
python -m sakust build build/lesson30/verify.sak -o build/lesson30/verify.exe
python -m sakust inspect build/lesson30/shop.sakpkg --json --sha256 $expected | .\build\lesson30\verify.exe
python -m sakust pack examples/ledger_db -o build/lesson30/storage.sakpkg
python -m sakust inspect build/lesson30/storage.sakpkg --json | .\build\lesson30\verify.exe
$LASTEXITCODE
```

Последняя проверка должна написать `wrong application` в stderr и вернуть 1. В Bash используй `./build/lesson30/verify.exe` и `echo $?`. Почему у `version` допустима пустая строка при ошибке? В [правилах манифеста](../docs/reference.ru.md#модули-проекта-и-c) версия состоит из трёх чисел. Пустая строка заведомо не пройдёт сравнение. Если нужно отдельно сообщать об отсутствующем пакете и неверном типе поля, верни `Result` из [главы 29](29-enums.md).

Эта программа отвечает только за выбор приложения и трёх версий. Она пропустит четвёртый пакет и не отличит два выпуска с одинаковыми номерами. Точный состав проверяй по согласованному SHA-256 всего комплекта. Сам по себе отпечаток не сообщает, кто отправитель.

## 4. Подключить одну библиотеку в новом приложении

Другой отдел хочет посчитать среднюю задержку двух запросов. Отправь ему библиотеку `series`. Здесь ты выступишь и отправителем, и получателем:

```powershell
python -m sakust pack examples/series -o build/lesson30/series.sakpkg
python -m sakust init build/lesson30/latency
python -m sakust unpack build/lesson30/series.sakpkg -o build/lesson30/latency/vendor/series
python -m sakust test build/lesson30/latency/vendor/series
```

В `build/lesson30/latency/sakust.toml` под существующей строкой `[dependencies]` допиши:

```toml
series = { path = "vendor/series", version = "0.1.0" }
```

Замени содержимое `build/lesson30/latency/src/main.sak` следующим кодом. В `series.first` передай первый реальный замер. Попробуй заранее вычислить ошибочный результат, если начать с `first(0.0)` и добавить оба замера.

<!-- case: {"library":["series","0.1.0"]} -->
```sakust
import series;

func pair(a: Float, b: Float) -> series.Summary {
    return series.add(series.first(a), b);
}

func test_one_zero() {
    let s = pair(0.0, 18.0);
    assert(s.count == 2 && s.mean == 9.0, "zero is an observation");
}

func main() {
    let s = pair(12.0, 18.0);
    print("n=" + str(s.count) + " mean_ms=" + float_text(s.mean));
}
```

```text
n=2 mean_ms=15
```

```powershell
python -m sakust lock build/lesson30/latency
python -m sakust test build/lesson30/latency
python -m sakust run build/lesson30/latency
python -m sakust pack build/lesson30/latency -o build/lesson30/latency.sakpkg
```

`first(0.0)` уже учитывает один замер. Если добавить 12 и 18, получится `(0 + 12 + 18) / 3 = 10`. Удалять все нули тоже нельзя: тест с `0` и `18` должен дать `9`. При потоковом чтении для пустой последовательности можно хранить `Option<series.Summary>` и создавать `Some` после первой строки.

## 5. Контрольная работа. Изменились ли исходники?

Сравни комплект до переноса и после него. Не переписывай исходный файл при повторной упаковке.

```powershell
python -m sakust pack build/lesson30/received -o build/lesson30/again.sakpkg
python -m sakust inspect build/lesson30/again.sakpkg --sha256 $expected
Get-FileHash build/lesson30/shop.sakpkg, build/lesson30/again.sakpkg
```

На Linux `cmp build/lesson30/shop.sakpkg build/lesson30/again.sakpkg` сравнит все байты и при совпадении вернёт 0 без вывода. При этом исходный и восстановленный `sakust.toml` сервера **разные**. Объясни результат, затем проверь три изменения по одному.

| Действие в учебной копии | Что должно произойти | Причина |
|---|---|---|
| Повтори `unpack` в `received` | `already exists`, изменения в каталоге сохранятся | Команда создаёт новый проект целиком |
| Добавь `// one` в конце `received/src/main.sak`, снова вызови `pack` в новый файл | Упаковка пройдёт, прежний `--sha256` даст ошибку | Lock корня не фиксирует код корня. В комплект входят и его байты |
| Добавь `// two` в `received/vendor/ledger/src/lib.sak` | `check` для `received` и `received/vendor/ledger_db` сообщит `missing or stale` | Оба проекта закрепили `ledger`. Номер версии остался прежним, байты изменились |

**Разбор.** В архив отправитель кладёт имена, версии, связи и байты `.sak`. По этим данным получатель строит относительные пути заново и записывает lock для каждого пакета. Пути `../ledger` и `vendor/ledger` ссылаются на одну и ту же версию в разных раскладках. Поэтому меняются байты манифеста и его отпечаток в lock, а при повторной упаковке исходного проекта сохраняются байты архива.

Для отката распакуй проверенный `shop.sakpkg` в ещё один новый каталог и повтори три команды `test`. Для выпуска с правкой подними версию библиотеки, поправь обе точные зависимости, сверь изменения и обнови lock сначала у `ledger_db`, затем у сервера. Проверь, что программа из раздела 3 отвергает новую версию, пока ты не изменишь согласованный набор.

Самопроверка: `python tools/check_course.py --chapter 30`. Скрипт подаёт реальный результат `inspect` первому решению, сравнивает архивы побайтно, создаёт клиент второго решения и запускает тесты библиотеки и клиента. При `--export` второй файл помести в проект из раздела 4, поскольку ему нужен пакет `series`.

[Формат и пределы](../docs/reference.ru.md#комплект-исходников-sakpkg) · [Тесты формата](../tests/test_bundle.py) · [Оглавление](README.md)
