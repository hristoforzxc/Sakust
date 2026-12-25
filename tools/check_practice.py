"""Самопроверка пяти программ Sakust на своём компьютере."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import json
from pathlib import Path
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sakust.compiler import build_executable, compile_source_file
from sakust.native import NativeCompilerError, executable_path
from sakust.project import ProjectError
from sakust.source import CompileError


TIMEOUT = 3
OUTPUT_LIMIT = 32768


@dataclass(frozen=True)
class Case:
    label: str
    data: str
    # A missing result requests exit 1, no stdout and a diagnostic on stderr.
    result: str | None = None
    diagnostic: str = ''
    record: int = 0


@dataclass(frozen=True)
class Exercise:
    title: str
    rule: str
    hint: str
    cases: tuple[Case, ...]


EXERCISES = {
    'cart': Exercise(
        'Каждая пятая книга в подарок',
        'Введи количество и цену одной книги, оба целые от 0 до 1000000 включительно. '
        'За каждую полную пятёрку вычти цену одной книги. Выведи сумму к оплате.',
        'Число бесплатных книг равно целой части от деления количества на пять.',
        (
            Case('Четыре книги без скидки', '4 120', '480'),
            Case('Первая полная пятёрка', '5 120', '480'),
            Case('Две пятёрки с остатком', ' 12\t30\n', '300'),
            Case('Пустая корзина', '0 350', '0'),
            Case('Верхняя граница', '1000000 1000000', '800000000000'),
            Case('Цена ниже нуля', '3 -1'),
            Case('Слишком много книг', '1000001 1'),
            Case('Нет цены', '5'),
            Case('Лишнее поле', '5 12 1'),
            Case('Количество записано словом', 'пять 12'),
        ),
    ),
    'threshold': Exercise(
        'Замеры на границе порога',
        'Первое целое число задаёт порог. Выведи три строки. Сначала массив замеров, '
        'которые больше порога или равны ему, через запятую в квадратных скобках без пробелов. '
        'Затем результаты array_any и array_all для того же условия.',
        'Сравни предикаты в array_filter, array_any и array_all. На пустом массиве any даёт false, all даёт true.',
        (
            Case('Один замер на границе', '200 200', '[200]\ntrue\ntrue'),
            Case('Порядок и повторы', '5 9 2 5 5 1 7', '[9,5,5,7]\ntrue\nfalse'),
            Case('Только порог', '7', '[]\nfalse\ntrue'),
            Case('Все замеры ниже порога', '12\t1\n2', '[]\nfalse\nfalse'),
            Case('Отрицательные числа', '-4 -3 -4 0', '[-3,-4,0]\ntrue\ntrue'),
            Case('Нет порога', ''),
            Case('Ошибочный замер в конце', '5 7 x'),
            Case('Число выходит за пределы Int', '1 9223372036854775808'),
        ),
    ),
    'words': Exercise(
        'Словарь частых слов',
        'Первый токен задаёт положительную целую минимальную частоту. Среди следующих слов '
        'выбери те, чья частота не меньше минимума. Выведи число разных выбранных слов, '
        'затем каждое слово и его частоту через пробел в порядке первого появления. Сохраняй регистр и пунктуацию.',
        'Начни подсчёт со второго токена. Сначала накопи все частоты, затем выбери слова в порядке ключей Map.',
        (
            Case('Частота ровно два', '2 чай сок чай', '1\nчай 2'),
            Case('Порядок первого появления', '2 я он он я я все', '2\nя 3\nон 2'),
            Case('Регистр и пунктуация', '1 Дом\tдом\nДом! Дом', '3\nДом 2\nдом 1\nДом! 1'),
            Case('Число среди слов', '2 2 2 1', '1\n2 2'),
            Case('Ничего не выбрано', '3 a b a', '0'),
            Case('Только минимум', '1', '0'),
            Case('Нет минимума', ' \n'),
            Case('Нулевой минимум', '0 текст'),
            Case('Отрицательный минимум', '-1 текст'),
            Case('Дробный минимум', '1.5 текст'),
        ),
    ),
    'records': Exercise(
        'Каталог из CSV',
        'Каждая запись без заголовка содержит три поля CSV — непустой номер, название и признак да или нет. '
        'Напечатай компактный JSON-массив названий с признаком да. Пустое название допустимо. '
        'Проверь также отброшенные записи. Начинай сообщение об ошибке с «Запись N. », считая с единицы.',
        'Разбери CSV через std.csv.parse. Проверь поля до фильтрации. Собери названия через std.json.quote и печатай один раз.',
        (
            Case('Отбор по третьему полю', '01,Снег,нет\n02,Дождь,да', '["Дождь"]'),
            Case('Запятая, кавычки и перевод строки', '1,"a,b",да\r\n2,"слово ""да""\nтут",да',
                 '["a,b","слово \\"да\\"\\nтут"]'),
            Case('Пустое название и повторы', 'x,,да\ny,Кот,да\nz,Кот,да', '["","Кот","Кот"]'),
            Case('Все скрыты', '1,Снег,нет', '[]'),
            Case('Пустой каталог', '', '[]'),
            Case('Пустой номер скрытой записи', '1,Лес,да\n,Дом,нет', record=2),
            Case('Неизвестный признак', '1,Лес,ДА', record=1),
            Case('Не хватает поля', '1,Лес,да\n2,Дом', record=2),
            Case('Лишнее поле', '1,Лес,нет,0', record=1),
            Case('Номер записи после переноса строки', '1,"Лес\nи дом",да\n2,"без конца', record=2),
        ),
    ),
    'release': Exercise(
        'Повторный номер заказа',
        'Сохрани проверки исходного release.sak. После сверки каждой пары и разбора положительного количества, '
        'до сложения, отклони повтор номера заказа. Для повтора выведи «Запись N. Повтор номера из записи M.», '
        'где M — первое появление. Номера сравнивай как текст. При успехе напечатай JSON с rows и units.',
        'Запоминай в Map<String, Int> первый номер записи для каждого ключа. Проверь has до присваивания и сложения.',
        (
            Case('Повтор через одну запись', 'a,2,a,2\nb,5,b,5\na,3,a,3',
                 diagnostic='Запись 3. Повтор номера из записи 1.'),
            Case('Два разных номера с ведущими нулями', '007,2,007,2\n7,03,7,03', '{"rows":2,"units":5}'),
            Case('Номер с запятой и разный регистр', '"a,b",1,"a,b",1\nA,4,A,4\na,1,a,1', '{"rows":3,"units":6}'),
            Case('Максимальная сумма', 'x,9223372036854775806,x,9223372036854775806\ny,1,y,1',
                 '{"rows":2,"units":9223372036854775807}'),
            Case('Первое появление во второй записи', 'x,1,x,1\n"я\nтут",2,"я\nтут",2\ny,1,y,1\n"я\nтут",2,"я\nтут",2',
                 diagnostic='Запись 4. Повтор номера из записи 2.'),
            Case('Повтор до переполнения', 'a,9223372036854775807,a,9223372036854775807\na,1,a,1',
                 diagnostic='Запись 2. Повтор номера из записи 1.'),
            Case('Сверка количества до поиска повтора', 'a,1,a,1\na,2,a,02', diagnostic='Запись 2. Запись количества изменилась.'),
            Case('Потерян ведущий ноль', '01,1,1,1', diagnostic='Запись 1. Номер заказа пуст или изменён.'),
            Case('Количество равно нулю', 'x,0,x,0', diagnostic='Запись 1. Нужно положительное целое количество.'),
            Case('Переполнение при разных номерах', 'a,9223372036854775807,a,9223372036854775807\nb,1,b,1',
                 diagnostic='Запись 2. Сумма не помещается в Int.'),
            Case('Неверный CSV', '1,"x', diagnostic='Запись 1. Проверьте кавычки CSV.'),
            Case('Пустая отгрузка', '', diagnostic='Добавьте хотя бы один заказ.'),
        ),
    ),
}


def quoted(text: str) -> str:
    return json.dumps(text if len(text) <= 240 else text[:240] + '…', ensure_ascii=False)


def expectation(case: Case) -> str:
    if case.result is not None:
        return 'stdout ' + quoted(case.result + '\n')
    if case.record:
        return f'код 1, пустой stdout, stderr начинается с «Запись {case.record}. » и содержит причину'
    if case.diagnostic:
        return 'код 1, пустой stdout, stderr ' + quoted(case.diagnostic + '\n')
    return 'код 1, пустой stdout и объяснение в stderr'


def show(name: str) -> None:
    task = EXERCISES[name]
    print(task.title)
    print(task.rule)
    print('Исходник', f'site/lab/{name}.sak')
    print('При успехе нужны код 0, пустой stderr и перевод строки после результата.')
    print('Вход и выход записаны в кавычках. Символы \\n и \\t обозначают перенос строки и табуляцию.')
    for i, case in enumerate(task.cases, 1):
        print(f'{i}. {case.label}\n   stdin {quoted(case.data)}\n   {expectation(case)}')
    print(f'Проверить свой файл можно командой python tools/check_practice.py {name} my_{name}.sak')


class RunLimit(Exception):
    pass


def run_case(exe: Path, data: str, cwd: Path) -> tuple[int, str, str]:
    # A novice's endless print loop must not fill memory before the time limit.
    def read_stream(stream, name):
        content = stream.read(OUTPUT_LIMIT + 1)
        if len(content) > OUTPUT_LIMIT:
            process.kill()
            raise RunLimit(f'{name} превысил 32 КиБ. Проверь условие цикла и лишние print.')
        return content.decode('utf-8', errors='replace')

    with tempfile.TemporaryFile() as source:
        source.write(data.encode())
        source.seek(0)
        with subprocess.Popen([exe], cwd=cwd, stdin=source, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as process:
            with ThreadPoolExecutor(max_workers=2) as pool:
                out = pool.submit(read_stream, process.stdout, 'stdout')
                err = pool.submit(read_stream, process.stderr, 'stderr')
                try:
                    code = process.wait(timeout=TIMEOUT)
                except subprocess.TimeoutExpired:
                    raise RunLimit(f'Лимит {TIMEOUT} с исчерпан. Проверь, что цикл завершается.') from None
                finally:
                    if process.poll() is None:
                        process.kill()
                return code, out.result(), err.result()


def difference(case: Case, code: int, out: str, err: str) -> str:
    expected_code = int(case.result is None)
    if code != expected_code:
        return f'Ожидался код {expected_code}, получен {code}.'
    if case.result is None:
        if out:
            return 'При ошибке выводи причину через eprint и оставляй stdout пустым.'
        if not err.strip():
            return 'Добавь сообщение о причине ошибки через eprint.'
        if case.record:
            prefix = f'Запись {case.record}. '
            if not err.startswith(prefix) or not err[len(prefix):].strip():
                return 'Проверь номер записи CSV и добавь причину после номера.'
        if case.diagnostic and err != case.diagnostic + '\n':
            return 'Причина ошибки в stderr отличается от ожидаемой.'
        return ''
    if err:
        return 'При успехе stderr должен быть пустым.'
    expected = case.result + '\n'
    if out != expected:
        offset = next((i for i, (a, b) in enumerate(zip(expected, out)) if a != b), min(len(expected), len(out)))
        line = expected.count('\n', 0, offset) + 1
        column = offset - expected.rfind('\n', 0, offset)
        return f'Первое расхождение в строке {line}, столбец {column}.'
    return ''


def check(name: str, source: Path) -> int:
    task = EXERCISES[name]
    print(f'{task.title} · {source}', flush=True)
    program = compile_source_file(source)
    with tempfile.TemporaryDirectory(prefix='sakust-practice-') as folder:
        root = Path(folder)
        exe = build_executable(program, executable_path(root / 'practice.sak', 'native'))
        for i, case in enumerate(task.cases, 1):
            cwd = root / str(i)
            cwd.mkdir()
            try:
                code, out, err = run_case(exe, case.data, cwd)
                reason = difference(case, code, out, err)
            except RunLimit as error:
                reason, out, err = str(error), None, None
            if reason:
                print(f'Не пройдена проверка {i} из {len(task.cases)}. {case.label}')
                print('Вход', quoted(case.data))
                print('Ожидалось', expectation(case))
                if out is not None:
                    print('Получено', 'stdout', quoted(out), 'stderr', quoted(err))
                print(reason)
                print(task.hint)
                return 1
    print(f'Пройдено {len(task.cases)} из {len(task.cases)} проверок.')
    return 0


def main(args: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, allow_abbrev=False,
        epilog='Команда запускает обычную локальную программу с твоими правами. Проверяй только свой код.',
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--list', action='store_true', help='перечислить задания без запуска')
    mode.add_argument('--show', choices=EXERCISES, help='показать условие и примеры без запуска')
    parser.add_argument('task', nargs='?', choices=EXERCISES, help='имя задания')
    parser.add_argument('source', nargs='?', type=Path, help='твой исходный файл .sak')
    opts = parser.parse_args(args)
    if opts.list or opts.show:
        if opts.task or opts.source:
            parser.error('Для --list и --show не нужно указывать файл или второе задание.')
        if opts.list:
            for name, task in EXERCISES.items():
                print(f'{name:10} {task.title} ({len(task.cases)})')
        else:
            show(opts.show)
        return 0
    if not opts.task or not opts.source:
        parser.error('Укажи задание и файл, например cart my_cart.sak. Для списка добавь --list.')
    if opts.source.suffix.lower() != '.sak' or not opts.source.is_file():
        parser.error(f'Нужен существующий файл .sak. Проверь путь {opts.source}')
    try:
        return check(opts.task, opts.source)
    except CompileError as error:
        print(error.format(), file=sys.stderr)
    except (NativeCompilerError, ProjectError, OSError, RecursionError) as error:
        print(f'Не удалось проверить программу. {error}', file=sys.stderr)
    return 2


if __name__ == '__main__':
    raise SystemExit(main())
