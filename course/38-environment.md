# 38. Как передать настройки программе через окружение

Каждый вечер два магазина присылают файлы с продажами. В будни отчёт получает бухгалтер, в выходные его складывают в отдельную папку. Можно собрать один `jsonl_dir` и передавать ему разные пути при запуске. Переменные окружения удобны, когда команду запускает планировщик, а пути задаёт оператор.

Окружение процесса — набор пар «имя → текст». При запуске дочерней программы оболочка передаёт ей копию своего окружения с учётом настроек запуска. Если поменять переменную в терминале, уже работающий процесс этого изменения не увидит. Модуль `std.env` читает одно имя за раз. В этой главе ты отличишь отсутствие настройки от пустой строки и проверишь, что ошибочная выгрузка сохраняет вчерашний отчёт.

Команды выполняй из корня репозитория. В комплекте Windows это каталог `src`. Для сборки нужен [компилятор C](01-start.md). Для опытов открой новый терминал: после занятия закрой его, чтобы учебные настройки больше не наследовались.

## 1. Три исхода чтения

**Задача.** Настройка `SHOP_LABEL` определяет надпись над отчётом. При отсутствии настройки будем печатать `Daily sales`. Если оператор передал пустую строку, заголовок ему не нужен. Значение из одних пробелов пока сохраним как есть. При ошибке запроса остановимся с кодом `2`.

Сохрани в `label.sak`:

<!-- case: {"env":{"SHOP_LABEL":"Чай 🐈"}} -->
```sakust
import std.env;

func main() -> Int {
    let label = std.env.get("SHOP_LABEL");
    if !label.ok {
        eprint(label.error);
        return 2;
    }
    if !label.found {
        print("Daily sales");
    } else if label.value != "" {
        print(label.value);
    }
    print("007: 120");
    return 0;
}
```

```text
Чай 🐈
007: 120
```

Такой ответ получится с заданным заголовком. В PowerShell выполни:

```powershell
$env:SHOP_LABEL = 'Чай 🐈'
python -m sakust run label.sak
Remove-Item Env:SHOP_LABEL
python -m sakust run label.sak
```

При втором запуске первая строка должна стать `Daily sales`. В Linux с Bash можно передать значение на время одной команды:

```bash
SHOP_LABEL='Чай 🐈' python -m sakust run label.sak
SHOP_LABEL='' python -m sakust run label.sak
env -u SHOP_LABEL python -m sakust run label.sak
```

Старые версии PowerShell при присваивании `''` могут удалить переменную. Чтобы проверить все три состояния на обеих системах, собери программу один раз и запусти её из Python. Сохрани следующий блок в `check_label.py` рядом с `label.sak` и выполни `python check_label.py`.

```python
import os
from pathlib import Path
import subprocess
import sys

exe = Path('build/label.exe').resolve()
subprocess.run([sys.executable, '-m', 'sakust', 'build', 'label.sak', '-o', exe], check=True)
for value, expected in [(None, 'Daily sales\n'), ('', ''), ('Чай 🐈', 'Чай 🐈\n')]:
    env = os.environ.copy()
    env.pop('SHOP_LABEL', None)
    if value is not None:
        env['SHOP_LABEL'] = value
    result = subprocess.run([exe], env=env, capture_output=True, check=True)
    assert result.stdout == (expected + '007: 120\n').encode()
    assert not result.stderr
    print(repr(value), 'OK')
```

После строки `built` увидишь `None OK`, `'' OK` и `'Чай 🐈' OK`. Это проверка точных байтов, включая количество переводов строк.

| Настройка | `ok` | `found` | `value` | Первая строка |
|---|---|---|---|---|
| Отсутствует | `true` | `false` | `""` | `Daily sales` |
| Передана пустой | `true` | `true` | `""` | `007: 120` |
| Передано `Чай 🐈` | `true` | `true` | `"Чай 🐈"` | `Чай 🐈` |
| Вместо имени подставили `SHOP=LABEL` | `false` | `false` | `""` | stdout пуст, причина в stderr |

**Проверь себя.** Убери проверку `found` и используй `label.value == ""` для выбора стандартного заголовка. Какой тест сломается? Второй: для явно пустого значения программа снова напечатает `Daily sales`. Сравнивай `value` только после проверки `ok` и `found`.

## 2. Получи число и проверь его границы

**Условие.** За раз программа может обрабатывать от 1 до 64 частей. Если `SHOP_WORKERS` отсутствует, выбери `4`. Запрети пустую строку, дробные числа, пробелы и выход за границы. Сообщение об ошибке должно содержать имя переменной. Её значение выводить не нужно.

**Решение.** Сохрани его в `workers.sak`. Функция `workers` возвращает `Result<Int, String>`, чтобы вызывающий код сам решал, как показать ошибку.

