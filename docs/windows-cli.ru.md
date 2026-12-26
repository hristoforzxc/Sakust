# Переносной Sakust для Windows x64

Распакуй архив целиком. В общем комплекте Windows открой папку `cli`. Для переноса на другой компьютер скопируй вместе `sakust.exe`, `runtime`, `START.ru.txt` и `SHA256SUMS`. Можно переименовать родительскую папку. Отдельно устанавливать Python и добавлять каталоги в `PATH` не нужно.

## Первый проект

Открой PowerShell в папке с `sakust.exe`. Выбери свободное имя для папки проекта рядом с комплектом.

```powershell
.\sakust.exe --version
.\sakust.exe init ..\hello
.\sakust.exe check ..\hello
.\sakust.exe fmt --check ..\hello
.\sakust.exe emit-c ..\hello -o ..\hello\main.c
```

Редактируй `..\hello\src\main.sak`. Команда `fmt` записывает исправления, а `fmt --check` только проверяет форматирование. Если исходный файл содержит опечатку, `check` может предложить близкое имя из текущей области видимости. Для вывода в JSON добавь `--json`.

Для нативных `run`, `build` и `test` нужны Visual Studio Build Tools с компонентом «Разработка классических приложений на C++», MSVC x64 и Windows SDK. Пакет CLI не содержит эти инструменты. Чтобы запустить приложение и собрать отдельный файл, выполни

```powershell
.\sakust.exe run ..\hello
.\sakust.exe build ..\hello -o ..\hello\hello.exe
..\hello\hello.exe
```

## VS Code

Установи [расширение Sakust](../editors/vscode/README.md) из файла VSIX. Открой пользовательские настройки, найди `sakust.serverPath` и вставь полный путь к `sakust.exe` без кавычек и аргументов. Перезагрузи окно VS Code. Открой `main.sak`, поставь курсор внутри скобок `print(...)` и нажми Ctrl+Shift+Пробел. Если перенесёшь папку, обнови путь и снова перезагрузи окно.

## Сборка архива без сети

Выполняй команды из корня исходников на Windows x64. Для упаковки понадобятся MSVC, Windows SDK, Python 3.11 или новее с `pip` и `setuptools` версии от 70.1, а также [архив CPython 3.14.11 для встраивания](https://www.python.org/ftp/python/3.14.11/python-3.14.11-embed-amd64.zip). Сохрани архив без распаковки в `build`. Упаковщик сверит его SHA-256 до чтения содержимого. Ожидаемая сумма записана в [windows_cli.py](../tools/windows_cli.py).

```powershell
$version = python -c "from sakust import __version__; print(__version__)"
$wheel = "dist/sakust-$version-py3-none-any.whl"
$runtime = 'build/python-3.14.11-embed-amd64.zip'
$archive = "dist/sakust-$version-cli-windows-x64.zip"
python -m pip wheel . --no-deps --no-index --no-build-isolation --wheel-dir dist
if ($LASTEXITCODE) { throw 'Ошибка сборки wheel' }
python tools/windows_cli.py $wheel $runtime -o $archive
if ($LASTEXITCODE) { throw 'Ошибка сборки CLI' }
Get-FileHash -LiteralPath $archive -Algorithm SHA256
```

Сборщик сверяет все файлы пакета `sakust` в wheel с исходниками и собирает пусковой файл с MSVC. Он фиксирует порядок файлов и метаданные ZIP, затем распаковывает временную копию и запускает проверки. Существующий ZIP не перезаписывается. Для проверки повторяемости собери второй ZIP под другим именем с теми же исходниками, версиями инструментов и CPython. Сравни SHA-256 архивов.

## Включение CLI в общий комплект Windows

Собери wheel и ZIP по инструкции выше. Для общего комплекта нужны чистая рабочая копия Git, зависимости книги, расширение VSIX и решения из `tools/check_course.py --export build/solutions`. Подготовка описана в [README](../README.md). Если собран практикум в `build/academy`, выполни в том же окне PowerShell

```powershell
$vsix = "editors/vscode/sakust-$version.vsix"
python tools/windows_kit.py build dist/windows-x64 $wheel $vsix build/solutions --academy build/academy --cli $archive
if ($LASTEXITCODE) { throw 'Ошибка сборки комплекта Windows' }
.\dist\windows-x64\cli\sakust.exe --version
```

Флаги независимы. Без `--academy build/academy` комплект собирается без практикума. Без `--cli $archive` в нём не будет переносного компилятора. Выбери свободные имена и для папки `dist/windows-x64`, и для файла `dist/windows-x64.zip`.

Сборщик сверяет файлы CLI с исходниками и wheel, проверяет состав и контрольные суммы CPython, инструкцию и `SHA256SUMS`. Он повторно собирает `sakust.exe` и побайтно сравнивает его с файлом из архива. Для обеих сборок используй одинаковые версии MSVC и Windows SDK. После проверки сборщик помещает содержимое ZIP в `cli/` вместе с отдельным `cli/SHA256SUMS`. Из распакованной копии итогового архива он проверяет версию, команды компилятора и сборку нативной программы.

## Проверка распакованного комплекта

Запускай проверку на свежей копии из доверенного архива. Для примера подойдёт собранный выше `$archive`. Выбери новый каталог назначения.

```powershell
Expand-Archive -LiteralPath $archive -DestinationPath 'build/portable-check'
python tools/check_windows_cli.py build/portable-check --version $version --native
```

Проверка сравнивает каждый файл с `SHA256SUMS` до и после запуска. Дополнительные файлы тоже считаются расхождением, поэтому храни свои проекты вне каталога с `sakust.exe`. Затем утилита проверяет работу из другого каталога с кириллицей и пробелами при отсутствии Python в `PATH`. Она проверяет ввод UTF-8, диагностику, подсказки аргументов в LSP, форматирование, вывод C и перенос пакета. Флаг `--native` добавляет сборку, выполнение программы и запуск теста через MSVC. В ветке разработки также проверяются [прямые вызовы библиотеки с состоянием](../examples/chat_sync/README.md#сессия-внутри-приложения), повторная доставка, откат и восстановление сессии. Для проверки без MSVC опусти этот флаг.
