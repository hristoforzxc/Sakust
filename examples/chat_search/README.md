# Поиск по истории из Python, Java, Rust и C++

В существующем приложении можно заменить одну операцию. В этом проекте Sakust ищет сообщения, а окно, ввод и хранение данных остаются у вызывающего приложения. Команды ниже рассчитаны на исходники ветки `main` после выпуска 0.3.0. Нужны Python 3.11 или новее и компилятор C11. На Windows подойдёт MSVC x64 с Windows SDK, на Linux — GCC или Clang.

## Собери библиотеку

В корне репозитория выполни

```sh
python -m sakust test examples/chat_search
python -m sakust lib examples/chat_search --export first --export recent --python --rust --java
cd examples/chat_search/build
```

В Windows появятся `chat_search.dll`, `chat_search.lib` и `chat_search.h`. В Linux — `libchat_search.so` и `libchat_search.h`. В обоих случаях генерируются `chat_search.py`, `chat_search.rs` и `SakustChatSearch.java`. Дальше выполняй команды в каталоге `build`. Для работы с архивом из каталога пакетов можно вместо пути `examples/chat_search` передать папку после `sakust fetch chat_search@0.1.0 -o chat_search`.

## Вызови функцию из Python

Сохрани этот код как `demo.py` рядом с библиотекой и запусти `python demo.py`.

```python
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import chat_search

with TemporaryDirectory() as folder:
    path = Path(folder) / 'переписка.txt'
    path.write_bytes('чай с мятой\nкофе\nгорячий чай\nчай с лимоном'.encode())
    found = json.loads(chat_search.recent(str(path), 'чай', 2))
    print(found)
    assert found == ['чай с лимоном', 'горячий чай']
    assert chat_search.first('☕ в 17:00', '17') == 7
    try:
        chat_search.recent(str(path), '', 101)
    except chat_search.SakustError as error:
        assert error.status == 3
        print(error)
```

`first` возвращает байтовое смещение UTF-8 от нуля, `-1` при отсутствии подстроки и `0` для пустого запроса. `recent` читает обычный текст UTF-8 без нулевых байтов. Одно сообщение занимает одну строку длиной до 65 536 байт без перевода строки. Поиск чувствителен к регистру. Пустой запрос находит все строки. Результат — JSON-массив последних совпадений, начиная с самого нового. Ограничение от 1 до 100 относится к числу сохранённых совпадений. Функция доходит до конца файла и сообщает о повреждённых строках даже после заполнения буфера.

Формат файла здесь отличается от JSON Lines в [приложении «Беседы»](../inbox/README.md). Если нужен поиск по отдельному сообщению из базы или JSON, передай его текст в `first`.

## Вызови функцию из Java

Понадобится 64-разрядный JDK 22 или новее. Сохрани `Demo.java` рядом с `SakustChatSearch.java`. Программа запишет три строки во временный файл, найдёт две и удалит файл после закрытия библиотеки.

```java
import java.nio.file.Files;
import java.nio.file.Path;
import sakust.bindings.SakustChatSearch;

public final class Demo {
    public static void main(String[] args) throws Exception {
        Path file = Files.createTempFile("history-", ".txt");
        try (var search = new SakustChatSearch(Path.of(System.mapLibraryName("chat_search")))) {
            Files.writeString(file, "чай с мятой\nкофе\nгорячий чай");
            if (search.first("☕ в 17:00", "17") != 7) throw new AssertionError();
            String found = search.recent(file.toString(), "чай", 2);
            if (!found.equals("[\"горячий чай\",\"чай с мятой\"]")) throw new AssertionError(found);
            System.out.write((found + "\n").getBytes(java.nio.charset.StandardCharsets.UTF_8));
            System.out.flush();
        } finally {
            Files.deleteIfExists(file);
        }
    }
}
```

Скомпилируй оба файла вместе. Флаг `-d .` поместит класс в каталог пакета. Разрешай нативные вызовы только для доверенного кода.

```sh
javac --release 22 -encoding UTF-8 -d . SakustChatSearch.java Demo.java
java --enable-native-access=ALL-UNNAMED -cp . Demo
```

Ошибку `SakustChatSearch.CallException` можно перехватить и проверить её поле `status`. Один экземпляр библиотеки можно передавать нескольким потокам Java. После выхода из `try` методы этого экземпляра становятся недоступны.

## Вызови функцию из Rust

Сохрани `demo.rs` рядом с `chat_search.rs`.

```rust
#[allow(dead_code)]
mod chat_search;

fn main() -> Result<(), String> {
    let offset = chat_search::first("☕ в 17:00", "17")?;
    assert_eq!(offset, 7);
    println!("{offset}");
    Ok(())
}
```

В Windows из консоли разработчика x64 запусти

```powershell
rustc --edition=2021 demo.rs -L native=. -l dylib=chat_search -o demo.exe
.\demo.exe
```

В Linux путь к библиотеке задаётся при компоновке и при запуске

```sh
rustc --edition=2021 demo.rs -L native=. -l dylib=chat_search -o demo
LD_LIBRARY_PATH="$PWD" ./demo
```

## Подключи к C или C++

Сохрани `demo.cpp`. Буфер с результатом `recent` принадлежит вызывающему коду. Освободи его функцией из той же библиотеки. Полный пример с проверкой времени жизни буфера есть в [тестах](../../tests/test_library.py).

```cpp
#ifdef _WIN32
#include "chat_search.h"
#else
#include "libchat_search.h"
#endif
#include <cstdio>
#include <cstring>

int main(int argc, char **argv) {
    if (argc != 2) return 2;
    sakust_buffer answer = {};
    int32_t status = sakust_chat_search_recent(argv[1], std::strlen(argv[1]), "tea", 3, 2, &answer);
    if (status != SAKUST_OK) {
        std::fprintf(stderr, "%s\n", sakust_chat_search_last_error());
        return 1;
    }
    std::fwrite(answer.data, 1, answer.length, stdout);
    std::putchar('\n');
    sakust_chat_search_buffer_free(&answer);
    return 0;
}
```

В Windows из консоли разработчика x64 выполни `cl /nologo /EHsc demo.cpp chat_search.lib`, затем `.\demo.exe messages.txt`. В Linux скомпилируй `c++ demo.cpp -L. -lchat_search -o demo` и запусти `LD_LIBRARY_PATH="$PWD" ./demo messages.txt`. Файл `messages.txt` должен существовать. Используй путь в кодировке UTF-8. В примере на Windows удобнее передать имя из ASCII.

[Типы, коды возврата и ограничения ABI](../../docs/reference.ru.md#нативные-библиотеки)