<!-- case: {"env":{"SHOP_WORKERS":"8"}} -->
```sakust
import std.env;
import std.result;

func workers() -> Result<Int, String> {
    let setting = std.env.get("SHOP_WORKERS");
    if !setting.ok {
        return ::Err("SHOP_WORKERS: " + setting.error);
    }
    if !setting.found {
        return ::Ok(4);
    }
    let parsed = try_parse_int(setting.value);
    if !parsed.ok || parsed.value < 1 || parsed.value > 64 {
        return ::Err("SHOP_WORKERS: expected 1..64");
    }
    return ::Ok(parsed.value);
}

func main() -> Int {
    match workers() {
        Ok(n) {
            print(n);
            return 0;
        }
        Err(reason) {
            eprint(reason);
            return 2;
        }
    }
}
```

```text
8
```

```powershell
$env:SHOP_WORKERS = '8'
python -m sakust run workers.sak
$env:SHOP_WORKERS = '65'
python -m sakust run workers.sak
$LASTEXITCODE
```

При `65` получишь `SHOP_WORKERS: expected 1..64` и код `2`. Проверь ещё `0`, `-1`, `1.5`, ` 4`, `1`, `64`, `+8`. Четыре первых значения отвергаются. Три последних дадут `1`, `64` и `8`: `try_parse_int` допускает ведущий знак. Если нужна запись только цифрами, отдельно проверь каждый байт перед разбором.

**Где вызывать `workers`?** До `parallel_map`. Чтение окружения запрещено внутри исполнителей `parallel_map` и `parallel_serve`. Вычисли настройки один раз перед запуском параллельной части. Так все исполнители получат одинаковые параметры.

## 3. Запусти отчёт из планировщика

У [программы из главы 33](../examples/jsonl_dir.sak) появился отдельный режим `--env`. В обычном режиме пути и JSON Pointer передаются аргументами, значения окружения игнорируются. В новом режиме нужны две настройки: `SAKUST_JSONL_INPUT` с непустым путём каталога и `SAKUST_JSONL_OUTPUT` с путём, оканчивающимся на `.ndjson`. Третья настройка `SAKUST_JSONL_POINTER` необязательна. При пустом или отсутствующем значении в отчёт попадает весь документ.

Сначала проверь опыт на учебных данных. Убедись, что `build/day.ndjson` не нужен для другой задачи. Следующие команды заменят его.

```powershell
python -m sakust build examples/jsonl_dir.sak -o build/report.exe
$env:SAKUST_JSONL_INPUT = (Resolve-Path examples/metrics).Path
$env:SAKUST_JSONL_OUTPUT = Join-Path (Resolve-Path build).Path 'day.ndjson'
$env:SAKUST_JSONL_POINTER = '/value'
.\build\report.exe --env
$LASTEXITCODE
Get-Content $env:SAKUST_JSONL_OUTPUT
```

В Bash:

```bash
python -m sakust build examples/jsonl_dir.sak -o build/report
export SAKUST_JSONL_INPUT="$PWD/examples/metrics"
export SAKUST_JSONL_OUTPUT="$PWD/build/day.ndjson"
export SAKUST_JSONL_POINTER=/value
./build/report --env
echo $?
cat "$SAKUST_JSONL_OUTPUT"
```

При успехе команда отчёта молчит и возвращает `0`. В файле будут три строки:

```jsonl
13.25
-2
8.75
```

**Задача.** Проверь, что ошибка в настройке отбора не испортит уже опубликованные итоги. Сохрани контрольную сумму, измени указатель на `/absent`, запусти программу и проверь сумму снова.

```powershell
$old = (Get-FileHash $env:SAKUST_JSONL_OUTPUT).Hash
$env:SAKUST_JSONL_POINTER = '/absent'
.\build\report.exe --env
$LASTEXITCODE
(Get-FileHash $env:SAKUST_JSONL_OUTPUT).Hash -eq $old
```

**Ответ.** Код `1`, сообщение с `records.jsonl`, `line 1` и `pointer`, сравнение даст `True`. Путь и расширение успешно проверены. Отказ произошёл при чтении первой записи. Если вместо этого назначить выход `day.jsonl`, получишь `2` ещё до чтения каталога. Верни `/value` и путь с `.ndjson`, повтори запуск. При работе по расписанию используй абсолютные пути: рабочая папка задания может отличаться от папки оператора. Запуск с кодом `1` или `2` требует внимания даже при наличии итогового файла — он мог остаться со вчерашнего дня.

## 4. Границы переноса

Windows сравнивает имена переменных без учёта регистра, Linux различает регистр. Пиши имена одинаково во всех местах. На Linux значение с невалидными байтами UTF-8 даёт `ok == false`. В WASI окружение задаёт программа, которая запускает модуль: настройка хост-процесса сама по себе ещё не означает её присутствия в госте. Права на доступ к каталогу тоже нужно передать отдельно. Подробности есть в [справочнике](../docs/reference.ru.md#stdenv).

```bash
python tools/check_course.py --chapter 38
python -m unittest discover -s tests -p test_env.py -v
```

Первая команда соберёт учебные программы с заданными настройками. Вторая проверит, как модуль читает значения, переживает сборку мусора и обрабатывает отказ в последнем файле. Проверка WASI требует Zig и Node.js.

[Глава 37](37-format.md) · [Оглавление](README.md) · [Справочник](../docs/reference.ru.md#stdenv) · [Далее: фоновые задачи](39-tasks.md)
