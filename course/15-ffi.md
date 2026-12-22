# 15. Вызов C на примере пика сигнала

В аудиоредакторе уже есть функция на C. Переписывать обработку отсчётов при каждом изменении оболочки дорого. Согласуем границу: Sakust выбирает байты, C один раз проходит по ним и возвращает число. Соглашение о том, как вызывающая и вызываемая стороны передают значения, называется ABI.

## Сначала посмотри прототип

```powershell
python -m sakust emit-c examples/pcm/main.sak --header
python -m sakust test examples/pcm/main.sak --link-c examples/pcm/peak.c
```

Объявлению `extern func peak16(data: Bytes) -> Int;` соответствует `extern int64_t sakust_ffi_peak16(const uint8_t *, size_t);`. Первый параметр указывает на начало среза, второй хранит его длину в байтах. `size_t` выбирается для целевой платформы. Число отсчётов вдвое меньше длины. Каждый из двух параметров `String` или `Bytes` порождает свою пару «адрес, длина».

Собери пример командой `python -m sakust run --link-c examples/pcm/peak.c lesson.sak`. Для `run` опция стоит перед исходником, потому что последующие параметры передаются самой программе.

<!-- case: {"adapter":"examples/pcm/peak.c"} -->
```sakust
extern func peak16(data: Bytes) -> Int;

func main() {
    let frame = bytes_from([9, 253, 255, 5, 0, 8]);
    print(peak16(slice(frame, 1, 5)));
    print(peak16(bytes_from([0, 128])));
    print(peak16(bytes_from([255])));
}
```

```text
5
32768
-1
```

Внутренний срез начинается по нечётному адресу. [Адаптер](../examples/pcm/peak.c) читает два отдельных байта. `253 + 255 × 256 = 65533`, после вычитания 65536 получается −3. Второй отсчёт равен 5. Пик равен максимуму модулей, то есть 5. Значение `00 80` даёт −32768. Его модуль не помещается в знаковые 16 бит, поэтому промежуточная переменная в C имеет тип `int32_t`. Отрицательный результат −1 обозначает оборванный отсчёт: он не совпадает ни с одним допустимым пиком.

## Контрольная работа. Обработай WAV целиком

Реализуй строгий вариант из главы 14 только для 16-битного PCM. Проверь всё до вызова C. Поддержи неизвестные блоки с выравниванием. Возвращай −1 на неверном файле. Тестовый файл составим из байтов, чтобы понимать назначение каждого поля. Команда запуска та же.

<!-- case: {"adapter":"examples/pcm/peak.c"} -->
```sakust
import std.binary;
extern func peak16(data: Bytes) -> Int;

func peak_wav(b: Bytes) -> Int {
    if len(b) < 12 || slice(b, 0, 4) != encode_utf8("RIFF") ||
       std.binary.u32le(b, 4) != len(b) - 8 || slice(b, 8, 12) != encode_utf8("WAVE") {
        return -1;
    }
    var p = 12;
    var frame = 0;
    var start = -1;
    var size = 0;
    while p < len(b) {
        if len(b) - p < 8 { return -1; }
        let tag = slice(b, p, p + 4);
        let n = std.binary.u32le(b, p + 4);
        p = p + 8;
        let padded = n + n % 2;
        if padded > len(b) - p { return -1; }
        if tag == encode_utf8("fmt ") {
            if frame != 0 || n < 16 || std.binary.u16le(b, p) != 1 { return -1; }
            let channels = std.binary.u16le(b, p + 2);
            let rate = std.binary.u32le(b, p + 4);
            if channels < 1 || channels > 2 || rate == 0 || std.binary.u16le(b, p + 14) != 16 {
                return -1;
            }
            frame = channels * 2;
            if std.binary.u16le(b, p + 12) != frame || std.binary.u32le(b, p + 8) != rate * frame {
                return -1;
            }
        } else if tag == encode_utf8("data") {
            if start >= 0 { return -1; }
            start = p;
            size = n;
        }
        p = p + padded;
    }
    if frame == 0 || start < 0 || size % frame != 0 { return -1; }
    return peak16(slice(b, start, start + size));
}

func sample() -> Bytes {
    let header = encode_utf8("RIFF") + bytes_from([50,0,0,0]) + encode_utf8("WAVE");
    let fmt = encode_utf8("fmt ") + bytes_from([16,0,0,0, 1,0, 1,0, 64,31,0,0,
                                               128,62,0,0, 2,0, 16,0]);
    let junk = encode_utf8("JUNK") + bytes_from([3,0,0,0, 0,128,1,0]);
    let data = encode_utf8("data") + bytes_from([2,0,0,0, 253,255]);
    return header + fmt + junk + data;
}

func test_boundaries() {
    let b = sample();
    assert(peak_wav(b) == 3, "metadata leaked into signal");
    assert(peak_wav(slice(b, 0, len(b) - 1)) == -1, "bad RIFF length");
    let bad = slice(b, 0, 52) + bytes_from([1,0,0,0, 9,0]);
    assert(peak_wav(bad) == -1, "padding is not audio");
}

func main() { print(peak_wav(sample())); }
```

```text
3
```

Проверь расчёт: 12 байт заголовка, 24 байта `fmt `, 12 байт `JUNK` и 10 байт `data` дают 58. В поле размера RIFF записано `58 - 8 = 50`. Байт 52 начинает поле длины `data`. В последней проверке длина становится равна одному, следующий байт служит выравниванием. Размер файла сохраняется, но кадр не заполнен. В `JUNK` намеренно есть `00 80`: ошибочная передача всего тела в C вернула бы пик 32768.

## Правила владения

Срез живёт на время вызова. C не должен менять, освобождать или сохранять его адрес. У строки в конце среза может находиться следующий символ, поэтому `strlen` не годится. Не вызывай Sakust обратно из адаптера. Если внешняя библиотека хранит данные дольше вызова, создай в C свою копию и определи, кто её освобождает.

Для `extern` разрешены скалярные результаты `Int`, `Float`, `Bool` или `Unit`. Коллекции и управляемые результаты не передаются через эту границу. Сгенерированные прототипы компилятор включает в подключённые `.c`. Измени в копии адаптера результат с `int64_t` на `double`: сборка должна завершиться ошибкой. Проверка типов не проверяет длины циклов в самом C. См. [тесты для MSVC, GCC и WASI](../tests/test_ffi.py).

[Далее: чтение сгенерированного C и измерения](16-compiler.md)
