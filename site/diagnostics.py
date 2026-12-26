"""Build repair exercises from the same rejected programs as tools/check_course.py."""

from dataclasses import dataclass
import json
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'tools')]
from check_course import chapters, examples, require
from sakust.compiler import compile_source_file
from sakust.source import CompileError


@dataclass(frozen=True)
class Exercise:
    chapter: int
    example: int
    reject: int
    context: tuple[int, int]  # Lines before and after the changed line.
    title: str
    prompt: str
    choices: tuple[tuple[str, str] | None, ...]  # None inserts the original at this position.
    reason: str


EXERCISES = (
    Exercise(29, 1, 3, (2, 4), 'Значение внутри варианта',
             'Вариант Value хранит целое число. Как вернуть это число в виде строки?',
             (('Value(n) { return n; }', 'Здесь n имеет тип Int. Проверь тип результата describe.'),
              None,
              ('Value { return str(n); }', 'Переменная n должна получить значение из варианта Value в начале ветки.')),
             'Ветка Value(n) даёт имя n числу внутри варианта. Вызов str(n) превращает число в строку для describe.'),
    Exercise(32, 3, 1, (1, 3), 'Нет цены на полке',
             'Цена может отсутствовать. Как объявить missing, если запасная цена равна 17 копейкам?',
             (('let missing: Int = ::None;', 'Обычное целое число не имеет варианта None.'),
              ('let missing: Option<String> = ::None;', 'Значение по умолчанию в unwrap_or должно иметь тот же тип, что и цена. Посмотри на 17.'),
              None),
             'В ::None нет значения, по которому можно вывести тип. Аннотация Option<Int> указывает тип цены. Если цены нет, unwrap_or вернёт целое число 17.'),
    Exercise(39, 1, 2, (5, 1), 'Аргумент фоновой задачи',
             'Как передать число 21 функции twice, чтобы она удвоила его в фоновой задаче?',
             (None,
              ('task_start("21", twice)', 'Кавычки делают 21 строкой. Сверь тип аргумента с параметром n.'),
              ('task_start(21, twice(21))', 'Второй аргумент должен указывать, какую функцию запустить. Скобки вызывают её сразу.')),
             'Функция twice принимает одно целое число. task_start передаёт ей 21 и запускает её в фоне. Массив [21] нельзя разделять между задачами.'),
    Exercise(46, 1, 2, (3, 0), 'Сумма превышений',
             'Как накопить в sum сумму всех превышений лимита?',
             (('(total, extra) => total > extra', 'Сравнение даёт Bool. Начальное значение суммы равно 0 и имеет тип Int.'),
              ('(total, extra, i) => total + extra', 'Свёртка передаёт накопленное значение и текущий элемент. Индекса среди аргументов нет.'),
              None),
             'Первый параметр получает накопленную сумму, второй — очередное превышение. На каждом шаге array_fold запоминает их сумму. Для пустого массива остаётся начальный ноль.'),
    Exercise(47, 1, 1, (4, 1), 'Выбор полей по индексу',
             'В indices хранятся номера выбранных столбцов. Как получить для каждого номера одно строковое поле?',
             (('i => indices[i]', 'В indices лежат целые номера. Строки хранятся в другом массиве.'),
              None,
              ('i => [fields[i]]', 'Внешние квадратные скобки упакуют строку в массив из одного элемента.')),
             'Лямбда получает номер i из indices. Выражение fields[i] возвращает одну строку. Из этих строк array_map собирает массив в заданном порядке.'),
    Exercise(49, 1, 1, (3, 1), 'Стоимость в ценнике',
             'Как вставить в строку стоимость трёх товаров по 120 рублей?',
             (None,
              ('{count * str(price)}', 'Умножать можно числа одного типа. Вызов str уже превратил цену в текст.'),
              ('{print(count * price)}', 'Вызов print выводит число и возвращает Unit. Полю нужно само число.')),
             'Сначала перемножаются два Int. Интерполяция превращает результат 360 в текст и ставит его перед знаком рубля.'),
    Exercise(50, 2, 1, (1, 3), 'Результат разбора JSON',
             'Как сохранить результат разбора, чтобы следующая строка могла проверить doc.ok?',
             (('let doc: String = std.json.parse(text);', 'Функция parse возвращает структуру с полями ok, value, offset и error.'),
              ('let doc = std.json.parse(0);', 'Парсеру нужен исходный текст. Целое число передать ему нельзя.'),
              None),
             'Функция parse возвращает структуру std.json.Result. Проверь поле ok и сохрани offset при ошибке. Оператор ? принимает перечисления из std.result и std.option.'),
    Exercise(51, 3, 1, (3, 1), 'Ускоренная выдача',
             'В Present(flag) лежит Bool. Как вернуть включённый самовывоз с этим значением express?',
             (('return ::Ok(::On(0));', 'Вариант On принимает логическое значение. Число 0 имеет тип Int.'),
              None,
              ('return ::Ok(flag);', 'Внутри Ok нужен вариант Pickup. Флаг сам по себе имеет тип Bool.')),
             'Вариант On(flag) хранит выбор клиента, включая false. Внешний Ok сообщает, что запрос принят.'),
    Exercise(52, 1, 2, (2, 2), 'Сложение на границе U8',
             'Счётчик достиг 255. Как увеличить его на единицу и сохранить точный результат в Int?',
             (('to_u16(maximum) + 1', 'Для to_u16 нужно значение Int. Переменная maximum имеет тип U8.'),
              ('to_int(maximum) + maximum', 'У сложения разные типы операндов. К тому же прибавить нужно единицу.'),
              None),
             'Сначала to_int расширяет значение 255. Сложение выполняется в Int и даёт 256. Если расширить только готовую сумму, переполнение произойдёт раньше.'),
)


def check_error(path, code):
    path.write_text(code, encoding='utf-8', newline='\n')
    try:
        compile_source_file(path)
    except CompileError as error:
        return error.message
    return None


def build_exercises():
    pages, tasks = chapters(), []
    with tempfile.TemporaryDirectory(prefix='sakust-diagnostics-') as directory:
        for task in EXERCISES:
            page = pages[task.chapter - 1]
            label, source, _, options = list(examples(page))[task.example - 1]
            correct, broken, message = options['reject'][task.reject - 1]
            require(source.count(correct) == 1 and broken and '\n' not in correct + broken,
                    f'{label}: expected one single-line replacement')
            path = Path(directory) / (label + '.sak')
            actual = check_error(path, source.replace(correct, broken))
            require(actual == message, f'{label}: expected {message!r}, got {actual!r}')
            choices = [choice or (correct, '') for choice in task.choices]
            require(len(choices) == 3 and task.choices.count(None) == 1 and
                    len({broken, *(code for code, _ in choices)}) == 4, f'{label}: expected three distinct fixes')
            for code, _ in choices:
                error = check_error(path, source.replace(correct, code))
                require((code == correct) == (error is None), f'{label}: unexpected result for {code!r}: {error}')
            start = source.index(correct)
            line = source.count('\n', 0, start) + 1
            before, after = task.context
            lines = source.splitlines()
            excerpt = '\n'.join(lines[max(0, line - 1 - before):line + after])
            left, right = excerpt.split(correct)
            tasks.append(dict(id=f'fix-{task.chapter:02}', chapter=task.chapter, example=task.example, line=line,
                              left=left, broken=broken, right=right, message=message, choices=choices,
                              answer=task.choices.index(None), title=task.title, prompt=task.prompt, reason=task.reason))
    return tasks


if __name__ == '__main__':
    print(json.dumps(build_exercises()))
