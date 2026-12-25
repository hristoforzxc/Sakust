## С чего начать

[Открой первую программу](https://hristoforzxc.github.io/Sakust/play.html#sample-01-start-1.sak), нажми «Запустить» и замени `7` на `8`. Попробуй ещё раз. Для этого достаточно браузера.

## Что скачать

| Файл | Что внутри и как запустить |
| --- | --- |
| `sakust-0.3.0-windows-x64.zip` | Полный комплект для Windows x64. Распакуй целиком, открой `START.ru.txt`. В `bin` лежат 22 готовые программы, в `cli` находится компилятор, в `academy` есть курс с редактором. |
| `sakust-0.3.0-academy.zip` | Автономный курс. Распакуй и открой `index.html`. Компиляция и запуск примеров в `play.html` работают без интернета. |
| `sakust-0.3.0-cli-windows-x64.zip` | Переносная командная строка. Оставь `runtime` рядом с `sakust.exe` и выполни `.\sakust.exe --version` в PowerShell. |
| `sakust-0.3.0.vsix` | Расширение VS Code. Выбери **Extensions: Install from VSIX** и укажи абсолютный путь к `sakust.exe` в **Sakust: Server Path**. |
| `sakust-0.3.0-py3-none-any.whl` | Пакет для Python 3.11 или новее. Установи командой `python -m pip install ./sakust-0.3.0-py3-none-any.whl`. |
| `sakust-0.3.0-source.zip` | Исходники именно этой версии. |
| `sakust-0.3.0-benchmarks.json` и `sakust-0.3.0-words.json` | Исходные результаты пяти вычислительных задач и трёх тестов подсчёта слов. [Методика и ограничения](https://github.com/hristoforzxc/Sakust/blob/v0.3.0/benchmarks/README.md). |

Скачай `SHA256SUMS` со страницы выпуска рядом с выбранным архивом. Список внутри комплекта проверяет отдельные файлы после распаковки. В PowerShell из папки загрузки выполни `Get-FileHash .\sakust-0.3.0-windows-x64.zip -Algorithm SHA256` и сравни хеш со строкой этого файла в `SHA256SUMS`. Для другого архива подставь его имя.

## Что изменилось

- В [курсе](https://hristoforzxc.github.io/Sakust/course.html) 51 глава и 131 пример. В браузере можно менять и запускать 85 примеров, решать пять задач с 50 проверками и скачивать WebAssembly. Остальные примеры требуют нативных функций или файлов проекта.
- [Глава 51](https://hristoforzxc.github.io/Sakust/51-json-patch.html) показывает, как различать пропущенное поле, явный `null` и переданное значение в JSON. Готовую программу `bin\profile_patch.exe` можно проверить командой `'{}' | .\bin\profile_patch.exe`. Ожидаемый ответ `{"action":"keep"}`.
- В VS Code и браузере появились подсказки по параметрам функций и исправления опечаток. Вызови подсказку сочетанием Ctrl+Shift+Space. В VS Code нажми Ctrl+. на подчёркнутом имени, чтобы увидеть доступные исправления.
- При срабатывании `assert` программа печатает имя файла или путь модуля, строку и столбец. Путь к локальному каталогу сборки в сообщение не попадает.

Переносной CLI выполняет `check`, `fmt`, `emit-c` и `lsp` без отдельно установленного Python. Для нативных `build`, `run` и `test` в Windows нужны MSVC x64 и Windows SDK из Visual Studio Build Tools. [Установка и первый проект](https://github.com/hristoforzxc/Sakust/blob/v0.3.0/docs/windows-cli.ru.md).
