# 14. Как прочитать WAV без предположения о 44 байтах

Файл WAV может содержать метаданные, дополнительные блоки и нулевые байты. Используем `Bytes`. У `String` другие гарантии: корректный UTF-8 без нулевого байта. Попытка декодировать весь звук как текст закончится ошибкой или неверной интерпретацией.

```sakust
import std.binary;

func main() {
    let field = bytes_from([128, 187, 0, 0]);
    print(std.binary.hex(field));
    print(std.binary.u32le(field, 0));
    print(std.binary.u16be(field, 0));
    print(try_decode_utf8(field).ok);
}
```

```text
80bb0000
48000
32955
false
```

В little-endian первый байт младший: `128 + 187 × 256 = 48000`. В big-endian первые два байта дают `128 × 256 + 187 = 32955`. Одинаковые байты и разный порядок дают разные числа. Для RIFF/WAVE используем младший байт первым.

## Разметь файл на бумаге

| Смещение | Размер | Содержание |
|---:|---:|---|
| 0 | 4 | ASCII `RIFF` |
| 4 | 4 | Длина остальной части файла, то есть `len(b) - 8` |
| 8 | 4 | ASCII `WAVE` |
| 12 и далее | переменный | Заголовок блока, полезные данные, выравнивание |

У блока есть метка из четырёх байт, длина `n` из четырёх байт и `n` байт данных. Для нечётного `n` перед следующим блоком идёт дополнительный байт. Его нет в `n`. Поэтому после заголовка смещайся на `n + n % 2`. Для `JUNK` с `n = 3` получаем `8 + 3 + 1 = 12`. Пропуск ровно 44 байт с начала файла здесь уже не работает.

## Задача. Пропусти незнакомый блок

Пусть вход начинается сразу с последовательности блоков. Верни байтовое смещение первого `data`. При неполном заголовке, теле или выравнивании верни −1. Не обращайся к данным до проверки доступной длины.

```sakust
import std.binary;

func locate(b: Bytes) -> Int {
    var pos = 0;
    while pos < len(b) {
        if len(b) - pos < 8 { return -1; }
        let tag = slice(b, pos, pos + 4);
        let n = std.binary.u32le(b, pos + 4);
        pos = pos + 8;
        let padded = n + n % 2;
        if padded > len(b) - pos { return -1; }
        if tag == encode_utf8("data") { return pos; }
        pos = pos + padded;
    }
    return -1;
}

func main() {
    let junk = encode_utf8("JUNK") + bytes_from([3,0,0,0, 65,66,67,0]);
    let data = encode_utf8("data") + bytes_from([2,0,0,0, 0,128]);
    print(locate(junk + data));
    print(locate(junk + slice(data, 0, 9)));
    print(locate(slice(junk, 0, 11)));
}
```

```text
20
-1
-1
```

Первый блок занял 12 байт. Ещё 8 байт занимает заголовок `data`. Второй запуск обещает два байта звука и даёт один. Третий обрывается на выравнивании. Каждый успешный проход прибавляет хотя бы 8, даже при пустом блоке. Этот поиск останавливается на `data` и не проверяет остаток файла. Инспектор должен пройти до конца.

## Проверь параметры PCM

В [wav_info.sak](../examples/wav_info.sak) найди ветку `fmt ` с пробелом на конце. Программа принимает один `fmt `, один `data`, код формата 1, один или два канала, 8 или 16 бит. Положительная частота измеряется в кадрах в секунду. В одном кадре лежит по одному отсчёту каждого канала. Для стерео 16 бит размер кадра `2 × 16 / 8 = 4` байта. При 48 000 Гц это 192 000 байт в секунду. Поле `data` длиной 12 байт содержит 3 кадра. При 13 байтах последний кадр оборван, даже если есть байт выравнивания.

```powershell
python -c "import wave; w=wave.open('sample.wav','wb'); w.setparams((2,2,48000,0,'NONE','PCM')); w.writeframes(bytes(12)); w.close()"
python -m sakust run examples/wav_info.sak -- sample.wav
python -m unittest discover -s tests -p test_bytes.py -k wav -v
```

Ожидай `channels=2 rate=48000 bits=16 frames=3`. [Тест](../tests/test_bytes.py) использует независимый модуль `wave` и добавляет блок с нечётным размером вручную. Сверь [правила RIFF](https://learn.microsoft.com/en-us/windows/win32/xaudio2/resource-interchange-file-format--riff-) и [поля WAVEFORMATEX](https://learn.microsoft.com/en-us/windows/win32/api/mmreg/ns-mmreg-waveformatex). Для чтения многогигабайтного звука понадобится другой интерфейс: `try_read_bytes` целиком загружает файл.

[Далее: передадим отсчёты в C](15-ffi.md)
