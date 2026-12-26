(()=>{var re=[{id:"books",label:"Книжная лавка",source:`func main() {
    let books = words(read_stdin());
    let price = 350;

    // Каждая третья книга в подарок.
    let gifts = len(books) / 3;
    let total = (len(books) - gifts) * price;

    for i, book in books {
        print(f"{i + 1}. {book}");
    }
    print(f"К оплате {total} ₽");
}
`,input:`Солярис
Дюна
Сияние`},{id:"main",label:"Своя программа",source:`func main() {
    
}
`,input:""},{id:"cart",label:"Скидка",input:"7 120",source:`func main() -> Int {
    let fields = words(read_stdin());
    if len(fields) != 2 {
        eprint("Введите количество и цену через пробел.");
        return 1;
    }
    let count = try_parse_int(fields[0]);
    let price = try_parse_int(fields[1]);
    if !count.ok || !price.ok || count.value < 0 || price.value < 0
        || count.value > 1000000 || price.value > 1000000 {
        eprint("Нужны два целых числа от 0 до 1000000.");
        return 1;
    }
    let free = count.value / 4;
    let paid = count.value - free;
    print(paid * price.value);
    return 0;
}
`,group:"Тренажёр",href:"lab.html#cart",exercise:{title:"Каждая пятая книга в подарок",rule:"Введи количество и цену одной книги, оба целые от 0 до 1000000 включительно. За каждую полную пятёрку вычти цену одной книги. Выведи сумму к оплате.",inputs:["4 120","5 120",` 12	30
`,"0 350","1000000 1000000","3 -1","1000001 1","5","5 12 1","пять 12"]}},{id:"words",label:"Словарь",input:"липа дуб липа",source:`func main() {
    var counts: Map<String, Int> = {};
    for word in words(read_stdin()) {
        counts[word] = get_or(counts, word, 0) + 1;
    }
    print(len(counts));
    for word, count in counts {
        print(word + " " + str(count));
    }
}
`,group:"Тренажёр",href:"lab.html#words",exercise:{title:"Словарь частых слов",rule:"Первый токен задаёт положительную целую минимальную частоту. Среди следующих слов выбери те, чья частота не меньше минимума. Выведи число разных выбранных слов, затем каждое слово и его частоту через пробел в порядке первого появления. Сохраняй регистр и пунктуацию.",inputs:["2 чай сок чай","2 я он он я я все",`1 Дом	дом
Дом! Дом`,"2 2 2 1","3 a b a","1",` 
`,"0 текст","-1 текст","1.5 текст"]}},{id:"records",label:"CSV в JSON",input:`1,Солярис
2,Дюна`,source:`import std.csv;
import std.json;

func main() -> Int {
    let rows = std.csv.parse(read_stdin());
    if !rows.ok {
        eprint("Ошибка CSV в записи " + str(rows.record)
                + ". Проверьте кавычки.");
        return 1;
    }
    var titles: Array<String> = [];
    for i, fields in rows.value {
        if len(fields) != 2 {
            eprint("В записи " + str(i + 1)
                    + " нужны два поля через запятую.");
            return 1;
        }
        push(titles, std.json.quote(fields[1]));
    }
    print("[" + join(titles, ",") + "]");
    return 0;
}
`,group:"Тренажёр",href:"lab.html#records",exercise:{title:"Каталог из CSV",rule:"Каждая запись без заголовка содержит три поля CSV — непустой номер, название и признак да или нет. Напечатай компактный JSON-массив названий с признаком да. Пустое название допустимо. Проверь также отброшенные записи. Начинай сообщение об ошибке с «Запись N. », считая с единицы.",inputs:[`01,Снег,нет
02,Дождь,да`,`1,"a,b",да\r
2,"слово ""да""
тут",да`,`x,,да
y,Кот,да
z,Кот,да`,"1,Снег,нет","",`1,Лес,да
,Дом,нет`,"1,Лес,ДА",`1,Лес,да
2,Дом`,"1,Лес,нет,0",`1,"Лес
и дом",да
2,"без конца`]}},{id:"threshold",label:"Замыкание",input:"200 40 300 200 220 40",source:`import std.result;

func main() -> Int {
    let tokens = words(read_stdin());
    if len(tokens) == 0 {
        eprint("Введите порог и, по желанию, замеры.");
        return 1;
    }
    let parsed = array_map(tokens, std.result.integer);
    match std.result.collect(parsed) {
        Err(reason) {
            eprint("Порог и замеры должны быть целыми числами.");
            return 1;
        }
        Ok(data) {
            let limit = data[0];
            var times: Array<Int> = [];
            for i in 1..len(data) {
                push(times, data[i]);
            }
            let slow = array_filter(times, ms => ms > limit);
            let labels = array_map(slow, ms => str(ms));
            print("[" + join(labels, ",") + "]");
            print(array_any(times, ms => ms > limit));
            print(array_all(times, ms => ms > limit));
            return 0;
        }
    }
}
`,group:"Тренажёр",href:"lab.html#threshold",exercise:{title:"Замеры на границе порога",rule:"Первое целое число задаёт порог. Выведи три строки. Сначала массив замеров, которые больше порога или равны ему, через запятую в квадратных скобках без пробелов. Затем результаты array_any и array_all для того же условия.",inputs:["200 200","5 9 2 5 5 1 7","7",`12	1
2`,"-4 -3 -4 0","","5 7 x","1 9223372036854775808"]}},{id:"release",label:"Отгрузка",input:`007,2,007,2
7,3,7,3
010,1,010,1`,source:`import std.csv;

func reject(record: Int, reason: String) -> Int {
    eprint("Запись " + str(record) + ". " + reason);
    return 1;
}

func main() -> Int {
    let rows = std.csv.parse(read_stdin());
    if !rows.ok {
        return reject(rows.record, "Проверьте кавычки CSV.");
    }
    if len(rows.value) == 0 {
        eprint("Добавьте хотя бы один заказ.");
        return 1;
    }
    var units = 0;
    for i, fields in rows.value {
        if len(fields) != 4 {
            return reject(i + 1, "Нужно четыре поля.");
        }
        if fields[0] == "" || fields[0] != fields[2] {
            return reject(i + 1, "Номер заказа пуст или изменён.");
        }
        if fields[1] != fields[3] {
            return reject(i + 1, "Запись количества изменилась.");
        }
        let qty = try_parse_int(fields[1]);
        if !qty.ok || qty.value <= 0 {
            return reject(i + 1, "Нужно положительное целое количество.");
        }
        if qty.value > 9223372036854775807 - units {
            return reject(i + 1, "Сумма не помещается в Int.");
        }
        units = units + qty.value;
    }
    let count = str(len(rows.value));
    print("{\\"rows\\":" + count + ",\\"units\\":" + str(units) + "}");
    return 0;
}
`,group:"Тренажёр",href:"lab.html#release",exercise:{title:"Повторный номер заказа",rule:"Сохрани проверки исходного release.sak. После сверки каждой пары и разбора положительного количества, до сложения, отклони повтор номера заказа. Для повтора выведи «Запись N. Повтор номера из записи M.», где M — первое появление. Номера сравнивай как текст. При успехе напечатай JSON с rows и units.",inputs:[`a,2,a,2
b,5,b,5
a,3,a,3`,`007,2,007,2
7,03,7,03`,`"a,b",1,"a,b",1
A,4,A,4
a,1,a,1`,`x,9223372036854775806,x,9223372036854775806
y,1,y,1`,`x,1,x,1
"я
тут",2,"я
тут",2
y,1,y,1
"я
тут",2,"я
тут",2`,`a,9223372036854775807,a,9223372036854775807
a,1,a,1`,`a,1,a,1
a,2,a,02`,"01,1,1,1","x,0,x,0",`a,9223372036854775807,a,9223372036854775807
b,1,b,1`,'1,"x',""]}},{id:"01-start-1.sak",label:"01.1 · Первая программа",source:`func main() {
    print("Склад открыт");
    print(7);
}
`,input:"",args:[],group:"Программы из курса",href:"01-start.html#example-1"},{id:"01-start-2.sak",label:"01.2 · Задача. Первая накладная",source:`func main() {
    print("Чай: 7 + 5");
    print(7 + 5);
}
`,input:"",args:[],group:"Программы из курса",href:"01-start.html#example-2"},{id:"02-values-1.sak",label:"02.1 · Значения и типы",source:`func main() {
    let price: Int = 12990;
    let quantity = 3;
    let total = price * quantity;
    var cash = 50000;
    cash = cash - total;
    print("Пачек: " + str(quantity));
    print(total);
    print(cash / 100);
    print(cash % 100);
}
`,input:"",args:[],group:"Программы из курса",href:"02-values.html#example-1"},{id:"02-values-2.sak",label:"02.2 · Деление меняет ответ",source:`func main() {
    print(7 / 2);
    print(-7 / 2);
    print(-7 % 2);
    print(to_float(7) / 2.0);
    print(to_int(-3.9));
    print(2 + 3 * 4);
    print((2 + 3) * 4);
}
`,input:"",args:[],group:"Программы из курса",href:"02-values.html#example-2"},{id:"02-values-3.sak",label:"02.3 · Задача. Раздели 1001 копейку между тремя людьми",source:`func main() {
    let amount = 1001;
    let people = 3;
    let base = amount / people;
    let extra = amount % people;
    print(base);
    print(extra);
    print((base + 1) * extra + base * (people - extra));
}
`,input:"",args:[],group:"Программы из курса",href:"02-values.html#example-3"},{id:"03-control-1.sak",label:"03.1 · Условия и циклы",source:`func main() {
    let people = 3;
    let amount = 1001;
    if people <= 0 || amount < 0 {
        print("Неверные данные");
        return;
    }
    for i in 0..people {
        var part = amount / people;
        if i < amount % people { part = part + 1; }
        print(part);
    }
}
`,input:"",args:[],group:"Программы из курса",href:"03-control.html#example-1"},{id:"03-control-2.sak",label:"03.2 · Как проследить цикл на бумаге",source:`func main() {
    var left = 7;
    var trips = 0;
    while left > 0 {
        let taken = min(3, left);
        left = left - taken;
        trips = trips + 1;
        print(str(trips) + ": " + str(left));
    }
}
`,input:"",args:[],group:"Программы из курса",href:"03-control.html#example-2"},{id:"03-control-3.sak",label:"03.3 · Задача. Выбери номера для проверки",source:`func main() {
    var accepted = 0;
    for id in 1..11 {
        if id % 3 == 0 { continue; }
        print(id);
        accepted = accepted + 1;
        if accepted == 4 { break; }
    }
}
`,input:"",args:[],group:"Программы из курса",href:"03-control.html#example-3"},{id:"04-functions-1.sak",label:"04.1 · Функции и ошибки",source:`func trips(boxes: Int, capacity: Int) -> Int {
    assert(boxes >= 0 && capacity > 0, "invalid shipment");
    let full = boxes / capacity;
    if boxes % capacity == 0 { return full; }
    return full + 1;
}

func main() {
    print(trips(0, 3));
    print(trips(6, 3));
    print(trips(7, 3));
}
`,input:"",args:[],group:"Программы из курса",href:"04-functions.html#example-1"},{id:"04-functions-2.sak",label:"04.2 · Результат разбора",source:`func describe(raw: String) -> String {
    let n = try_parse_int(trim(raw));
    if !n.ok { return "не число"; }
    if n.value < 0 { return "отрицательное"; }
    return "принято: " + str(n.value);
}

func main() {
    print(describe(" 0 "));
    print(describe("-4"));
    print(describe("7кг"));
}
`,input:"",args:[],group:"Программы из курса",href:"04-functions.html#example-2"},{id:"04-functions-3.sak",label:"04.3 · Задача. Можно ли отпустить товар?",source:`func can_ship(stock: String, request: String) -> Bool {
    let have = try_parse_int(stock);
    let need = try_parse_int(request);
    return have.ok && need.ok && need.value > 0 && need.value <= have.value;
}

func test_bounds() {
    assert(can_ship("3", "3"), "exact stock");
    assert(!can_ship("3", "4"), "overdraft");
    assert(!can_ship("3", "3x"), "malformed request");
    assert(!can_ship("3", "0"), "empty shipment");
}

func main() { print(can_ship("3", "3")); }
`,input:"",args:[],group:"Программы из курса",href:"04-functions.html#example-3"},{id:"05-text-1.sak",label:"05.1 · Текст",source:`import std.utf8;

func main() {
    let s = "Aёж🐈";
    print(len(s));
    print(std.utf8.count(s));
    var p = 0;
    while p < len(s) {
        let end = std.utf8.next_offset(s, p);
        print(str(p) + ": " + slice(s, p, end));
        p = end;
    }
}
`,input:"",args:[],group:"Программы из курса",href:"05-text.html#example-1"},{id:"05-text-2.sak",label:"05.2 · Почему поиск по названию иногда не работает",source:`import std.utf8;

func main() {
    let a = "ё";
    let b = "е" + utf8_char(776);
    print(a == b);
    print(len(a));
    print(len(b));
    print(std.utf8.count(b));
    print(std.utf8.code_at(a, 0));
}
`,input:"",args:[],group:"Программы из курса",href:"05-text.html#example-2"},{id:"05-text-3.sak",label:"05.3 · Задача. Сократи подпись до трёх кодовых точек",source:`import std.utf8;

func label(s: String) -> String {
    var end = 0;
    for i in 0..3 {
        if end == len(s) { return s; }
        end = std.utf8.next_offset(s, end);
    }
    if end == len(s) { return s; }
    return slice(s, 0, end) + "…";
}

func main() {
    print(label("🐈чай"));
    print(label("чай"));
    print("[" + label("") + "]");
}
`,input:"",args:[],group:"Программы из курса",href:"05-text.html#example-3"},{id:"06-collections-1.sak",label:"06.1 · Массивы и словари",source:`func main() {
    var stock = [7, 2];
    let view = stock;
    reserve(stock, 8);
    push(stock, 5);
    stock[0] = stock[0] - 1;
    print(view[0]);
    print(len(view));
    print(pop(stock));
    print(len(view));
}
`,input:"",args:[],group:"Программы из курса",href:"06-collections.html#example-1"},{id:"06-collections-2.sak",label:"06.2 · Изменения во время перебора",source:`func main() {
    var xs = [10, 20];
    for i, x in xs {
        print(str(i) + ": " + str(x));
        xs[1] = 99;
        push(xs, x);
    }
    print(len(xs));
}
`,input:"",args:[],group:"Программы из курса",href:"06-collections.html#example-2"},{id:"06-collections-3.sak",label:"06.3 · Задача. Подсчитай слова",source:`func frequencies(s: String) -> Map<String, Int> {
    var counts: Map<String, Int> = {};
    for token in words(s) {
        counts[token] = get_or(counts, token, 0) + 1;
    }
    return counts;
}

func main() {
    let counts = frequencies("чай\\tЧай чай\\nчай, ");
    for token, n in counts { print(token + ": " + str(n)); }
    print(get_or(counts, "вода", 0));
    print(len(counts));
}
`,input:"",args:[],group:"Программы из курса",href:"06-collections.html#example-3"},{id:"07-types-1.sak",label:"07.1 · Структуры и обобщения",source:`struct Product {
    name: String;
    stock: Int;
    notes: Array<String>;
}

func main() {
    let a = Product { name: "tea", stock: 7, notes: [] };
    var b = a;
    b.stock = 4;
    var notes = b.notes;
    push(notes, "sale");
    print(a.stock);
    print(b.stock);
    print(a.notes[0]);
}
`,input:"",args:[],group:"Программы из курса",href:"07-types.html#example-1"},{id:"07-types-2.sak",label:"07.2 · Когда функцию стоит обобщить",source:`func earlier<T: Ordered>(a: T, b: T) -> T {
    if b < a { return b; }
    return a;
}

func main() {
    print(earlier(19, 13));
    print(earlier<String>("tea", "coffee"));
}
`,input:"",args:[],group:"Программы из курса",href:"07-types.html#example-2"},{id:"07-types-3.sak",label:"07.3 · Задача. Найди первый элемент без выдуманного значения",source:`struct Pick<T> { found: Bool; value: T; }

func first<T>(xs: Array<T>, fallback: T) -> Pick<T> {
    if len(xs) == 0 { return Pick<T> { found: false, value: fallback }; }
    return Pick<T> { found: true, value: xs[0] };
}

func main() {
    let hit = first([0, 9], 0);
    let miss = first<Int>([], 0);
    print(hit.found);
    print(miss.found);
    print(first<String>([], "нет товара").value);
}
`,input:"",args:[],group:"Программы из курса",href:"07-types.html#example-3"},{id:"08-cli-1.sak",label:"08.1 · Получи имя из аргумента",source:`func main() -> Int {
    if arg_count() != 1 { eprint("usage: label NAME"); return 2; }
    print("item=" + arg_at(0));
    return 0;
}
`,input:"",args:["tea"],group:"Программы из курса",href:"08-cli.html#example-1"},{id:"08-cli-2.sak",label:"08.2 · Пустая строка не завершает поток",source:`func main() -> Int {
    while true {
        let line = try_read_line_limit(4);
        if !line.ok { eprint(line.error); return 1; }
        if line.done { break; }
        print("[" + line.value + "]");
    }
    return 0;
}
`,input:`ok\r

last`,args:[],group:"Программы из курса",href:"08-cli.html#example-2"},{id:"08-cli-3.sak",label:"08.3 · Контрольная работа. Сложи цены",source:`func main() -> Int {
    var total = 0;
    var number = 0;
    while true {
        let row = try_read_line_limit(32);
        if row.done { break; }
        number = number + 1;
        let prefix = "line " + str(number) + ": ";
        if !row.ok { eprint(prefix + row.error); return 1; }
        let amount = try_parse_int(row.value);
        if !amount.ok || amount.value < 0 {
            eprint(prefix + "invalid amount");
            return 1;
        }
        if amount.value > 9223372036854775807 - total {
            eprint(prefix + "sum overflow");
            return 1;
        }
        total = total + amount.value;
    }
    print(total);
    return 0;
}
`,input:`12
0
3
`,args:[],group:"Программы из курса",href:"08-cli.html#example-3"},{id:"09-csv-1.sak",label:"09.1 · CSV",source:`import std.csv;

func main() {
    let s = "item,note\\r\\n\\"Чай, 100 г\\",\\"полка 1\\nряд 2\\"\\r\\n";
    let table = std.csv.parse(s);
    assert(table.ok, table.error);
    print(len(table.value));
    print(table.value[1][0]);
    print(replace(table.value[1][1], "\\n", " / "));
    print(std.csv.row(["чай, 100 г", "он сказал \\"да\\""]));
}
`,input:"",args:[],group:"Программы из курса",href:"09-csv.html#example-1"},{id:"09-csv-2.sak",label:"09.2 · Задача. Проверь журнал и посчитай итог",source:`import std.csv;

func main() -> Int {
    let input = try_read_stdin();
    if !input.ok { eprint(input.error); return 1; }
    var fields: Array<String> = [];
    let head = std.csv.read_row(input.value, 0, fields);
    if !head.ok || len(fields) != 2 || fields[0] != "group" || fields[1] != "amount" {
        eprint("bad header"); return 1;
    }
    var pos = head.next;
    var count = 0;
    var total = 0;
    while pos < len(input.value) {
        let row = std.csv.read_row(input.value, pos, fields);
        if !row.ok || len(fields) != 2 { eprint("bad row at byte " + str(pos)); return 1; }
        let amount = try_parse_int(trim(fields[1]));
        if !amount.ok || amount.value < -1000 || amount.value > 1000 || count == 1000000 {
            eprint("out of contract at byte " + str(pos)); return 1;
        }
        total = total + amount.value;
        count = count + 1;
        pos = row.next;
    }
    print(total);
    return 0;
}
`,input:`group,amount\r
"a,b",5
"a,b",-2`,args:[],group:"Программы из курса",href:"09-csv.html#example-2"},{id:"10-json-1.sak",label:"10.1 · JSON",source:`import std.json;

func main() {
    let doc = std.json.parse("{\\"a/b\\":[1.50,null],\\"~1\\":true}");
    assert(doc.ok, doc.error);
    let hit = std.json.pointer(doc.value, "/a~1b/0");
    assert(hit.ok, hit.error);
    print(std.json.kind(hit.value));
    print(std.json.text(hit.value));
    print(std.json.kind(std.json.pointer(doc.value, "/a~1b/1").value));
    print(std.json.get(doc.value, "other").ok);
    print(std.json.stringify(std.json.pointer(doc.value, "/~01").value));
}
`,input:"",args:[],group:"Программы из курса",href:"10-json.html#example-1"},{id:"10-json-2.sak",label:"10.2 · Задача. Проверь поле delta",source:`import std.json;

func validate(s: String) -> String {
    let doc = std.json.parse(s);
    if !doc.ok { return "syntax"; }
    let field = std.json.get(doc.value, "delta");
    if !field.ok { return "missing"; }
    if std.json.kind(field.value) != "number" { return "type"; }
    let n = try_parse_int(std.json.text(field.value));
    if !n.ok { return "not Int"; }
    if n.value == 0 { return "zero"; }
    return "ok";
}

func main() {
    for s in ["{", "{}", "{\\"delta\\":\\"1\\"}", "{\\"delta\\":1e0}",
              "{\\"delta\\":0}", "{\\"delta\\":-3}"] {
        print(std.json.quote(validate(s)));
    }
}
`,input:"",args:[],group:"Программы из курса",href:"10-json.html#example-2"},{id:"11-algorithms-1.sak",label:"11.1 · Алгоритмы",source:`import std.sort;

func main() {
    let prices = [20, 10, 7, 10, 13];
    let xs = std.sort.sorted(prices);
    let start = std.sort.lower_bound(xs, 10);
    let end = std.sort.lower_bound(xs, 20);
    print(str(start) + ":" + str(end));
    print(end - start);
    for i in std.sort.indices(prices) { print(i); }
}
`,input:"",args:[],group:"Программы из курса",href:"11-algorithms.html#example-1"},{id:"11-algorithms-2.sak",label:"11.2 · Задача. Сколько переходов до полки?",source:`import std.queue;

func distances(edges: Array<Array<Int>>) -> Array<Int> {
    var dist: Array<Int> = [];
    for row in edges { push(dist, -1); }
    let pending = std.queue.empty<Int>();
    dist[0] = 0;
    std.queue.add(pending, 0);
    while std.queue.size(pending) > 0 {
        let v = std.queue.take(pending);
        for next in edges[v] {
            if dist[next] != -1 { continue; }
            dist[next] = dist[v] + 1;
            std.queue.add(pending, next);
        }
    }
    return dist;
}

func main() {
    let edges: Array<Array<Int>> = [[1, 2], [0, 3], [3], [1], []];
    for d in distances(edges) { print(d); }
}
`,input:"",args:[],group:"Программы из курса",href:"11-algorithms.html#example-2"},{id:"12-memory-1.sak",label:"12.1 · Память",source:`func prefix(line: String) -> String {
    if len(line) < 4 { return ""; }
    for i in 0..4 {
        let b = byte_at(line, i);
        if b < 48 || b > 57 { return ""; }
    }
    return copy_text(slice(line, 0, 4));
}

func main() {
    var counts: Map<String, Int> = {};
    for line in ["0123tea", "0123coffee", "0ё", "9999milk"] {
        let key = prefix(line);
        if key == "" { continue; }
        counts[key] = get_or(counts, key, 0) + 1;
    }
    print(len(counts));
    print(counts["0123"]);
}
`,input:"",args:[],group:"Программы из курса",href:"12-memory.html#example-1"},{id:"12-memory-2.sak",label:"12.2 · Задача. Последние две строки",source:`import std.queue;

func main() -> Int {
    let q = std.queue.empty<String>();
    while true {
        let r = try_read_line_limit(1024);
        if !r.ok { eprint(r.error); return 1; }
        if r.done { break; }
        if std.queue.size(q) == 2 { std.queue.take(q); }
        std.queue.add(q, r.value);
    }
    while std.queue.size(q) > 0 { print("[" + std.queue.take(q) + "]"); }
    return 0;
}
`,input:`one
two

four`,args:[],group:"Программы из курса",href:"12-memory.html#example-2"},{id:"13-projects-1.sak",label:"13.1 · Создай два соседних пакета",source:`pub func trips(boxes: Int, capacity: Int) -> Int {
    assert(boxes >= 0 && capacity > 0, "invalid shipment");
    let full = boxes / capacity;
    if boxes % capacity > 0 { return full + 1; }
    return full;
}

func test_exact() { assert(trips(6, 3) == 2, "extra trip"); }
func test_partial() { assert(trips(7, 3) == 3, "lost box"); }
func test_maximum() {
    assert(trips(9223372036854775807, 2) == 4611686018427387904, "overflow");
}

func main() { print(trips(7, 3)); }
`,input:"",args:[],group:"Программы из курса",href:"13-projects.html#example-1"},{id:"14-wav-1.sak",label:"14.1 · Двоичный формат WAV",source:`import std.binary;

func main() {
    let field = bytes_from([128, 187, 0, 0]);
    print(std.binary.hex(field));
    print(std.binary.u32le(field, 0));
    print(std.binary.u16be(field, 0));
    print(try_decode_utf8(field).ok);
}
`,input:"",args:[],group:"Программы из курса",href:"14-wav.html#example-1"},{id:"14-wav-2.sak",label:"14.2 · Задача. Пропусти незнакомый блок",source:`import std.binary;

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
`,input:"",args:[],group:"Программы из курса",href:"14-wav.html#example-2"},{id:"16-compiler-1.sak",label:"16.1 · Компилятор и скорость",source:`func main() {
    var i = 0;
    var total = 0;
    while i < 100 {
        total = total + i;
        i = i + 1;
    }
    print(total);
}
`,input:"",args:[],group:"Программы из курса",href:"16-compiler.html#example-1"},{id:"16-compiler-2.sak",label:"16.2 · Компилятор и скорость",source:`func main() -> Int {
    if arg_count() != 1 { return 2; }
    let n = try_parse_int(arg_at(0));
    if !n.ok || n.value < 0 || n.value > 1000000000 { return 2; }
    var i = 0;
    var total = 0;
    while i < n.value {
        total = total + i;
        i = i + 1;
    }
    print(total);
    return 0;
}
`,input:"",args:["100"],group:"Программы из курса",href:"16-compiler.html#example-2"},{id:"17-metrics-1.sak",label:"17.1 · Выведи формулу обновления",source:`struct Mean { count: Int; value: Float; }

func add(old: Mean, x: Float) -> Mean {
    let count = old.count + 1;
    let n = to_float(count);
    let diff = x - old.value;
    var mean = old.value;
    if is_finite(diff) { mean = mean + diff / n; }
    else { mean = (mean - mean / n) + x / n; }
    return Mean { count: count, value: mean };
}

func test_extreme() {
    let s = Mean { count: 1, value: 1.7e308 };
    assert(add(s, -1.7e308).value == 0.0, "nonfinite subtraction");
}

func main() {
    let start = Mean { count: 1, value: 13.25 };
    print(float_text(add(start, 8.75).value));
}
`,input:"",args:[],group:"Программы из курса",href:"17-metrics.html#example-1"},{id:"17-metrics-2.sak",label:"17.2 · Задача. Объедини два частичных отчёта",source:`struct Batch { n: Int; mean: Float; }

func merge(a: Batch, b: Batch) -> Batch {
    assert(a.n > 0 && b.n > 0 && a.n <= 1000000 && b.n <= 1000000, "count");
    assert(a.mean >= -1e9 && a.mean <= 1e9 && b.mean >= -1e9 && b.mean <= 1e9, "mean");
    let n = a.n + b.n;
    let weight = to_float(b.n) / to_float(n);
    return Batch { n: n, mean: a.mean + (b.mean - a.mean) * weight };
}

func main() {
    let result = merge(Batch { n: 1, mean: 10.0 }, Batch { n: 3, mean: 2.0 });
    print(result.n);
    print(result.mean);
}
`,input:"",args:[],group:"Программы из курса",href:"17-metrics.html#example-2"},{id:"18-ledger-1.sak",label:"18.1 · 2. Проверь границы до сложения",source:`func next_balance(previous: Int, delta: Int) -> Int {
    assert(previous >= 0, "negative balance in storage");
    if delta == 0 || delta < -previous { return -1; }
    if delta > 9223372036854775807 - previous { return -1; }
    return previous + delta;
}

func test_limits() {
    let top = 9223372036854775807;
    assert(next_balance(0, top) == top, "max is valid");
    assert(next_balance(top, 1) == -1, "overflow");
    assert(next_balance(top, -9223372036854775808) == -1, "min delta");
    assert(next_balance(1, -1) == 0, "last unit");
}

func main() {
    print(next_balance(7, -2));
    print(next_balance(5, -6));
}
`,input:"",args:[],group:"Программы из курса",href:"18-ledger.html#example-1"},{id:"19-reliability-1.sak",label:"19.1 · Проверь модель переходов",source:`struct State { balance: Int; ids: Map<String, Int>; }

func apply(s: State, id: String, d: Int) -> String {
    var ids = s.ids;
    if has(ids, id) {
        if ids[id] == d { return "retry"; }
        return "conflict";
    }
    if d == 0 || d < -s.balance || d > 9223372036854775807 - s.balance { return "rejected"; }
    ids[id] = d;
    return "accepted";
}

func test_rejected_is_reusable() {
    let s = State { balance: 0, ids: {} };
    assert(apply(s, "b", -1) == "rejected", "overdraft");
    assert(len(s.ids) == 0, "consumed rejected id");
    assert(apply(s, "b", 1) == "accepted", "correction failed");
}

func main() {
    var s = State { balance: 1, ids: {} };
    let status = apply(s, "b", -1);
    if status == "accepted" { s.balance = s.balance - 1; }
    print(status);
    print(apply(s, "b", -1));
    print(apply(s, "b", -2));
    print(s.balance);
}
`,input:"",args:[],group:"Программы из курса",href:"19-reliability.html#example-1"},{id:"20-release-1.sak",label:"20.1 · Добавь версию формата без поломки старого чтения",source:`import std.json;

func compatible(line: String) -> Bool {
    let doc = std.json.parse(line);
    if !doc.ok || std.json.kind(doc.value) != "object" { return false; }
    let version = std.json.get(doc.value, "version");
    if !version.ok { return true; }
    return std.json.kind(version.value) == "number" && std.json.text(version.value) == "1";
}

func test_compatibility() {
    assert(compatible("{}"), "old envelope");
    assert(compatible("{\\"version\\":1}"), "explicit v1");
    for s in ["[]", "{", "{\\"version\\":null}", "{\\"version\\":\\"1\\"}",
              "{\\"version\\":1.0}", "{\\"version\\":2}"] {
        assert(!compatible(s), "unexpected version: " + s);
    }
}

func main() {
    print(compatible("{\\"id\\":\\"a\\"}"));
    print(compatible("{\\"id\\":\\"a\\",\\"version\\":2}"));
}
`,input:"",args:[],group:"Программы из курса",href:"20-release.html#example-1"},{id:"22-http-1.sak",label:"22.1 · 1. Передай название товара целиком",source:`import std.url;

func main() {
    let part = std.url.encode_component("a+b c");
    print(part);
    let decoded = std.url.decode_component(part);
    assert(decoded.ok, decoded.error);
    print(decoded.value);
    let url = std.url.parse_http(arg_at(0) + "/stock?item=" + std.url.encode_component("чай + кофе"));
    assert(url.ok, url.error);
    print(url.target);
    print(std.url.decode_component("%FF").ok);
}
`,input:"",args:["http://127.0.0.1:8000"],group:"Программы из курса",href:"22-http.html#example-1"},{id:"25-defer-1.sak",label:"25.1 · 1. Отдели вычисление аргументов от вызова",source:`func mark(n: Int) -> Int {
    print("arg " + str(n));
    return n;
}

func send(a: Int, b: Int) {
    print("send " + str(a) + ":" + str(b));
}

func work() -> Int {
    var n = 7;
    defer print("close");
    defer send(mark(n), mark(n + 1));
    n = 10;
    return mark(n);
}

func main() { print("result " + str(work())); }
`,input:"",args:[],group:"Программы из курса",href:"25-defer.html#example-1"},{id:"25-defer-2.sak",label:"25.2 · 2. Найди закрывающую скобку",source:`func main() {
    defer print("batch closed");
    for n in 1..5 {
        defer print("end " + str(n));
        if n == 2 {
            defer print("skip");
            continue;
        }
        if n == 3 { break; }
        print("accepted " + str(n));
    }
    print("after loop");
}
`,input:"",args:[],group:"Программы из курса",href:"25-defer.html#example-2"},{id:"25-defer-3.sak",label:"25.3 · 3. Что именно скопировала программа",source:`func show(items: Array<Int>) { print(items[0]); }

func take(items: Array<Int>) -> Int {
    defer clear(items);
    return items[0];
}

func test_return_before_cleanup() {
    var a = [8];
    assert(take(a) == 8, "saved result");
    assert(len(a) == 0, "caller can see cleanup");
}

func main() {
    var xs = [7];
    {
        defer show(xs);
        defer print(xs[0]);
        xs[0] = 5;
        xs = [42];
    }
    print(take(xs));
    print(len(xs));
}
`,input:"",args:[],group:"Программы из курса",href:"25-defer.html#example-3"},{id:"27-editor-1.sak",label:"27.1 · Найди ошибку до сохранения",source:`func main() {
    let shipment = try_parse_int("12");
    if !shipment.ok { eprint(shipment.error); return; }
    print("Чай 📦"); print(shipment.value);
}
`,input:"",args:[],group:"Программы из курса",href:"27-editor.html#example-1"},{id:"27-editor-2.sak",label:"27.2 · Переименуй только нужную переменную",source:`func main() {
    var n = 12;
    {
        let n = str(n);
        print("n на этикетке: " + n);
    }
    n = n - 2;
    print(n);
}
`,input:"",args:[],group:"Программы из курса",href:"27-editor.html#example-2"},{id:"27-editor-3.sak",label:"27.3 · Переименуй только нужную переменную",source:`func receive(stock: Int, delivery: Int) -> Int {
    if delivery > 0 {
        let boxes = delivery;
        return stock + boxes;
    }
    return stock;
}

func test_delivery() {
    assert(receive(7, 3) == 10, "wrong stock after delivery");
    assert(receive(7, 0) == 7, "empty delivery changed stock");
}

func main() { print(receive(7, 3)); }
`,input:"",args:[],group:"Программы из курса",href:"27-editor.html#example-3"},{id:"29-enums-1.sak",label:"29.1 · 1. Ноль, неизвестный товар и испорченная запись",source:`enum Reading {
    Missing;
    Value(Int);
    Invalid(String);
}

func read(rows: Map<String, String>, name: String) -> Reading {
    if !has(rows, name) { return Reading::Missing; }
    let raw = rows[name];
    let parsed = try_parse_int(raw);
    if !parsed.ok || parsed.value < 0 { return Reading::Invalid(raw); }
    return Reading::Value(parsed.value);
}

func describe(r: Reading) -> String {
    match r {
        Value(n) { return str(n); }
        Invalid(raw) { return "проверь число: " + raw; }
        Missing { return "нет карточки"; }
    }
}

func main() {
    let rows = {"чай": "0", "какао": "O"};
    for name in ["чай", "кофе", "какао"] {
        print(name + ": " + describe(read(rows, name)));
    }
}
`,input:"",args:[],group:"Программы из курса",href:"29-enums.html#example-1"},{id:"29-enums-2.sak",label:"29.2 · 2. Когда достаточно Option<T>",source:`import std.option;

func delivery(rule: Option<Bool>) -> String {
    match rule {
        None { return "по тарифу магазина"; }
        Some(enabled) {
            if enabled { return "можно"; }
            return "нельзя";
        }
    }
}

func fallback() -> Int { print("вызван fallback"); return 9; }

func main() {
    let rules = {"чай": false, "кофе": true};
    for item in ["чай", "кофе", "какао"] {
        print(item + ": " + delivery(std.option.get(rules, item)));
    }
    let counts = [0, 8];
    print(std.option.unwrap_or(std.option.at(counts, 0), fallback()));
    for i in [-1, 2] {
        print(std.option.unwrap_or(std.option.at(counts, i), 9));
    }
}
`,input:"",args:[],group:"Программы из курса",href:"29-enums.html#example-2"},{id:"29-enums-4.sak",label:"29.4 · 4. Задача. Необязательная колонка с обязательной проверкой",source:`import std.option;
import std.result;

func discount(row: Array<String>) -> Result<Option<Int>, String> {
    match std.option.at(row, 1) {
        None { return Result<Option<Int>, String>::Ok(Option<Int>::None); }
        Some(text) {
            match std.result.integer(text) {
                Err(reason) { return Result<Option<Int>, String>::Err(reason); }
                Ok(n) {
                    if n < 0 || n > 100 { return Result<Option<Int>, String>::Err("вне 0..100"); }
                    return Result<Option<Int>, String>::Ok(Option<Int>::Some(n));
                }
            }
        }
    }
}

func main() {
    for row in [["a"], ["b", "0"], ["c", ""], ["d", "12.5"], ["e", "101"], ["f", "100"]] {
        match discount(row) {
            Err(problem) { print(row[0] + ": " + problem); }
            Ok(rate) { print(row[0] + ": " + str(std.option.unwrap_or(rate, 7)) + "%"); }
        }
    }
}
`,input:"",args:[],group:"Программы из курса",href:"29-enums.html#example-4"},{id:"30-bundles-1.sak",label:"30.1 · 3. Проверить версии программой на Sakust",source:`import std.json;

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
    for name in ["inventory_api", "ledger", "ledger_db"] {
        if version(packages.value, name) != "0.2.0" { return "check " + name; }
    }
    return "";
}

func test_other_delivery() {
    assert(problem("{") == "bad JSON", "incomplete input");
    assert(problem("{\\"root\\":\\"ledger_db\\"}") == "wrong application", "library only");
    let partial = "{\\"root\\":\\"inventory_api\\",\\"packages\\":{\\"inventory_api\\":{\\"version\\":\\"0.2.0\\"}}}";
    assert(problem(partial) == "check ledger", "missing dependency");
}

func main() -> Int {
    let error = problem(read_stdin());
    if error != "" { eprint(error); return 1; }
    print("inventory_api 0.2.0: ledger 0.2.0, ledger_db 0.2.0");
    return 0;
}
`,input:`{"format": 1, "packages": {"inventory_api": {"dependencies": ["ledger", "ledger_db"], "sources": {"main.sak": "2466bb05faa0ee10196257aeec73d33235c2111f5b24a9e5391a42635fd6094d"}, "version": "0.2.0"}, "ledger": {"dependencies": [], "sources": {"lib.sak": "d93e17a7a72bf9032d358e4827ada0e026c3961fb3c6048bf84fab11f4c78903", "main.sak": "969635dacf7c1b81a9a7b4b192de057c9f6bd695ac3effa4145d8b7d721ecaf6", "stock.sak": "24b40dc1084569174f611ecf8805f404127aa4e2fc3fbd22312b8bbe3bbf7f46"}, "version": "0.2.0"}, "ledger_db": {"dependencies": ["ledger"], "sources": {"lib.sak": "69b29bec933ee3bad15277a88c3a72ce776d9de84b34e32a4959e6a8d0e9e8fd", "main.sak": "ee01253cfaa6883122c6aa2bc409871a23a1be115eab012c32c565f7a96bb4a1"}, "version": "0.2.0"}}, "root": "inventory_api", "sha256": "9f506ff4cd4b65da5a3057b5770e705a526a1807af5980c9ef12decc913bfb42"}
`,args:[],group:"Программы из курса",href:"30-bundles.html#example-1"},{id:"31-outbox-1.sak",label:"31.1 · 1. Что записать в чек",source:`import std.datetime;

func normalize(input: String) -> String {
    let stamp = std.datetime.parse_rfc3339(input);
    if !stamp.ok { return stamp.error; }
    let utc = std.datetime.format_utc(stamp.value);
    if !utc.ok { return utc.error; }
    return utc.value;
}

func test_epoch() {
    let epoch = std.datetime.parse_rfc3339("1970-01-01T01:00:00+01:00");
    assert(epoch.ok && epoch.value == 0, "offset at the epoch");
    let before = std.datetime.parse_rfc3339("1970-01-01T00:59:59.999+01:00");
    assert(before.ok && before.value == -1, "last millisecond of 1969");
    assert(!std.datetime.parse_rfc3339("2100-02-29T12:00:00Z").ok, "2100 is a common year");
}

func main() {
    print(normalize("2024-03-01T00:15:00.5+03:00"));
    print(normalize("1969-12-31T18:59:59.999-05:00"));
    print(normalize("1900-02-29T00:00:00Z"));
    print(normalize("2000-02-29T00:00:00Z"));
}
`,input:"",args:[],group:"Программы из курса",href:"31-outbox.html#example-1"},{id:"32-propagation-1.sak",label:"32.1 · 1. Найти поле, на котором прервался расчёт",source:`import std.result;

func field(name: String, text: String, low: Int, high: Int) -> Result<Int, String> {
    match std.result.integer(text) {
        Err(why) { return ::Err(name + ": " + why); }
        Ok(n) {
            if n < low || n > high { return ::Err(name + ": outside limits"); }
            return ::Ok(n);
        }
    }
}

func label(price: String, units: String) -> Result<String, String> {
    let p = field("price", price, 0, 1000000)?;
    let n = field("units", units, 1, 10000)?;
    return ::Ok(str(p * n) + " kop");
}

func main() {
    for pair in [["125", "4"], ["0", "3"], ["X", "Y"], ["7", "0"]] {
        match label(pair[0], pair[1]) {
            Ok(text) { print(text); }
            Err(why) { print(why); }
        }
    }
}
`,input:"",args:[],group:"Программы из курса",href:"32-propagation.html#example-1"},{id:"32-propagation-2.sak",label:"32.2 · 2. Сохранить нулевую скидку",source:`import std.option;
import std.result;

func discount(row: Array<String>) -> Result<Option<Int>, String> {
    match std.option.at(row, 1) {
        None { return ::Ok(::None); }
        Some(text) {
            let n = std.result.integer(text)?;
            if n < 0 || n > 100 { return ::Err("вне 0..100"); }
            return ::Ok(::Some(n));
        }
    }
}

func main() {
    for row in [["a"], ["b", "0"], ["c", ""], ["d", "12.5"], ["e", "101"], ["f", "100"]] {
        match discount(row) {
            Err(problem) { print(row[0] + ": " + problem); }
            Ok(rate) { print(row[0] + ": " + str(std.option.unwrap_or(rate, 7)) + "%"); }
        }
    }
}
`,input:"",args:[],group:"Программы из курса",href:"32-propagation.html#example-2"},{id:"32-propagation-3.sak",label:"32.3 · 3. Два поиска с одним исходом при отсутствии",source:`import std.option;

struct Price { cents: Int; }

func first(shelves: Map<String, Array<Price>>, name: String) -> Option<Int> {
    let prices = std.option.get(shelves, name)?;
    return ::Some(std.option.at(prices, 0)?.cents);
}

func main() {
    let shelves: Map<String, Array<Price>> = {
        "tea": [Price { cents: 0 }], "milk": [], "bread": [Price { cents: 49 }]
    };
    for key in ["tea", "milk", "soda", "bread"] {
        match first(shelves, key) {
            None { print(key + ": absent"); }
            Some(n) { print(key + ": " + str(n)); }
        }
    }
}

func test_empty_shelf() {
    let missing: Option<Int> = ::None;
    let empty: Map<String, Array<Price>> = {"tea": []};
    match first(empty, "tea") {
        None { assert(std.option.unwrap_or(missing, 17) == 17, "fallback"); }
        Some(n) { assert(false, "invented a price: " + str(n)); }
    }
}
`,input:"",args:[],group:"Программы из курса",href:"32-propagation.html#example-3"},{id:"32-propagation-4.sak",label:"32.4 · 4. Проверить, успел ли зарегистрироваться defer",source:`import std.result;

func mark(s: String) -> String { print("read " + s); return s; }
func log_pair(a: String, n: Int) { print(a + "=" + str(n)); }

func process(text: String) -> Result<Bool, String> {
    defer print("close");
    {
        defer print("release");
        defer log_pair(mark("qty"), std.result.integer(text)?);
        print("accepted");
    }
    return ::Ok(true);
}

func main() {
    for s in ["bad", "4"] {
        match process(s) { Err(why) { print(why); } Ok(done) { print(done); } }
    }
}
`,input:"",args:[],group:"Программы из курса",href:"32-propagation.html#example-4"},{id:"34-streaming-csv-1.sak",label:"34.1 · 1. Где заканчивается запись",source:`import std.csv;
import std.json;

func main() {
    var fields: Array<String> = [];
    let body = "007,\\"shelf 1\\r\\nrow 2\\",1.00";
    let parsed = std.csv.read_record(body, fields);
    assert(parsed.ok && parsed.next == len(body), "incomplete record");
    for field in fields { print(std.json.quote(field)); }
    let extra = std.csv.read_record(body + "\\n008,null,", fields);
    assert(!extra.ok && extra.next == len(body), "accepted two records");
    print(len(fields));
}
`,input:"",args:[],group:"Программы из курса",href:"34-streaming-csv.html#example-1"},{id:"37-format-1.sak",label:"37.1 · 1. Посмотри результат, прежде чем записывать",source:`func main() {
    var boxes = 4; /* new shipment */ boxes = boxes + 3;
    print(boxes);
}
`,input:"",args:[],group:"Программы из курса",href:"37-format.html#example-1"},{id:"40-search-1.sak",label:"40.1 · 1. Что означает позиция в строке",source:`import std.search;
import std.utf8;

func main() {
    let row = "чай=12";
    let pos = std.search.find(row, "=");
    if pos < 0 {
        eprint("missing separator");
        return;
    }
    let name = slice(row, 0, pos);
    print(pos);
    print(std.utf8.count(name));
    print(slice(row, pos + 1, len(row)));
    print(std.search.contains(row, "Чай"));
    print(std.search.find(row, "."));
}
`,input:"",args:[],group:"Программы из курса",href:"40-search.html#example-1"},{id:"40-search-2.sak",label:"40.2 · 2. Где начинается второе совпадение",source:`import std.result;
import std.search;

func scan(p: std.search.Pattern, overlap: Bool) {
    var cursor = std.search.start(p, overlap);
    var hits: Array<Int> = [];
    for block in ["ab", "a", "ba"] {
        cursor = std.search.feed(cursor, encode_utf8(block), hits);
        let pos = std.search.position(cursor);
        let held = std.search.pending(cursor);
        print(str(pos) + " read, " + str(held) + " pending");
        for offset in hits {
            print("hit " + str(offset));
        }
    }
}

func main() {
    match std.search.compile(encode_utf8("aba")) {
        Err(reason) {
            eprint(reason);
        }
        Ok(pattern) {
            print("overlap");
            scan(pattern, true);
            print("disjoint");
            scan(pattern, false);
        }
    }
}
`,input:"",args:[],group:"Программы из курса",href:"40-search.html#example-2"},{id:"41-registry-1.sak",label:"41.1 · 1. Различи два похожих результата",source:`import std.json;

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
`,input:`[{"bytes": 7904, "description": "Replay inventory events and detect conflicting identifiers.", "name": "ledger", "sha256": "dd09ec20a5dfa75798618396131a1c0689570f031176ab32eabca1d26872ff45", "version": "0.2.0"}, {"bytes": 17732, "description": "Import inventory events into SQLite and query balances.", "name": "ledger_db", "sha256": "570375cbd520cb1e26d8f001383b2dd9ac3bae3d68f6bbb865769d6c47bbfe37", "version": "0.2.0"}]
`,args:[],group:"Программы из курса",href:"41-registry.html#example-1"},{id:"42-money-1.sak",label:"42.1 · 1. Получи целые копейки из текста",source:`import std.money;
import std.result;

func invoice(price: String, units: Int) -> Result<std.money.Amount, String> {
    let each = std.money.parse(price)?;
    return std.money.multiply(each, units);
}

func show(price: String, units: Int) {
    match invoice(price, units) {
        Ok(total) {
            print(str(total.cents) + " -> " + std.money.format(total));
        }
        Err(reason) {
            print(reason);
        }
    }
}

func main() {
    show("129.90", 3);
    show("+001.2", 1);
    show("-0.01", 1);
    show("1.200", 1);
    show("-92233720368547758.08", 1);
    show("-92233720368547758.08", -1);
}
`,input:"",args:[],group:"Программы из курса",href:"42-money.html#example-1"},{id:"42-money-2.sak",label:"42.2 · 2. Найди точку округления",source:`import std.money;
import std.result;

func compare(payments: Array<String>, rate: Int) -> Result<String, String> {
    var gross = std.money.Amount { cents: 0 };
    var fees = std.money.Amount { cents: 0 };
    for text in payments {
        let amount = std.money.parse(text)?;
        let fee = std.money.basis_points(amount, rate)?;
        gross = std.money.add(gross, amount)?;
        fees = std.money.add(fees, fee)?;
    }
    let once = std.money.basis_points(gross, rate)?;
    let net = std.money.subtract(gross, fees)?;
    return ::Ok("per row: " + std.money.format(fees) + "\\nper day: " + std.money.format(once) + "\\nnet: " + std.money.format(net));
}

func test_ties() {
    for n in [-5, -3, -1, 1, 3, 5] {
        match std.money.basis_points(std.money.Amount { cents: n }, 5000) {
            Ok(fee) {
                assert(fee.cents % 2 == 0, "odd tie");
                assert(abs(2 * fee.cents - n) == 1, "wrong distance");
            }
            Err(reason) {
                assert(false, reason);
            }
        }
    }
}

func main() {
    match compare(["0.40", "0.40", "2.40", "-1.20"], 125) {
        Ok(report) {
            print(report);
        }
        Err(reason) {
            eprint(reason);
        }
    }
}
`,input:"",args:[],group:"Программы из курса",href:"42-money.html#example-2"},{id:"42-money-3.sak",label:"42.3 · 3. Проверь файл и итог из другой программы",source:`import std.json;
import std.money;
import std.result;

func read_amount(doc: std.json.Value, key: String) -> std.result.Result<std.money.Amount, String> {
    let item = std.json.get(doc, key);
    if !item.ok || std.json.kind(item.value) != "string" {
        return ::Err("expected money strings");
    }
    return std.money.parse(std.json.text(item.value));
}

func verify(text: String) -> std.result.Result<String, String> {
    let doc = std.json.parse(text);
    if !doc.ok {
        return ::Err("invalid JSON");
    }
    let amount = read_amount(doc.value, "amount")?;
    let fee = read_amount(doc.value, "fee")?;
    let net = read_amount(doc.value, "net")?;
    let total = std.money.add(fee, net)?;
    if total.cents != amount.cents {
        return ::Err("totals disagree");
    }
    return ::Ok("pay " + std.money.format(net));
}

func main() -> Int {
    match verify(read_stdin()) {
        Err(reason) {
            eprint(reason);
            return 1;
        }
        Ok(message) {
            print(message);
            return 0;
        }
    }
}
`,input:`{"rows":4,"amount":"2.00","fee":"0.01","net":"1.99"}
`,args:[],group:"Программы из курса",href:"42-money.html#example-3"},{id:"43-reconcile-1.sak",label:"43.1 · 2. Остановись перед первой чужой строкой",source:`func after_group(ids: Array<String>, start: Int) -> Int {
    assert(start >= 0 && start < len(ids), "expected a row");
    var i = start + 1;
    while true {
        if i == len(ids) || ids[i] != ids[start] {
            return i;
        }
        i = i + 1;
    }
}

func test_edges() {
    assert(after_group(["a"], 0) == 1, "one row");
    assert(after_group(["a", "a"], 0) == 2, "final group");
    assert(after_group(["007", "7"], 0) == 1, "distinct keys");
}

func main() {
    let ids = ["007", "007", "2", "7"];
    var start = 0;
    while start < len(ids) {
        let stop = after_group(ids, start);
        print(ids[start] + ": [" + str(start) + ", " + str(stop) + ")");
        start = stop;
    }
}
`,input:"",args:[],group:"Программы из курса",href:"43-reconcile.html#example-1"},{id:"44-sort-csv-1.sak",label:"44.1 · 1. Найди столбец по имени и защити индекс цикла",source:`import std.result;

func column_index(header: Array<String>, target: String) -> Result<Int, String> {
    var seen: Map<String, Bool> = {};
    var found = -1;
    for i, name in header {
        if name == "" {
            return ::Err("empty column name");
        }
        if has(seen, name) {
            return ::Err("duplicate column name");
        }
        seen[name] = true;
        if name == target {
            found = i;
        }
    }
    if found < 0 {
        return ::Err("column not found");
    }
    return ::Ok(found);
}

func expect_error(res: Result<Int, String>, wanted: String) {
    match res {
        Ok(i) {
            assert(false, "expected error, got " + str(i));
        }
        Err(e) {
            assert(e == wanted, e);
        }
    }
}

func test_header_rules() {
    match column_index(["seq", "id", "note"], "id") {
        Ok(i) {
            assert(i == 1, "found");
        }
        Err(e) {
            assert(false, e);
        }
    }
    expect_error(column_index(["id", "note"], "ID"), "column not found");
    expect_error(column_index(["id", ""], "id"), "empty column name");
    expect_error(column_index(["id", "x", "x"], "id"), "duplicate column name");
}

func main() {
    match column_index(["seq", "id", "note"], "id") {
        Err(e) {
            eprint(e);
        }
        Ok(i) {
            print("column " + str(i));
        }
    }
}
`,input:"",args:[],group:"Программы из курса",href:"44-sort-csv.html#example-1"},{id:"44-sort-csv-2.sak",label:"44.2 · 5. Проверь сводку в следующей команде конвейера",source:`import std.json;
import std.result;

func read_rows(text: String) -> std.result.Result<Int, String> {
    let doc = std.json.parse(text);
    if !doc.ok || std.json.kind(doc.value) != "object" {
        return ::Err("expected summary object");
    }
    let field = std.json.get(doc.value, "rows");
    if !field.ok || std.json.kind(field.value) != "number" {
        return ::Err("expected numeric rows");
    }
    let parsed = try_parse_int(std.json.text(field.value));
    if !parsed.ok || parsed.value < 0 {
        return ::Err("expected nonnegative integer rows");
    }
    return ::Ok(parsed.value);
}

func main() -> Int {
    match read_rows(read_stdin()) {
        Err(reason) {
            eprint(reason);
            return 1;
        }
        Ok(rows) {
            print("sorted " + str(rows) + " rows");
            return 0;
        }
    }
}
`,input:`{"rows":7}
`,args:[],group:"Программы из курса",href:"44-sort-csv.html#example-2"},{id:"45-arrays-1.sak",label:"45.1 · 1. Проверь расчёт на шести строках",source:`struct Request {
    status: Int;
    ms: Int;
}

func successful(row: Request) -> Bool {
    return row.status >= 200 && row.status < 300;
}

func duration(row: Request) -> Int {
    return row.ms;
}

func log_row(row: Request) {
    print(row.ms);
}

func add(total: Int, ms: Int) -> Int {
    return total + ms;
}

func main() {
    let rows = [
        Request { status: 200, ms: 40 },
        Request { status: 503, ms: 1 },
        Request { status: 201, ms: 300 },
        Request { status: 204, ms: 10 },
        Request { status: 404, ms: 2 },
        Request { status: 200, ms: 40 }
    ];
    let selected = array_filter(rows, successful);
    let times = array_map(selected, duration);
    let total = array_fold(times, 0, add);
    print(str(len(selected)) + "/" + str(len(rows)));
    for ms in times {
        print(ms);
    }
    print(total);
}
`,input:"",args:[],group:"Программы из курса",href:"45-arrays.html#example-1"},{id:"45-arrays-2.sak",label:"45.2 · 2. Проверь направление свёртки и пустой вход",source:`func digit(prefix: Int, next: Int) -> Int {
    return prefix * 10 + next;
}

func twice<T: Number>(x: T) -> T {
    return x + x;
}

func test_direction() {
    assert(array_fold([2, 0, 4], 0, digit) == 204, "wrong order");
    assert(array_fold([], 17, digit) == 17, "lost seed");
    assert(array_map([1.25, 2.0], twice)[0] == 2.5, "wrong type");
}

func main() {
    let digits = [2, 0, 4];
    print(array_fold(digits, 0, digit));
    print(array_fold(digits, 1, digit));
    print(array_fold([], 17, digit));
    print(array_fold(array_map(digits, twice), 0, digit));
}
`,input:"",args:[],group:"Программы из курса",href:"45-arrays.html#example-2"},{id:"45-arrays-3.sak",label:"45.3 · 5. Проверь порог перед уведомлением",source:`import std.json;

func invalid() -> Int {
    eprint("invalid summary");
    return 1;
}

func main() -> Int {
    let doc = std.json.parse(read_stdin());
    if !doc.ok {
        return invalid();
    }
    let ok = std.json.get(doc.value, "ok");
    let p95 = std.json.get(doc.value, "p95_ms");
    if !ok.ok || !p95.ok || std.json.kind(ok.value) != "number" {
        return invalid();
    }
    let n = try_parse_int(std.json.text(ok.value));
    if !n.ok || n.value < 0 {
        return invalid();
    }
    if n.value == 0 {
        if std.json.kind(p95.value) != "null" {
            return invalid();
        }
        print("no samples");
        return 0;
    }
    if std.json.kind(p95.value) != "number" {
        return invalid();
    }
    let ms = try_parse_int(std.json.text(p95.value));
    if !ms.ok || ms.value < 0 || ms.value > 60000 {
        return invalid();
    }
    if ms.value > 200 {
        print("over budget: " + str(ms.value) + " ms");
    } else {
        print("within budget");
    }
    return 0;
}
`,input:`{"requests":6,"ok":4,"p50_ms":40,"p95_ms":300}
`,args:[],group:"Программы из курса",href:"45-arrays.html#example-3"},{id:"46-lambdas-1.sak",label:"46.1 · 1. Передай условие вместе с порогом",source:`func report(times: Array<Int>, limit: Int) {
    let slow = array_filter(times, ms => ms > limit);
    let excess = array_map(slow, ms => ms - limit);
    let sum = array_fold(excess, 0, (total, extra) => total + extra);
    print(join(array_map(slow, ms => str(ms)), ", "));
    print(sum);
}

func main() {
    let times = [40, 300, 200, 220, 40];
    report(times, 200);
    report(times, 219);
}
`,input:"",args:[],group:"Программы из курса",href:"46-lambdas.html#example-1"},{id:"46-lambdas-2.sak",label:"46.2 · 2. Проверь только те значения, которые нужны для ответа",source:`func within(ms: Int, limit: Int) -> Bool {
    print(ms);
    return ms <= limit;
}

func test_boundaries() {
    let empty: Array<Int> = [];
    assert(!array_any(empty, ms => ms > 200), "unexpected slow request");
    assert(array_all(empty, ms => ms <= 200), "unexpected counterexample");
    assert(array_all([199, 200], ms => ms <= 200), "boundary rejected");
    assert(array_any([200, 201], ms => ms > 200), "missed last request");
}

func main() {
    let times = [40, 300, 200, 220, 40];
    let limit = 200;
    print(array_any(times, ms => !within(ms, limit)));
    print(array_all(times, ms => within(ms, limit)));
    let batches = [[40, 100], [300, 20], [1000]];
    print(array_all(batches, batch => array_any(batch, ms => ms <= limit)));
}
`,input:"",args:[],group:"Программы из курса",href:"46-lambdas.html#example-2"},{id:"46-lambdas-3.sak",label:"46.3 · 3. Выясни, что сохраняет отложенный вызов",source:`func log_item(label: String) -> Bool {
    print(label);
    return true;
}

func main() {
    var shift = "A";
    var items = ["tea"];
    var positions = [0];
    {
        defer array_all(positions, i => log_item(shift + "/" + items[i]));
        shift = "B";
        items[0] = "coffee";
        push(items, "milk");
        push(positions, 1);
        print("inside");
    }
    print(shift);
}
`,input:"",args:[],group:"Программы из курса",href:"46-lambdas.html#example-3"},{id:"47-selection-1.sak",label:"47.1 · 1. Выбери поля в нужном порядке",source:`import std.csv;
import std.result;

func pick(fields: Array<String>, indices: Array<Int>) -> Result<Array<String>, String> {
    if !array_all(indices, i => i >= 0 && i < len(fields)) {
        return ::Err("column outside row");
    }
    return ::Ok(array_map(indices, i => fields[i]));
}

func test_outside_row() {
    for index in [-1, 2] {
        match pick(["007", "tea"], [1, index]) {
            Ok(values) {
                assert(false, "accepted invalid index");
            }
            Err(reason) {
                assert(reason == "column outside row", reason);
            }
        }
    }
}

func main() {
    let fields = ["007", "Alice", "tea,green", "2", "box \\"B\\""];
    match pick(fields, [2, 0, 3, 4]) {
        Err(reason) {
            eprint(reason);
        }
        Ok(selected) {
            print(std.csv.row(selected));
            print(fields[0]);
        }
    }
}
`,input:"",args:[],group:"Программы из курса",href:"47-selection.html#example-1"},{id:"48-release-1.sak",label:"48.1 · 1. Найди первое расхождение",source:`func first_change(source: Array<String>, candidate: Array<String>) -> Int {
    for i, id in source {
        if i >= len(candidate) || id != candidate[i] {
            return i + 2;
        }
    }
    if len(candidate) > len(source) {
        return len(source) + 2;
    }
    return 0;
}

func test_ends() {
    let empty: Array<String> = [];
    assert(first_change(empty, empty) == 0, "no orders");
    assert(first_change(["007"], empty) == 2, "missing first");
    assert(first_change(["007"], ["007", "7"]) == 3, "extra last");
    assert(first_change(["007", "7"], ["007"]) == 3, "missing last");
}

func main() {
    let orders = ["007", "7", "010"];
    print(first_change(orders, ["7", "007", "010"]));
    print(first_change(orders, ["007", "7"]));
    print(first_change(orders, ["007", "7", "010", "11"]));
    print(first_change(orders, orders));
}
`,input:"",args:[],group:"Программы из курса",href:"48-release.html#example-1"},{id:"49-interpolation-1.sak",label:"49.1 · 1. Напечатай ценник",source:`func main() {
    let id = "007";
    let count = 3;
    let price = 120;
    print(f"Заказ {{{id}}} · {count} × {price} = {count * price} ₽");
    print(f"Оптовый заказ — {count >= 10}");
    print("Образец для заполнения {id}");
}
`,input:"",args:[],group:"Программы из курса",href:"49-interpolation.html#example-1"},{id:"49-interpolation-2.sak",label:"49.2 · 2. Проследи за порядком вычислений",source:`func read_count(name: String, n: Int) -> Int {
    print(f"Считали {name}");
    return n;
}

func tag<T: Ordered>(value: T) -> String {
    return f"[{value}]";
}

func main() {
    let names = { "tea": "чай", "cake": "кекс" };
    let line = f"{names["tea"]} × {read_count("чай", 2)}, {names["cake"]} × {read_count("кекс", 1)}";
    print(f"{tag(7)} {line}");
    print(tag(f"Всего позиций {len(names)}"));
}
`,input:"",args:[],group:"Программы из курса",href:"49-interpolation.html#example-2"},{id:"49-interpolation-3.sak",label:"49.3 · 3. Подготовь запись для другой программы",source:`import std.json;

func order(id: String, qty: Int, note: String) -> String {
    return f"{{\\"id\\":{std.json.quote(id)},\\"qty\\":{qty},\\"note\\":{std.json.quote(note)}}}";
}

func test_round_trip() {
    let note = "чай \\"Лето\\"\\nверхняя полка";
    let doc = std.json.parse(order("007", 3, note));
    assert(doc.ok, doc.error);
    let id = std.json.get(doc.value, "id");
    let qty = std.json.get(doc.value, "qty");
    let field = std.json.get(doc.value, "note");
    assert(id.ok && std.json.text(id.value) == "007", "lost leading zeros");
    assert(qty.ok && std.json.kind(qty.value) == "number", "expected a number");
    assert(field.ok && std.json.text(field.value) == note, "changed comment");
}

func main() {
    print(order("007", 3, "чай \\"Лето\\"\\nверхняя полка"));
}
`,input:"",args:[],group:"Программы из курса",href:"49-interpolation.html#example-3"},{id:"50-json-fields-1.sak",label:"50.1 · 1. Поймай ошибку, пока у тебя есть исходная строка",source:`import std.json;
import std.json_field;
import std.result;

func inspect(line: String) {
    let doc = std.json.parse(line);
    if !doc.ok {
        print("invalid JSON");
        return;
    }
    let field = std.json.get(doc.value, "stock");
    let parsed = try_parse_int(std.json.text(field.value));
    var stock = 0;
    if parsed.ok {
        stock = parsed.value;
    }
    match std.json_field.value(doc.value, "stock") {
        Err(why) {
            print(str(stock) + " | " + why);
        }
        Ok(v) {
            print(str(stock) + " | " + std.json.stringify(v));
        }
    }
}

func main() {
    for line in lines(read_stdin()) {
        inspect(line);
    }
}
`,input:`{}
{"stock":null}
{"stock":false}
{"stock":0}
{"stock":""}
{"stock":"0"}
{"stock":"unknown"}
{"stock":"missing"}
{"stock":unknown}
{"stock":0,"future":1}
`,args:[],group:"Программы из курса",href:"50-json-fields.html#example-1"},{id:"50-json-fields-2.sak",label:"50.2 · 2. Проверь вложенную карточку и остановись на первой ошибке",source:`import std.json;
import std.json_field;
import std.result;

func label(text: String) -> std.result.Result<String, String> {
    let doc = std.json.parse(text);
    if !doc.ok {
        return ::Err("JSON byte " + str(doc.offset) + ": " + doc.error);
    }
    let sku = std.json_field.string(doc.value, "sku")?;
    let n = std.json_field.integer(std.json_field.object(doc.value, "stock")?, "available")?;
    let paused = std.json_field.boolean(doc.value, "paused")?;
    let note = std.json_field.string(doc.value, "note")?;
    if sku == "" || n < 0 {
        return ::Err("empty sku or negative stock");
    }
    return ::Ok(std.json.quote(sku) + " stock=" + str(n) + " paused=" + str(paused) + " note=" + std.json.quote(note));
}

func test_zero_is_valid() {
    let text = "{\\"sku\\":\\"007\\",\\"stock\\":{\\"available\\":0},\\"paused\\":false,\\"note\\":\\"\\"}";
    match label(text) {
        Ok(s) {
            assert(s == "\\"007\\" stock=0 paused=false note=\\"\\"", s);
        }
        Err(why) {
            assert(false, why);
        }
    }
}

func test_wrong_parent_stops_before_reading_paused() {
    match label("{\\"sku\\":\\"007\\",\\"stock\\":null}") {
        Ok(s) {
            assert(false, s);
        }
        Err(why) {
            assert(why == "field \\"stock\\": expected object, got null", why);
        }
    }
}

func main() {
    for line in lines(read_stdin()) {
        match label(line) {
            Ok(s) {
                print(s);
            }
            Err(why) {
                print(why);
            }
        }
    }
}
`,input:`{"sku":"007","stock":{"available":0},"paused":false,"note":"","future":1}
{"sku":"007","stock":null}
{"sku":"007","stock":{}}
{"sku":"007","stock":{"available":"0"}}
{"sku":"007","stock":{"available":2},"paused":"false","note":""}
`,args:[],group:"Программы из курса",href:"50-json-fields.html#example-2"},{id:"50-json-fields-3.sak",label:"50.3 · 3. Выбери, что сохранить от числа",source:`import std.json;
import std.json_field;
import std.result;

func describe(row: std.json.Value) -> std.result.Result<String, String> {
    let raw = std.json_field.number_text(row, "n")?;
    var exact = "";
    match std.json_field.integer(row, "n") {
        Ok(n) {
            exact = str(n);
        }
        Err(why) {
            exact = why;
        }
    }
    var decimal = "";
    match std.json_field.decimal(row, "n") {
        Ok(n) {
            decimal = float_text(n);
        }
        Err(why) {
            decimal = why;
        }
    }
    return ::Ok(raw + " | " + exact + " | " + decimal);
}

func main() {
    for line in lines(read_stdin()) {
        let doc = std.json.parse(line);
        if !doc.ok {
            print(doc.error);
            continue;
        }
        match describe(doc.value) {
            Ok(s) {
                print(s);
            }
            Err(why) {
                print(why);
            }
        }
    }
}
`,input:`{"n":1}
{"n":1.0}
{"n":1e0}
{"n":9007199254740993}
{"n":9223372036854775808}
{"n":1e400}
{"n":"1"}
`,args:[],group:"Программы из курса",href:"50-json-fields.html#example-3"},{id:"50-json-fields-4.sak",label:"50.4 · 4. Посчитай заказ и укажи ошибочную позицию",source:`import std.json;
import std.json_field;
import std.money;
import std.result;

func line_cost(row: std.json.Value) -> std.result.Result<std.money.Amount, String> {
    let qty = std.json_field.integer(row, "qty")?;
    if qty < 1 {
        return ::Err("expected positive qty");
    }
    let price = std.money.parse(std.json_field.string(row, "price")?)?;
    if price.cents < 0 {
        return ::Err("negative price");
    }
    return std.money.multiply(price, qty);
}

func invoice(text: String) -> std.result.Result<String, String> {
    let doc = std.json.parse(text);
    if !doc.ok {
        return ::Err("JSON byte " + str(doc.offset) + ": " + doc.error);
    }
    let order = std.json_field.object(doc.value, "order")?;
    let id = std.json_field.string(order, "id")?;
    let items = std.json_field.array(order, "items")?;
    if id == "" || len(items) == 0 {
        return ::Err("empty order or id");
    }
    var sum = std.money.Amount { cents: 0 };
    for i, row in items {
        match line_cost(row) {
            Err(why) {
                return ::Err("item " + str(i + 1) + ": " + why);
            }
            Ok(cost) {
                sum = std.money.add(sum, cost)?;
            }
        }
    }
    return ::Ok(std.json.quote(id) + " total=" + std.money.format(sum));
}

func test_bad_second_price() {
    let items = "[{\\"qty\\":2,\\"price\\":\\"1.25\\"},{\\"qty\\":1,\\"price\\":1.00}]";
    match invoice("{\\"order\\":{\\"id\\":\\"007\\",\\"items\\":" + items + "}}") {
        Ok(s) {
            assert(false, s);
        }
        Err(why) {
            assert(why == "item 2: field \\"price\\": expected string, got number", why);
        }
    }
}

func main() -> Int {
    let input = try_read_stdin();
    if !input.ok {
        eprint(input.error);
        return 1;
    }
    match invoice(input.value) {
        Ok(s) {
            print(s);
            return 0;
        }
        Err(why) {
            eprint(why);
            return 1;
        }
    }
}
`,input:`{"order":{"id":"007","items":[{"qty":2,"price":"1.25"},{"qty":1,"price":"1.00"}]}}
`,args:[],group:"Программы из курса",href:"50-json-fields.html#example-4"},{id:"50-json-fields-5.sak",label:"50.5 · 5. Реши, что делать с отчётом кассы",source:`import std.json;
import std.json_field;
import std.result;

enum Decision {
    Clear;
    Wait(Int);
    Check(String);
}

func decide(text: String) -> std.result.Result<Decision, String> {
    let doc = std.json.parse(text);
    if !doc.ok {
        return ::Err("JSON byte " + str(doc.offset) + ": " + doc.error);
    }
    let pending = std.json_field.integer(doc.value, "pending")?;
    let confirmed = std.json_field.integer(doc.value, "confirmed")?;
    let issues = std.json_field.integer(doc.value, "issues")?;
    let first = std.json_field.value(doc.value, "first_id")?;
    if pending < 0 || confirmed < 0 || issues < 0 {
        return ::Err("negative counter");
    }
    if issues > pending && issues - pending > confirmed {
        return ::Err("more issues than events");
    }
    if issues > 0 {
        if std.json.kind(first) != "string" || std.json.text(first) == "" {
            return ::Err("expected nonempty first_id");
        }
        return ::Ok(::Check(std.json.text(first)));
    }
    if std.json.kind(first) != "null" {
        return ::Err("expected null first_id");
    }
    if pending > 0 {
        return ::Ok(::Wait(pending));
    }
    return ::Ok(::Clear);
}

func test_missing_id_is_not_null() {
    match decide("{\\"pending\\":0,\\"confirmed\\":1,\\"issues\\":0}") {
        Err(why) {
            assert(why == "field \\"first_id\\": missing", why);
        }
        Ok(action) {
            assert(false, "accepted incomplete summary");
        }
    }
}

func main() -> Int {
    let input = try_read_stdin();
    if !input.ok {
        eprint(input.error);
        return 1;
    }
    match decide(input.value) {
        Err(why) {
            eprint(why);
            return 1;
        }
        Ok(action) {
            match action {
                Clear {
                    print("clear");
                }
                Wait(n) {
                    print("pending " + str(n));
                }
                Check(id) {
                    print("check " + std.json.quote(id));
                    return 3;
                }
            }
            return 0;
        }
    }
}
`,input:`{"pending":1,"confirmed":0,"issues":1,"first_id":"s1"}
`,args:[],group:"Программы из курса",href:"50-json-fields.html#example-5"},{id:"51-json-patch-1.sak",label:"51.1 · 1. Реши, что делать с лимитом",source:`import std.json;
import std.json_field;
import std.result;

func action(row: std.json.Value) -> std.result.Result<String, String> {
    match std.json_field.optional_integer(row, "limit")? {
        Missing {
            return ::Ok("keep");
        }
        Null {
            return ::Ok("clear");
        }
        Present(n) {
            if n < 0 {
                return ::Err("negative limit");
            }
            return ::Ok(f"set {n}");
        }
    }
}

func main() {
    for line in lines(read_stdin()) {
        let doc = std.json.parse(line);
        if !doc.ok {
            print(f"JSON byte {doc.offset}: {doc.error}");
            continue;
        }
        match action(doc.value) {
            Ok(change) {
                print(change);
            }
            Err(why) {
                print(why);
            }
        }
    }
}
`,input:`{}
{"limit":null}
{"limit":0}
{"limit":3}
{"limit":"0"}
{"limit":1.0}
{"limit":-2}
[]
{"limit":1,"limit":2}
`,args:[],group:"Программы из курса",href:"51-json-patch.html#example-1"},{id:"51-json-patch-2.sak",label:"51.2 · 2. Сохрани карточку целиком или откажись от правки",source:`import std.json;
import std.json_field;
import std.option;
import std.result;

struct Card {
    limit: std.option.Option<Int>;
    note: std.option.Option<String>;
}

func choose<T>(old: std.option.Option<T>, change: std.json_field.Field<T>) -> std.option.Option<T> {
    match change {
        Missing {
            return old;
        }
        Null {
            return ::None;
        }
        Present(value) {
            return ::Some(value);
        }
    }
}

func update(old: Card, line: String) -> std.result.Result<Card, String> {
    let doc = std.json.parse(line);
    if !doc.ok {
        return ::Err(doc.error);
    }
    let limit = choose(old.limit, std.json_field.optional_integer(doc.value, "limit")?);
    if std.option.unwrap_or(limit, 0) < 0 {
        return ::Err("negative limit");
    }
    let note = choose(old.note, std.json_field.optional_string(doc.value, "note")?);
    return ::Ok(Card { limit: limit, note: note });
}

func show_limit(limit: std.option.Option<Int>) -> String {
    match limit {
        None {
            return "null";
        }
        Some(n) {
            return str(n);
        }
    }
}

func show_note(note: std.option.Option<String>) -> String {
    match note {
        None {
            return "null";
        }
        Some(s) {
            return std.json.quote(s);
        }
    }
}

func describe(card: Card) -> String {
    return f"limit={show_limit(card.limit)} note={show_note(card.note)}";
}

func test_empty_note_is_present() {
    let card = Card { limit: ::Some(5), note: ::None };
    match update(card, "{\\"note\\":\\"\\"}") {
        Ok(next) {
            assert(describe(next) == "limit=5 note=\\"\\"", describe(next));
        }
        Err(why) {
            assert(false, why);
        }
    }
}

func main() {
    var card = Card { limit: ::Some(5), note: ::Some("tea") };
    for line in lines(read_stdin()) {
        match update(card, line) {
            Ok(next) {
                card = next;
            }
            Err(why) {
                print(f"rejected: {why}");
            }
        }
        print(describe(card));
    }
}
`,input:`{}
{"limit":0,"note":false}
{"limit":0,"note":""}
{"note":"null"}
{"note":null}
{"limit":null}
{"limit":null}
`,args:[],group:"Программы из курса",href:"51-json-patch.html#example-2"},{id:"51-json-patch-3.sak",label:"51.3 · 3. Останови запоздавшее обновление",source:`import std.json;
import std.json_field;
import std.result;

enum Pickup {
    Off;
    On(Bool);
}

func describe(pickup: Pickup) -> String {
    match pickup {
        Off {
            return "off";
        }
        On(express) {
            return f"on express={express}";
        }
    }
}

func accept(old: Pickup, version: Int, line: String) -> std.result.Result<Pickup, String> {
    let doc = std.json.parse(line);
    if !doc.ok {
        return ::Err(doc.error);
    }
    let expected = std.json_field.integer(doc.value, "version")?;
    if expected != version {
        return ::Err(f"stale version {expected}");
    }
    match std.json_field.optional_object(doc.value, "pickup")? {
        Missing {
            return ::Ok(old);
        }
        Null {
            return ::Ok(::Off);
        }
        Present(settings) {
            match std.json_field.optional_boolean(settings, "express")? {
                Missing {
                    return ::Ok(old);
                }
                Null {
                    return ::Err("express cannot be null");
                }
                Present(flag) {
                    return ::Ok(::On(flag));
                }
            }
        }
    }
}

func test_stale_request() {
    match accept(::On(false), 8, "{\\"version\\":7,\\"pickup\\":null}") {
        Ok(value) {
            assert(false, describe(value));
        }
        Err(why) {
            assert(why == "stale version 7", why);
        }
    }
}

func main() {
    var pickup = Pickup::On(true);
    var version = 7;
    for line in lines(read_stdin()) {
        match accept(pickup, version, line) {
            Ok(next) {
                pickup = next;
                version = version + 1;
            }
            Err(why) {
                print(f"rejected: {why}");
            }
        }
        print(f"v{version} {describe(pickup)}");
    }
}
`,input:`{"version":7,"pickup":{"express":false}}
{"version":7,"pickup":null}
{"version":8,"pickup":{"express":null}}
{"version":8,"pickup":null}
{"version":9,"pickup":{}}
{"version":10,"pickup":{"express":true}}
`,args:[],group:"Программы из курса",href:"51-json-patch.html#example-3"},{id:"52-storage-1.sak",label:"52.1 · 1. Выбери диапазон до вычисления",source:`func main() {
    let maximum: U8 = 255;
    let next: Int = to_int(maximum) + 1;
    let result = try_to_u8(next);
    print(maximum);
    print(next);
    print(result.ok);
    if !result.ok {
        print(to_u16(next));
    }
}
`,input:"",args:[],group:"Программы из курса",href:"52-storage.html#example-1"},{id:"52-storage-2.sak",label:"52.2 · 2. Распознай повтор сообщения",source:`struct Chat {
    last: U32;
    unread: U32;
}

func receive(chat: Chat, seq: U32) -> Chat {
    if seq <= chat.last {
        return chat;
    }
    return Chat { last: seq, unread: chat.unread + 1 };
}

func test_full_counter() {
    let full = Chat { last: 4294967295, unread: 4294967295 };
    assert(receive(full, 4294967295).unread == full.unread, "duplicate");
}

func main() {
    var chats = array_filled(3, Chat { last: 0, unread: 0 });
    chats[1] = receive(chats[1], 8);
    chats[1] = receive(chats[1], 8);
    chats[1] = receive(chats[1], 10);
    print(chats[1].unread);
    chats[1] = Chat { last: chats[1].last, unread: 0 };
    chats[1] = receive(chats[1], 9);
    print(chats[1].unread);
    chats[1] = receive(chats[1], 11);
    for i, chat in chats {
        print(f"{i} {chat.last} {chat.unread}");
    }
}
`,input:"",args:[],group:"Программы из курса",href:"52-storage.html#example-2"},{id:"52-storage-3.sak",label:"52.3 · 3. Измени байты, сохрани исходник",source:`import std.binary;

func main() {
    let original = encode_utf8("MSG") + bytes_from([1]);
    var data = byte_array(original);
    data[3] = 2;
    let saved = bytes_from(data);
    data[3] = 255;
    print(std.binary.hex(original));
    print(std.binary.hex(saved));
    let alias = data;
    let packet = take_bytes(data);
    print(byte_at(packet, 3));
    print(len(alias));
    push(data, 7);
    print(byte_at(packet, 3));
}
`,input:"",args:[],group:"Программы из курса",href:"52-storage.html#example-3"},{id:"52-storage-4.sak",label:"52.4 · 4. Сохрани последние семь байт потока",source:`func main() -> Int {
    var tail: Array<U8> = array_filled(7, 0);
    var used = 0;
    while true {
        let part = try_read_chunk(3);
        if !part.ok {
            eprint(part.error);
            return 1;
        }
        let n = len(part.value);
        if n == 0 {
            break;
        }
        let keep = min(used, len(tail) - n);
        copy_into(tail, 0, tail, used - keep, keep);
        copy_into(tail, keep, part.value, 0, n);
        used = keep + n;
    }
    let end = slice(take_bytes(tail), 0, used);
    let text = try_decode_utf8(end);
    if !text.ok {
        eprint(text.error);
        return 1;
    }
    print(text.value);
    return 0;
}
`,input:"Привет!",args:[],group:"Программы из курса",href:"52-storage.html#example-4"}];var ps=[],pa=[];(()=>{let i="lc,34,7n,7,7b,19,,,,2,,2,,,20,b,1c,l,g,,2t,7,2,6,2,2,,4,z,,u,r,2j,b,1m,9,9,,o,4,,9,,3,,5,17,3,1n,9,16,o,,x,1i,3,,i,,7,a,2,t,3,1k,,,7,2,2,2,3,9,,a,2,q,,2,3,1k,,,5,4,2,2,3,3,,u,2,3,,b,3,1k,,,8,,3,,3,k,2,m,6,,3,1k,,,7,2,2,2,3,7,3,a,2,u,,1n,5,3,3,,4,9,,14,5,1j,,,7,,3,,4,7,2,b,2,t,3,1k,,,7,,3,,4,7,2,b,2,f,,c,4,1j,2,,7,,3,,4,9,,a,2,t,3,1y,,4,6,,,,8,i,2,1p,,,8,c,8,2q,,,a,b,7,21,2,r,,,,,,4,2,1d,k,,2,5,b,,10,9,,2u,b,,6,n,4,4,3,g,4,d,,,3,6,,f,,jj,3,qa,4,s,3,t,2,u,2,1s,w,9,,19,3,,,39,2,y,,3a,c,4,c,63,5,1l,a,,,,,2,o,2,,1c,1a,2,c,k,5,1b,h,12,9,c,3,u,d,1k,e,1c,k,48,3,,l,4,,6,,2,3,5i,1s,ek,,5f,x,2da,3,3x,,2o,w,fe,6,2x,2,n9w,4,,a,w,2,28,2,7k,,3,,4,,n,5,4,,2b,2,1e,i,q,i,d,,12,8,p,d,18,4,1b,e,10,,1v,e,c,,8,2,1a,,1f,,,3,2,2,5,2,,,15,5,5,2,6k,8,,2,fn4,,kh,g,g,g,a6,2,gt,,6a,,45,5,1ae,3,,2,5,4,14,3,4,,4l,2,fx,4,1t,5,8t,2,25,6,1y,b,1d,4,3e,3,1h,f,15,,2,2,a,4,19,b,7,,1p,3,10,e,g,2,18,,c,3,1c,e,8,4,,2,2k,c,6,,2,,4d,c,l,4,1j,2,,7,2,2,2,3,9,,a,2,2,7,3,5,1v,9,,,2,,,4,,5,,,e,2,2a,i,n,,29,k,6j,7,2,9,r,2,2a,h,2y,d,2t,3,2,a,74,f,6t,6,,2,2,4,,,,2,3x,7,2,7,3,,s,a,14,7,,4,8,,9,b,1a,g,5i,8,5j,8,,8,2a,m,,e,3e,6,3,,,2,,7,,,1u,5,,2,,5,9n,4,9,2,,,1c,7,3,5,n,,44l,,6,f,8ug,i,1xc,5,1n,7,t4,,,1j,7,4,29,,b,2,f57,2,3mp,1a,2,n,f2,5,3,6,8,8,2,7,u,4,44,3,1iz,1j,4,1e,8,,e,,m,5,,f,11s,7,,h,2,7,,2,,5,2s,,4g,7,af,,1p,4,e4,4,72,2,6r,,2,,7,2,5,,d6,7,31,7,240,5".split(",").map(e=>e?parseInt(e,36):1);for(let e=0,t=0;e<i.length;e++)(e%2?pa:ps).push(t=t+i[e])})();function ju(i){if(i<768)return!1;for(let e=0,t=ps.length;;){let n=e+t>>1;if(i<ps[n])t=n;else if(i>=pa[n])e=n+1;else return!0;if(e==t)return!1}}function fa(i){return i>=127462&&i<=127487}var ua=8205;function ma(i,e,t=!0,n=!0){return(t?ga:Hu)(i,e,n)}function ga(i,e,t){if(e==i.length)return e;e&&ya(i.charCodeAt(e))&&ba(i.charCodeAt(e-1))&&e--;let n=ds(i,e);for(e+=da(n);e<i.length;){let r=ds(i,e);if(n==ua||r==ua||t&&ju(r))e+=da(r),n=r;else if(fa(r)){let s=0,o=e-2;for(;o>=0&&fa(ds(i,o));)s++,o-=2;if(s%2==0)break;e+=2}else break}return e}function Hu(i,e,t){for(;e>1;){let n=ga(i,e-2,t);if(n<e)return n;e--}return 0}function ds(i,e){let t=i.charCodeAt(e);if(!ba(t)||e+1==i.length)return t;let n=i.charCodeAt(e+1);return ya(n)?(t-55296<<10)+(n-56320)+65536:t}function ya(i){return i>=56320&&i<57344}function ba(i){return i>=55296&&i<56320}function da(i){return i<65536?1:2}var N=class i{lineAt(e){if(e<0||e>this.length)throw new RangeError(`Invalid position ${e} in document of length ${this.length}`);return this.lineInner(e,!1,1,0)}line(e){if(e<1||e>this.lines)throw new RangeError(`Invalid line number ${e} in ${this.lines}-line document`);return this.lineInner(e,!0,1,0)}replace(e,t,n){[e,t]=sn(this,e,t);let r=[];return this.decompose(0,e,r,2),n.length&&n.decompose(0,n.length,r,3),this.decompose(t,this.length,r,1),tn.from(r,this.length-(t-e)+n.length)}append(e){return this.replace(this.length,this.length,e)}slice(e,t=this.length){[e,t]=sn(this,e,t);let n=[];return this.decompose(e,t,n,0),tn.from(n,t-e)}eq(e){if(e==this)return!0;if(e.length!=this.length||e.lines!=this.lines)return!1;let t=this.scanIdentical(e,1),n=this.length-this.scanIdentical(e,-1),r=new It(this),s=new It(e);for(let o=t,l=t;;){if(r.next(o),s.next(o),o=0,r.lineBreak!=s.lineBreak||r.done!=s.done||r.value!=s.value)return!1;if(l+=r.value.length,r.done||l>=n)return!0}}iter(e=1){return new It(this,e)}iterRange(e,t=this.length){return new Wi(this,e,t)}iterLines(e,t){let n;if(e==null)n=this.iter();else{t==null&&(t=this.lines+1);let r=this.line(e).from;n=this.iterRange(r,Math.max(r,t==this.lines+1?this.length:t<=1?0:this.line(t-1).to))}return new ji(n)}toString(){return this.sliceString(0)}toJSON(){let e=[];return this.flatten(e),e}constructor(){}static of(e){if(e.length==0)throw new RangeError("A document must have at least one line");return e.length==1&&!e[0]?i.empty:e.length<=32?new Ce(e):tn.from(Ce.split(e,[]))}},Ce=class i extends N{constructor(e,t=Vu(e)){super(),this.text=e,this.length=t}get lines(){return this.text.length}get children(){return null}lineInner(e,t,n,r){for(let s=0;;s++){let o=this.text[s],l=r+o.length;if((t?n:l)>=e)return new gs(r,l,n,o);r=l+1,n++}}decompose(e,t,n,r){let s=e<=0&&t>=this.length?this:new i(xa(this.text,e,t),Math.min(t,this.length)-Math.max(0,e));if(r&1){let o=n.pop(),l=Fi(s.text,o.text.slice(),0,s.length);if(l.length<=32)n.push(new i(l,o.length+s.length));else{let a=l.length>>1;n.push(new i(l.slice(0,a)),new i(l.slice(a)))}}else n.push(s)}replace(e,t,n){if(!(n instanceof i))return super.replace(e,t,n);[e,t]=sn(this,e,t);let r=Fi(this.text,Fi(n.text,xa(this.text,0,e)),t),s=this.length+n.length-(t-e);return r.length<=32?new i(r,s):tn.from(i.split(r,[]),s)}sliceString(e,t=this.length,n=`
`){[e,t]=sn(this,e,t);let r="";for(let s=0,o=0;s<=t&&o<this.text.length;o++){let l=this.text[o],a=s+l.length;s>e&&o&&(r+=n),e<a&&t>s&&(r+=l.slice(Math.max(0,e-s),t-s)),s=a+1}return r}flatten(e){for(let t of this.text)e.push(t)}scanIdentical(){return 0}static split(e,t){let n=[],r=-1;for(let s of e)n.push(s),r+=s.length+1,n.length==32&&(t.push(new i(n,r)),n=[],r=-1);return r>-1&&t.push(new i(n,r)),t}},tn=class i extends N{constructor(e,t){super(),this.children=e,this.length=t,this.lines=0;for(let n of e)this.lines+=n.lines}lineInner(e,t,n,r){for(let s=0;;s++){let o=this.children[s],l=r+o.length,a=n+o.lines-1;if((t?a:l)>=e)return o.lineInner(e,t,n,r);r=l+1,n=a+1}}decompose(e,t,n,r){for(let s=0,o=0;o<=t&&s<this.children.length;s++){let l=this.children[s],a=o+l.length;if(e<=a&&t>=o){let h=r&((o<=e?1:0)|(a>=t?2:0));o>=e&&a<=t&&!h?n.push(l):l.decompose(e-o,t-o,n,h)}o=a+1}}replace(e,t,n){if([e,t]=sn(this,e,t),n.lines<this.lines)for(let r=0,s=0;r<this.children.length;r++){let o=this.children[r],l=s+o.length;if(e>=s&&t<=l){let a=o.replace(e-s,t-s,n),h=this.lines-o.lines+a.lines;if(a.lines<h>>4&&a.lines>h>>6){let c=this.children.slice();return c[r]=a,new i(c,this.length-(t-e)+n.length)}return super.replace(s,l,a)}s=l+1}return super.replace(e,t,n)}sliceString(e,t=this.length,n=`
`){[e,t]=sn(this,e,t);let r="";for(let s=0,o=0;s<this.children.length&&o<=t;s++){let l=this.children[s],a=o+l.length;o>e&&s&&(r+=n),e<a&&t>o&&(r+=l.sliceString(e-o,t-o,n)),o=a+1}return r}flatten(e){for(let t of this.children)t.flatten(e)}scanIdentical(e,t){if(!(e instanceof i))return 0;let n=0,[r,s,o,l]=t>0?[0,0,this.children.length,e.children.length]:[this.children.length-1,e.children.length-1,-1,-1];for(;;r+=t,s+=t){if(r==o||s==l)return n;let a=this.children[r],h=e.children[s];if(a!=h)return n+a.scanIdentical(h,t);n+=a.length+1}}static from(e,t=e.reduce((n,r)=>n+r.length+1,-1)){let n=0;for(let d of e)n+=d.lines;if(n<32){let d=[];for(let p of e)p.flatten(d);return new Ce(d,t)}let r=Math.max(32,n>>5),s=r<<1,o=r>>1,l=[],a=0,h=-1,c=[];function f(d){let p;if(d.lines>s&&d instanceof i)for(let m of d.children)f(m);else d.lines>o&&(a>o||!a)?(u(),l.push(d)):d instanceof Ce&&a&&(p=c[c.length-1])instanceof Ce&&d.lines+p.lines<=32?(a+=d.lines,h+=d.length+1,c[c.length-1]=new Ce(p.text.concat(d.text),p.length+1+d.length)):(a+d.lines>r&&u(),a+=d.lines,h+=d.length+1,c.push(d))}function u(){a!=0&&(l.push(c.length==1?c[0]:i.from(c,h)),h=-1,a=c.length=0)}for(let d of e)f(d);return u(),l.length==1?l[0]:new i(l,t)}};N.empty=new Ce([""],0);function Vu(i){let e=-1;for(let t of i)e+=t.length+1;return e}function Fi(i,e,t=0,n=1e9){for(let r=0,s=0,o=!0;s<i.length&&r<=n;s++){let l=i[s],a=r+l.length;a>=t&&(a>n&&(l=l.slice(0,n-r)),r<t&&(l=l.slice(t-r)),o?(e[e.length-1]+=l,o=!1):e.push(l)),r=a+1}return e}function xa(i,e,t){return Fi(i,[""],e,t)}var It=class{constructor(e,t=1){this.dir=t,this.done=!1,this.lineBreak=!1,this.value="",this.nodes=[e],this.offsets=[t>0?1:(e instanceof Ce?e.text.length:e.children.length)<<1]}nextInner(e,t){for(this.done=this.lineBreak=!1;;){let n=this.nodes.length-1,r=this.nodes[n],s=this.offsets[n],o=s>>1,l=r instanceof Ce?r.text.length:r.children.length;if(o==(t>0?l:0)){if(n==0)return this.done=!0,this.value="",this;t>0&&this.offsets[n-1]++,this.nodes.pop(),this.offsets.pop()}else if((s&1)==(t>0?0:1)){if(this.offsets[n]+=t,e==0)return this.lineBreak=!0,this.value=`
`,this;e--}else if(r instanceof Ce){let a=r.text[o+(t<0?-1:0)];if(this.offsets[n]+=t,a.length>Math.max(0,e))return this.value=e==0?a:t>0?a.slice(e):a.slice(0,a.length-e),this;e-=a.length}else{let a=r.children[o+(t<0?-1:0)];e>a.length?(e-=a.length,this.offsets[n]+=t):(t<0&&this.offsets[n]--,this.nodes.push(a),this.offsets.push(t>0?1:(a instanceof Ce?a.text.length:a.children.length)<<1))}}}next(e=0){return e<0&&(this.nextInner(-e,-this.dir),e=this.value.length),this.nextInner(e,this.dir)}},Wi=class{constructor(e,t,n){this.value="",this.done=!1,this.cursor=new It(e,t>n?-1:1),this.pos=t>n?e.length:0,this.from=Math.min(t,n),this.to=Math.max(t,n)}nextInner(e,t){if(t<0?this.pos<=this.from:this.pos>=this.to)return this.value="",this.done=!0,this;e+=Math.max(0,t<0?this.pos-this.to:this.from-this.pos);let n=t<0?this.pos-this.from:this.to-this.pos;e>n&&(e=n),n-=e;let{value:r}=this.cursor.next(e);return this.pos+=(r.length+e)*t,this.value=r.length<=n?r:t<0?r.slice(r.length-n):r.slice(0,n),this.done=!this.value,this}next(e=0){return e<0?e=Math.max(e,this.from-this.pos):e>0&&(e=Math.min(e,this.to-this.pos)),this.nextInner(e,this.cursor.dir)}get lineBreak(){return this.cursor.lineBreak&&this.value!=""}},ji=class{constructor(e){this.inner=e,this.afterBreak=!0,this.value="",this.done=!1}next(e=0){let{done:t,lineBreak:n,value:r}=this.inner.next(e);return t&&this.afterBreak?(this.value="",this.afterBreak=!1):t?(this.done=!0,this.value=""):n?this.afterBreak?this.value="":(this.afterBreak=!0,this.next()):(this.value=r,this.afterBreak=!1),this}get lineBreak(){return!1}};typeof Symbol<"u"&&(N.prototype[Symbol.iterator]=function(){return this.iter()},It.prototype[Symbol.iterator]=Wi.prototype[Symbol.iterator]=ji.prototype[Symbol.iterator]=function(){return this});var gs=class{constructor(e,t,n,r){this.from=e,this.to=t,this.number=n,this.text=r}get length(){return this.to-this.from}};function sn(i,e,t){return e=Math.max(0,Math.min(i.length,e)),[e,Math.max(e,Math.min(i.length,t))]}function Z(i,e,t=!0,n=!0){return ma(i,e,t,n)}function qu(i){return i>=56320&&i<57344}function zu(i){return i>=55296&&i<56320}function ue(i,e){let t=i.charCodeAt(e);if(!zu(t)||e+1==i.length)return t;let n=i.charCodeAt(e+1);return qu(n)?(t-55296<<10)+(n-56320)+65536:t}function Hn(i){return i<=65535?String.fromCharCode(i):(i-=65536,String.fromCharCode((i>>10)+55296,(i&1023)+56320))}function Ae(i){return i<65536?1:2}var ys=/\r\n?|\n/,fe=(function(i){return i[i.Simple=0]="Simple",i[i.TrackDel=1]="TrackDel",i[i.TrackBefore=2]="TrackBefore",i[i.TrackAfter=3]="TrackAfter",i})(fe||(fe={})),rt=class i{constructor(e){this.sections=e}get length(){let e=0;for(let t=0;t<this.sections.length;t+=2)e+=this.sections[t];return e}get newLength(){let e=0;for(let t=0;t<this.sections.length;t+=2){let n=this.sections[t+1];e+=n<0?this.sections[t]:n}return e}get empty(){return this.sections.length==0||this.sections.length==2&&this.sections[1]<0}iterGaps(e){for(let t=0,n=0,r=0;t<this.sections.length;){let s=this.sections[t++],o=this.sections[t++];o<0?(e(n,r,s),r+=s):r+=o,n+=s}}iterChangedRanges(e,t=!1){bs(this,e,t)}get invertedDesc(){let e=[];for(let t=0;t<this.sections.length;){let n=this.sections[t++],r=this.sections[t++];r<0?e.push(n,r):e.push(r,n)}return new i(e)}composeDesc(e){return this.empty?e:e.empty?this:Ca(this,e)}mapDesc(e,t=!1){return e.empty?this:xs(this,e,t)}mapPos(e,t=-1,n=fe.Simple){let r=0,s=0;for(let o=0;o<this.sections.length;){let l=this.sections[o++],a=this.sections[o++],h=r+l;if(a<0){if(h>e)return s+(e-r);s+=l}else{if(n!=fe.Simple&&h>=e&&(n==fe.TrackDel&&r<e&&h>e||n==fe.TrackBefore&&r<e||n==fe.TrackAfter&&h>e))return null;if(h>e||h==e&&t<0&&!l)return e==r||t<0?s:s+a;s+=a}r=h}if(e>r)throw new RangeError(`Position ${e} is out of range for changeset of length ${r}`);return s}touchesRange(e,t=e){for(let n=0,r=0;n<this.sections.length&&r<=t;){let s=this.sections[n++],o=this.sections[n++],l=r+s;if(o>=0&&r<=t&&l>=e)return r<e&&l>t?"cover":!0;r=l}return!1}toString(){let e="";for(let t=0;t<this.sections.length;){let n=this.sections[t++],r=this.sections[t++];e+=(e?" ":"")+n+(r>=0?":"+r:"")}return e}toJSON(){return this.sections}static fromJSON(e){if(!Array.isArray(e)||e.length%2||e.some(t=>typeof t!="number"))throw new RangeError("Invalid JSON representation of ChangeDesc");return new i(e)}static create(e){return new i(e)}},me=class i extends rt{constructor(e,t){super(e),this.inserted=t}apply(e){if(this.length!=e.length)throw new RangeError("Applying change set to a document with the wrong length");return bs(this,(t,n,r,s,o)=>e=e.replace(r,r+(n-t),o),!1),e}mapDesc(e,t=!1){return xs(this,e,t,!0)}invert(e){let t=this.sections.slice(),n=[];for(let r=0,s=0;r<t.length;r+=2){let o=t[r],l=t[r+1];if(l>=0){t[r]=l,t[r+1]=o;let a=r>>1;for(;n.length<a;)n.push(N.empty);n.push(o?e.slice(s,s+o):N.empty)}s+=o}return new i(t,n)}compose(e){return this.empty?e:e.empty?this:Ca(this,e,!0)}map(e,t=!1){return e.empty?this:xs(this,e,t,!0)}iterChanges(e,t=!1){bs(this,e,t)}get desc(){return rt.create(this.sections)}filter(e){let t=[],n=[],r=[],s=new Lt(this);e:for(let o=0,l=0;;){let a=o==e.length?1e9:e[o++];for(;l<a||l==a&&s.len==0;){if(s.done)break e;let c=Math.min(s.len,a-l);ce(r,c,-1);let f=s.ins==-1?-1:s.off==0?s.ins:0;ce(t,c,f),f>0&&dt(n,t,s.text),s.forward(c),l+=c}let h=e[o++];for(;l<h;){if(s.done)break e;let c=Math.min(s.len,h-l);ce(t,c,-1),ce(r,c,s.ins==-1?-1:s.off==0?s.ins:0),s.forward(c),l+=c}}return{changes:new i(t,n),filtered:rt.create(r)}}toJSON(){let e=[];for(let t=0;t<this.sections.length;t+=2){let n=this.sections[t],r=this.sections[t+1];r<0?e.push(n):r==0?e.push([n]):e.push([n].concat(this.inserted[t>>1].toJSON()))}return e}static of(e,t,n){let r=[],s=[],o=0,l=null;function a(c=!1){if(!c&&!r.length)return;o<t&&ce(r,t-o,-1);let f=new i(r,s);l=l?l.compose(f.map(l)):f,r=[],s=[],o=0}function h(c){if(Array.isArray(c))for(let f of c)h(f);else if(c instanceof i){if(c.length!=t)throw new RangeError(`Mismatched change set length (got ${c.length}, expected ${t})`);a(),l=l?l.compose(c.map(l)):c}else{let{from:f,to:u=f,insert:d}=c;if(f>u||f<0||u>t)throw new RangeError(`Invalid change range ${f} to ${u} (in doc of length ${t})`);let p=d?typeof d=="string"?N.of(d.split(n||ys)):d:N.empty,m=p.length;if(f==u&&m==0)return;f<o&&a(),f>o&&ce(r,f-o,-1),ce(r,u-f,m),dt(s,r,p),o=u}}return h(e),a(!l),l}static empty(e){return new i(e?[e,-1]:[],[])}static fromJSON(e){if(!Array.isArray(e))throw new RangeError("Invalid JSON representation of ChangeSet");let t=[],n=[];for(let r=0;r<e.length;r++){let s=e[r];if(typeof s=="number")t.push(s,-1);else{if(!Array.isArray(s)||typeof s[0]!="number"||s.some((o,l)=>l&&typeof o!="string"))throw new RangeError("Invalid JSON representation of ChangeSet");if(s.length==1)t.push(s[0],0);else{for(;n.length<r;)n.push(N.empty);n[r]=N.of(s.slice(1)),t.push(s[0],n[r].length)}}}return new i(t,n)}static createSet(e,t){return new i(e,t)}};function ce(i,e,t,n=!1){if(e==0&&t<=0)return;let r=i.length-2;r>=0&&t<=0&&t==i[r+1]?i[r]+=e:r>=0&&e==0&&i[r]==0?i[r+1]+=t:n?(i[r]+=e,i[r+1]+=t):i.push(e,t)}function dt(i,e,t){if(t.length==0)return;let n=e.length-2>>1;if(n<i.length)i[i.length-1]=i[i.length-1].append(t);else{for(;i.length<n;)i.push(N.empty);i.push(t)}}function bs(i,e,t){let n=i.inserted;for(let r=0,s=0,o=0;o<i.sections.length;){let l=i.sections[o++],a=i.sections[o++];if(a<0)r+=l,s+=l;else{let h=r,c=s,f=N.empty;for(;h+=l,c+=a,a&&n&&(f=f.append(n[o-2>>1])),!(t||o==i.sections.length||i.sections[o+1]<0);)l=i.sections[o++],a=i.sections[o++];e(r,h,s,c,f),r=h,s=c}}}function xs(i,e,t,n=!1){let r=[],s=n?[]:null,o=new Lt(i),l=new Lt(e);for(let a=-1;;){if(o.done&&l.len||l.done&&o.len)throw new Error("Mismatched change set lengths");if(o.ins==-1&&l.ins==-1){let h=Math.min(o.len,l.len);ce(r,h,-1),o.forward(h),l.forward(h)}else if(l.ins>=0&&(o.ins<0||a==o.i||o.off==0&&(l.len<o.len||l.len==o.len&&!t))){let h=l.len;for(ce(r,l.ins,-1);h;){let c=Math.min(o.len,h);o.ins>=0&&a<o.i&&o.len<=c&&(ce(r,0,o.ins),s&&dt(s,r,o.text),a=o.i),o.forward(c),h-=c}l.next()}else if(o.ins>=0){let h=0,c=o.len;for(;c;)if(l.ins==-1){let f=Math.min(c,l.len);h+=f,c-=f,l.forward(f)}else if(l.ins==0&&l.len<c)c-=l.len,l.next();else break;ce(r,h,a<o.i?o.ins:0),s&&a<o.i&&dt(s,r,o.text),a=o.i,o.forward(o.len-c)}else{if(o.done&&l.done)return s?me.createSet(r,s):rt.create(r);throw new Error("Mismatched change set lengths")}}}function Ca(i,e,t=!1){let n=[],r=t?[]:null,s=new Lt(i),o=new Lt(e);for(let l=!1;;){if(s.done&&o.done)return r?me.createSet(n,r):rt.create(n);if(s.ins==0)ce(n,s.len,0,l),s.next();else if(o.len==0&&!o.done)ce(n,0,o.ins,l),r&&dt(r,n,o.text),o.next();else{if(s.done||o.done)throw new Error("Mismatched change set lengths");{let a=Math.min(s.len2,o.len),h=n.length;if(s.ins==-1){let c=o.ins==-1?-1:o.off?0:o.ins;ce(n,a,c,l),r&&c&&dt(r,n,o.text)}else o.ins==-1?(ce(n,s.off?0:s.len,a,l),r&&dt(r,n,s.textBit(a))):(ce(n,s.off?0:s.len,o.off?0:o.ins,l),r&&!o.off&&dt(r,n,o.text));l=(s.ins>a||o.ins>=0&&o.len>a)&&(l||n.length>h),s.forward2(a),o.forward(a)}}}}var Lt=class{constructor(e){this.set=e,this.i=0,this.next()}next(){let{sections:e}=this.set;this.i<e.length?(this.len=e[this.i++],this.ins=e[this.i++]):(this.len=0,this.ins=-2),this.off=0}get done(){return this.ins==-2}get len2(){return this.ins<0?this.len:this.ins}get text(){let{inserted:e}=this.set,t=this.i-2>>1;return t>=e.length?N.empty:e[t]}textBit(e){let{inserted:t}=this.set,n=this.i-2>>1;return n>=t.length&&!e?N.empty:t[n].slice(this.off,e==null?void 0:this.off+e)}forward(e){e==this.len?this.next():(this.len-=e,this.off+=e)}forward2(e){this.ins==-1?this.forward(e):e==this.ins?this.next():(this.ins-=e,this.off+=e)}},Dt=class i{constructor(e,t,n,r){this.from=e,this.to=t,this.flags=n,this.goalColumn=r}get anchor(){return this.flags&32?this.to:this.from}get head(){return this.flags&32?this.from:this.to}get empty(){return this.from==this.to}get assoc(){return this.flags&8?-1:this.flags&16?1:0}get undirectional(){return(this.flags&64)>0}get bidiLevel(){let e=this.flags&7;return e==7?null:e}map(e,t=-1){let n,r;return this.empty?n=r=e.mapPos(this.from,t):(n=e.mapPos(this.from,1),r=e.mapPos(this.to,-1)),n==this.from&&r==this.to?this:new i(n,r,this.flags,this.goalColumn)}extend(e,t=e,n=0){if(e<=this.anchor&&t>=this.anchor)return b.range(e,t,void 0,void 0,n);let r=Math.abs(e-this.anchor)>Math.abs(t-this.anchor)?e:t;return b.range(this.anchor,r,void 0,void 0,n)}eq(e,t=!1){return this.anchor==e.anchor&&this.head==e.head&&this.goalColumn==e.goalColumn&&(!t||!this.empty||this.assoc==e.assoc)}toJSON(){return{anchor:this.anchor,head:this.head}}static fromJSON(e){if(!e||typeof e.anchor!="number"||typeof e.head!="number")throw new RangeError("Invalid JSON representation for SelectionRange");return b.range(e.anchor,e.head)}static create(e,t,n,r){return new i(e,t,n,r)}},b=class i{constructor(e,t){this.ranges=e,this.mainIndex=t}map(e,t=-1){return e.empty?this:i.create(this.ranges.map(n=>n.map(e,t)),this.mainIndex)}eq(e,t=!1){if(this.ranges.length!=e.ranges.length||this.mainIndex!=e.mainIndex)return!1;for(let n=0;n<this.ranges.length;n++)if(!this.ranges[n].eq(e.ranges[n],t))return!1;return!0}get main(){return this.ranges[this.mainIndex]}asSingle(){return this.ranges.length==1?this:new i([this.main],0)}addRange(e,t=!0){return i.create([e].concat(this.ranges),t?0:this.mainIndex+1)}replaceRange(e,t=this.mainIndex){let n=this.ranges.slice();return n[t]=e,i.create(n,this.mainIndex)}toJSON(){return{ranges:this.ranges.map(e=>e.toJSON()),main:this.mainIndex}}static fromJSON(e){if(!e||!Array.isArray(e.ranges)||typeof e.main!="number"||e.main>=e.ranges.length)throw new RangeError("Invalid JSON representation for EditorSelection");return new i(e.ranges.map(t=>Dt.fromJSON(t)),e.main)}static single(e,t=e){return new i([i.range(e,t)],0)}static create(e,t=0){if(e.length==0)throw new RangeError("A selection needs at least one range");for(let n=0,r=0;r<e.length;r++){let s=e[r];if(s.empty?s.from<=n:s.from<n)return i.normalized(e.slice(),t);n=s.to}return new i(e,t)}static cursor(e,t=0,n,r){return Dt.create(e,e,(t==0?0:t<0?8:16)|(n==null?7:Math.min(6,n)),r)}static range(e,t,n,r,s){let o=r==null?7:Math.min(6,r);return!s&&e!=t&&(s=t<e?1:-1),s&&(o|=s<0?8:16),t<e?Dt.create(t,e,o|32,n):Dt.create(e,t,o,n)}static undirectionalRange(e,t){return Dt.create(e,t,64,void 0)}static normalized(e,t=0){let n=e[t];e.sort((r,s)=>r.from-s.from),t=e.indexOf(n);for(let r=1;r<e.length;r++){let s=e[r],o=e[r-1];if(s.empty?s.from<=o.to:s.from<o.to){let l=o.from,a=Math.max(s.to,o.to);r<=t&&t--,e.splice(--r,2,s.anchor>s.head?i.range(a,l):i.range(l,a))}}return new i(e,t)}};function Aa(i,e){for(let t of i.ranges)if(t.to>e)throw new RangeError("Selection points outside of document")}var Ds=0,O=class i{constructor(e,t,n,r,s){this.combine=e,this.compareInput=t,this.compare=n,this.isStatic=r,this.id=Ds++,this.default=e([]),this.extensions=typeof s=="function"?s(this):s}get reader(){return this}static define(e={}){return new i(e.combine||(t=>t),e.compareInput||((t,n)=>t===n),e.compare||(e.combine?(t,n)=>t===n:Es),!!e.static,e.enables)}of(e){return new nn([],this,0,e)}compute(e,t){if(this.isStatic)throw new Error("Can't compute a static facet");return new nn(e,this,1,t)}computeN(e,t){if(this.isStatic)throw new Error("Can't compute a static facet");return new nn(e,this,2,t)}from(e,t){return t||(t=n=>n),this.compute([e],n=>t(n.field(e)))}};function Es(i,e){return i==e||i.length==e.length&&i.every((t,n)=>t===e[n])}var nn=class{constructor(e,t,n,r){this.dependencies=e,this.facet=t,this.type=n,this.value=r,this.id=Ds++}dynamicSlot(e){var t;let n=this.value,r=this.facet.compareInput,s=this.id,o=e[s]>>1,l=this.type==2,a=!1,h=!1,c=[];for(let f of this.dependencies)f=="doc"?a=!0:f=="selection"?h=!0:(((t=e[f.id])!==null&&t!==void 0?t:1)&1)==0&&c.push(e[f.id]);return{create(f){return f.values[o]=n(f),1},update(f,u){if(a&&u.docChanged||h&&(u.docChanged||u.selection)||ks(f,c)){let d=n(f);if(l?!ka(d,f.values[o],r):!r(d,f.values[o]))return f.values[o]=d,1}return 0},reconfigure:(f,u)=>{let d,p=u.config.address[s];if(p!=null){let m=zi(u,p);if(this.dependencies.every(g=>g instanceof O?u.facet(g)===f.facet(g):g instanceof te?u.field(g,!1)==f.field(g,!1):!0)||(l?ka(d=n(f),m,r):r(d=n(f),m)))return f.values[o]=m,0}else d=n(f);return f.values[o]=d,1}}}get extension(){return this}};function ka(i,e,t){if(i.length!=e.length)return!1;for(let n=0;n<i.length;n++)if(!t(i[n],e[n]))return!1;return!0}function ks(i,e){let t=!1;for(let n of e)_n(i,n)&1&&(t=!0);return t}function Ku(i,e,t){let n=t.map(a=>i[a.id]),r=t.map(a=>a.type),s=n.filter(a=>!(a&1)),o=i[e.id]>>1;function l(a){let h=[];for(let c=0;c<n.length;c++){let f=zi(a,n[c]);if(r[c]==2)for(let u of f)h.push(u);else h.push(f)}return e.combine(h)}return{create(a){for(let h of n)_n(a,h);return a.values[o]=l(a),1},update(a,h){if(!ks(a,s))return 0;let c=l(a);return e.compare(c,a.values[o])?0:(a.values[o]=c,1)},reconfigure(a,h){let c=ks(a,n),f=h.config.facets[e.id],u=h.facet(e);if(f&&!c&&Es(t,f))return a.values[o]=u,0;let d=l(a);return e.compare(d,u)?(a.values[o]=u,0):(a.values[o]=d,1)}}}var Pi=O.define({static:!0}),te=class i{constructor(e,t,n,r,s){this.id=e,this.createF=t,this.updateF=n,this.compareF=r,this.spec=s,this.provides=void 0}static define(e){let t=new i(Ds++,e.create,e.update,e.compare||((n,r)=>n===r),e);return e.provide&&(t.provides=e.provide(t)),t}create(e){let t=e.facet(Pi).find(n=>n.field==this);return(t?.create||this.createF)(e)}slot(e){let t=e[this.id]>>1;return{create:n=>(n.values[t]=this.create(n),1),update:(n,r)=>{let s=n.values[t],o=this.updateF(s,r);return this.compareF(s,o)?0:(n.values[t]=o,1)},reconfigure:(n,r)=>{let s=n.facet(Pi),o=r.facet(Pi),l;return(l=s.find(a=>a.field==this))&&l!=o.find(a=>a.field==this)?(n.values[t]=l.create(n),1):r.config.address[this.id]!=null?(n.values[t]=r.field(this),0):(n.values[t]=this.create(n),1)}}}init(e){return[this,Pi.of({field:this,create:e})]}get extension(){return this}},Et={lowest:4,low:3,default:2,high:1,highest:0};function Nn(i){return e=>new Hi(e,i)}var _e={highest:Nn(Et.highest),high:Nn(Et.high),default:Nn(Et.default),low:Nn(Et.low),lowest:Nn(Et.lowest)},Hi=class{constructor(e,t){this.inner=e,this.prec=t}get extension(){return this}},Vi=class i{of(e){return new Fn(this,e)}reconfigure(e){return i.reconfigure.of({compartment:this,extension:e})}get(e){return e.config.compartments.get(this)}},Fn=class{constructor(e,t){this.compartment=e,this.inner=t}get extension(){return this}},qi=class i{constructor(e,t,n,r,s,o){for(this.base=e,this.compartments=t,this.dynamicSlots=n,this.address=r,this.staticValues=s,this.facets=o,this.statusTemplate=[];this.statusTemplate.length<n.length;)this.statusTemplate.push(0)}staticFacet(e){let t=this.address[e.id];return t==null?e.default:this.staticValues[t>>1]}static resolve(e,t,n){let r=[],s=Object.create(null),o=new Map;for(let u of $u(e,t,o))u instanceof te?r.push(u):(s[u.facet.id]||(s[u.facet.id]=[])).push(u);let l=Object.create(null),a=[],h=[];for(let u of r)l[u.id]=h.length<<1,h.push(d=>u.slot(d));let c=n?.config.facets;for(let u in s){let d=s[u],p=d[0].facet,m=c&&c[u]||[];if(d.every(g=>g.type==0))if(l[p.id]=a.length<<1|1,Es(m,d))a.push(n.facet(p));else{let g=p.combine(d.map(y=>y.value));a.push(n&&p.compare(g,n.facet(p))?n.facet(p):g)}else{for(let g of d)g.type==0?(l[g.id]=a.length<<1|1,a.push(g.value)):(l[g.id]=h.length<<1,h.push(y=>g.dynamicSlot(y)));l[p.id]=h.length<<1,h.push(g=>Ku(g,p,d))}}let f=h.map(u=>u(l));return new i(e,o,f,l,a,s)}};function $u(i,e,t){let n=[[],[],[],[],[]],r=new Map;function s(o,l){let a=r.get(o);if(a!=null){if(a<=l)return;let h=n[a].indexOf(o);h>-1&&n[a].splice(h,1),o instanceof Fn&&t.delete(o.compartment)}if(r.set(o,l),Array.isArray(o))for(let h of o)s(h,l);else if(o instanceof Fn){if(t.has(o.compartment))throw new RangeError("Duplicate use of compartment in extensions");let h=e.get(o.compartment)||o.inner;t.set(o.compartment,h),s(h,l)}else if(o instanceof Hi)s(o.inner,o.prec);else if(o instanceof te)n[l].push(o),o.provides&&s(o.provides,l);else if(o instanceof nn)n[l].push(o),o.facet.extensions&&s(o.facet.extensions,Et.default);else{let h=o.extension;if(!h)throw new Error(`Unrecognized extension value in extension set (${o}).`);if(h==o)throw new Error(`Unrecognized extension value in extension set (${o}). This sometimes happens because multiple instances of @codemirror/state are loaded, breaking instanceof checks.`);s(h,l)}}return s(i,Et.default),n.reduce((o,l)=>o.concat(l))}function _n(i,e){if(e&1)return 2;let t=e>>1,n=i.status[t];if(n==4)throw new Error("Cyclic dependency between fields and/or facets");if(n&2)return n;i.status[t]=4;let r=i.computeSlot(i,i.config.dynamicSlots[t]);return i.status[t]=2|r}function zi(i,e){return e&1?i.config.staticValues[e>>1]:i.values[e>>1]}var Ma=O.define(),vs=O.define({combine:i=>i.some(e=>e),static:!0}),Ta=O.define({combine:i=>i.length?i[0]:void 0,static:!0}),Oa=O.define(),Da=O.define(),Ea=O.define(),Ba=O.define({combine:i=>i.length?i[0]:!1}),xe=class{constructor(e,t){this.type=e,this.value=t}static define(){return new ws}},ws=class{of(e){return new xe(this,e)}},Ss=class{constructor(e){this.map=e}of(e){return new R(this,e)}},R=class i{constructor(e,t){this.type=e,this.value=t}map(e){let t=this.type.map(this.value,e);return t===void 0?void 0:t==this.value?this:new i(this.type,t)}is(e){return this.type==e}static define(e={}){return new Ss(e.map||(t=>t))}static mapEffects(e,t){if(!e.length)return e;let n=[];for(let r of e){let s=r.map(t);s&&n.push(s)}return n}};R.reconfigure=R.define();R.appendConfig=R.define();var ie=class i{constructor(e,t,n,r,s,o){this.startState=e,this.changes=t,this.selection=n,this.effects=r,this.annotations=s,this.scrollIntoView=o,this._doc=null,this._state=null,n&&Aa(n,t.newLength),s.some(l=>l.type==i.time)||(this.annotations=s.concat(i.time.of(Date.now())))}static create(e,t,n,r,s,o){return new i(e,t,n,r,s,o)}get newDoc(){return this._doc||(this._doc=this.changes.apply(this.startState.doc))}get newSelection(){return this.selection||this.startState.selection.map(this.changes)}get state(){return this._state||this.startState.applyTransaction(this),this._state}annotation(e){for(let t of this.annotations)if(t.type==e)return t.value}get docChanged(){return!this.changes.empty}get reconfigured(){return this.startState.config!=this.state.config}isUserEvent(e){let t=this.annotation(i.userEvent);return!!(t&&(t==e||t.length>e.length&&t.slice(0,e.length)==e&&t[e.length]=="."))}};ie.time=xe.define();ie.userEvent=xe.define();ie.addToHistory=xe.define();ie.remote=xe.define();function Uu(i,e){let t=[];for(let n=0,r=0;;){let s,o;if(n<i.length&&(r==e.length||e[r]>=i[n]))s=i[n++],o=i[n++];else if(r<e.length)s=e[r++],o=e[r++];else return t;!t.length||t[t.length-1]<s?t.push(s,o):t[t.length-1]<o&&(t[t.length-1]=o)}}function Ia(i,e,t){var n;let r,s,o;return t?(r=e.changes,s=me.empty(e.changes.length),o=i.changes.compose(e.changes)):(r=e.changes.map(i.changes),s=i.changes.mapDesc(e.changes,!0),o=i.changes.compose(r)),{changes:o,selection:e.selection?e.selection.map(s):(n=i.selection)===null||n===void 0?void 0:n.map(r),effects:R.mapEffects(i.effects,r).concat(R.mapEffects(e.effects,s)),annotations:i.annotations.length?i.annotations.concat(e.annotations):e.annotations,scrollIntoView:i.scrollIntoView||e.scrollIntoView}}function Cs(i,e,t){let n=e.selection,r=rn(e.annotations);return e.userEvent&&(r=r.concat(ie.userEvent.of(e.userEvent))),{changes:e.changes instanceof me?e.changes:me.of(e.changes||[],t,i.facet(Ta)),selection:n&&(n instanceof b?n:b.single(n.anchor,n.head)),effects:rn(e.effects),annotations:r,scrollIntoView:!!e.scrollIntoView}}function La(i,e,t){let n=Cs(i,e.length?e[0]:{},i.doc.length);e.length&&e[0].filter===!1&&(t=!1);for(let s=1;s<e.length;s++){e[s].filter===!1&&(t=!1);let o=!!e[s].sequential;n=Ia(n,Cs(i,e[s],o?n.changes.newLength:i.doc.length),o)}let r=ie.create(i,n.changes,n.selection,n.effects,n.annotations,n.scrollIntoView);return Ju(t?Gu(r):r)}function Gu(i){let e=i.startState,t=!0;for(let r of e.facet(Oa)){let s=r(i);if(s===!1){t=!1;break}Array.isArray(s)&&(t=t===!0?s:Uu(t,s))}if(t!==!0){let r,s;if(t===!1)s=i.changes.invertedDesc,r=me.empty(e.doc.length);else{let o=i.changes.filter(t);r=o.changes,s=o.filtered.mapDesc(o.changes).invertedDesc}i=ie.create(e,r,i.selection&&i.selection.map(s),R.mapEffects(i.effects,s),i.annotations,i.scrollIntoView)}let n=e.facet(Da);for(let r=n.length-1;r>=0;r--){let s=n[r](i);s instanceof ie?i=s:Array.isArray(s)&&s.length==1&&s[0]instanceof ie?i=s[0]:i=La(e,rn(s),!1)}return i}function Ju(i){let e=i.startState,t=e.facet(Ea),n=i;for(let r=t.length-1;r>=0;r--){let s=t[r](i);s&&Object.keys(s).length&&(n=Ia(n,Cs(e,s,i.changes.newLength),!0))}return n==i?i:ie.create(e,i.changes,i.selection,n.effects,n.annotations,n.scrollIntoView)}var Yu=[];function rn(i){return i==null?Yu:Array.isArray(i)?i:[i]}var U=(function(i){return i[i.Word=0]="Word",i[i.Space=1]="Space",i[i.Other=2]="Other",i})(U||(U={})),Xu=/[\u00df\u0587\u0590-\u05f4\u0600-\u06ff\u3040-\u309f\u30a0-\u30ff\u3400-\u4db5\u4e00-\u9fcc\uac00-\ud7af]/,As;try{As=new RegExp("[\\p{Alphabetic}\\p{Number}_]","u")}catch{}function Qu(i){if(As)return As.test(i);for(let e=0;e<i.length;e++){let t=i[e];if(/\w/.test(t)||t>""&&(t.toUpperCase()!=t.toLowerCase()||Xu.test(t)))return!0}return!1}function Zu(i){return e=>{if(!/\S/.test(e))return U.Space;if(Qu(e))return U.Word;for(let t=0;t<i.length;t++)if(e.indexOf(i[t])>-1)return U.Word;return U.Other}}var j=class i{constructor(e,t,n,r,s,o){this.config=e,this.doc=t,this.selection=n,this.values=r,this.status=e.statusTemplate.slice(),this.computeSlot=s,o&&(o._state=this);for(let l=0;l<this.config.dynamicSlots.length;l++)_n(this,l<<1);this.computeSlot=null}field(e,t=!0){let n=this.config.address[e.id];if(n==null){if(t)throw new RangeError("Field is not present in this state");return}return _n(this,n),zi(this,n)}update(...e){return La(this,e,!0)}applyTransaction(e){let t=this.config,{base:n,compartments:r}=t;for(let l of e.effects)l.is(Vi.reconfigure)?(t&&(r=new Map,t.compartments.forEach((a,h)=>r.set(h,a)),t=null),r.set(l.value.compartment,l.value.extension)):l.is(R.reconfigure)?(t=null,n=l.value):l.is(R.appendConfig)&&(t=null,n=rn(n).concat(l.value));let s;t?s=e.startState.values.slice():(t=qi.resolve(n,r,this),s=new i(t,this.doc,this.selection,t.dynamicSlots.map(()=>null),(a,h)=>h.reconfigure(a,this),null).values);let o=e.startState.facet(vs)?e.newSelection:e.newSelection.asSingle();new i(t,e.newDoc,o,s,(l,a)=>a.update(l,e),e)}replaceSelection(e){return typeof e=="string"&&(e=this.toText(e)),this.changeByRange(t=>({changes:{from:t.from,to:t.to,insert:e},range:b.cursor(t.from+e.length,-1)}))}changeByRange(e){let t=this.selection,n=e(t.ranges[0]),r=this.changes(n.changes),s=[n.range],o=rn(n.effects);for(let l=1;l<t.ranges.length;l++){let a=e(t.ranges[l]),h=this.changes(a.changes),c=h.map(r);for(let u=0;u<l;u++)s[u]=s[u].map(c);let f=r.mapDesc(h,!0);s.push(a.range.map(f)),r=r.compose(c),o=R.mapEffects(o,c).concat(R.mapEffects(rn(a.effects),f))}return{changes:r,selection:b.create(s,t.mainIndex),effects:o}}changes(e=[]){return e instanceof me?e:me.of(e,this.doc.length,this.facet(i.lineSeparator))}toText(e){return N.of(e.split(this.facet(i.lineSeparator)||ys))}sliceDoc(e=0,t=this.doc.length){return this.doc.sliceString(e,t,this.lineBreak)}facet(e){let t=this.config.address[e.id];return t==null?e.default:(_n(this,t),zi(this,t))}toJSON(e){let t={doc:this.sliceDoc(),selection:this.selection.toJSON()};if(e)for(let n in e){let r=e[n];r instanceof te&&this.config.address[r.id]!=null&&(t[n]=r.spec.toJSON(this.field(e[n]),this))}return t}static fromJSON(e,t={},n){if(!e||typeof e.doc!="string")throw new RangeError("Invalid JSON representation for EditorState");let r=[];if(n){for(let s in n)if(Object.prototype.hasOwnProperty.call(e,s)){let o=n[s],l=e[s];r.push(o.init(a=>o.spec.fromJSON(l,a)))}}return i.create({doc:e.doc,selection:b.fromJSON(e.selection),extensions:t.extensions?r.concat([t.extensions]):r})}static create(e={}){let t=qi.resolve(e.extensions||[],new Map),n=e.doc instanceof N?e.doc:N.of((e.doc||"").split(t.staticFacet(i.lineSeparator)||ys)),r=e.selection?e.selection instanceof b?e.selection:b.single(e.selection.anchor,e.selection.head):b.single(0);return Aa(r,n.length),t.staticFacet(vs)||(r=r.asSingle()),new i(t,n,r,t.dynamicSlots.map(()=>null),(s,o)=>o.create(s),null)}get tabSize(){return this.facet(i.tabSize)}get lineBreak(){return this.facet(i.lineSeparator)||`
`}get readOnly(){return this.facet(Ba)}phrase(e,...t){for(let n of this.facet(i.phrases))if(Object.prototype.hasOwnProperty.call(n,e)){e=n[e];break}return t.length&&(e=e.replace(/\$(\$|\d*)/g,(n,r)=>{if(r=="$")return"$";let s=+(r||1);return!s||s>t.length?n:t[s-1]})),e}languageDataAt(e,t,n=-1){let r=[];for(let s of this.facet(Ma))for(let o of s(this,t,n))Object.prototype.hasOwnProperty.call(o,e)&&r.push(o[e]);return r}charCategorizer(e){let t=this.languageDataAt("wordChars",e);return Zu(t.length?t[0]:"")}wordAt(e){let{text:t,from:n,length:r}=this.doc.lineAt(e),s=this.charCategorizer(e),o=e-n,l=e-n;for(;o>0;){let a=Z(t,o,!1);if(s(t.slice(a,o))!=U.Word)break;o=a}for(;l<r;){let a=Z(t,l);if(s(t.slice(l,a))!=U.Word)break;l=a}return o==l?null:b.range(o+n,l+n)}};j.allowMultipleSelections=vs;j.tabSize=O.define({combine:i=>i.length?i[0]:4});j.lineSeparator=Ta;j.readOnly=Ba;j.phrases=O.define({compare(i,e){let t=Object.keys(i),n=Object.keys(e);return t.length==n.length&&t.every(r=>i[r]==e[r])}});j.languageData=Ma;j.changeFilter=Oa;j.transactionFilter=Da;j.transactionExtender=Ea;Vi.reconfigure=R.define();function Je(i,e,t={}){let n={};for(let r of i)for(let s of Object.keys(r)){let o=r[s],l=n[s];if(l===void 0)n[s]=o;else if(!(l===o||o===void 0))if(Object.hasOwnProperty.call(t,s))n[s]=t[s](l,o);else throw new Error("Config merge conflict for field "+s)}for(let r in e)n[r]===void 0&&(n[r]=e[r]);return n}var De=class{eq(e){return this==e}range(e,t=e){return Wn.create(e,t,this)}};De.prototype.startSide=De.prototype.endSide=0;De.prototype.point=!1;De.prototype.mapMode=fe.TrackDel;function Bs(i,e){return i==e||i.constructor==e.constructor&&i.eq(e)}var Wn=class i{constructor(e,t,n){this.from=e,this.to=t,this.value=n}static create(e,t,n){return new i(e,t,n)}};function Ms(i,e){return i.from-e.from||i.value.startSide-e.value.startSide}var Ts=class i{constructor(e,t,n,r){this.from=e,this.to=t,this.value=n,this.maxPoint=r}get length(){return en(this.to)}findIndex(e,t,n,r=0){let s=n?this.to:this.from;for(let o=r,l=s.length;;){if(o==l)return o;let a=o+l>>1,h=s[a]-e||(n?this.value[a].endSide:this.value[a].startSide)-t;if(a==o)return h>=0?o:l;h>=0?l=a:o=a+1}}between(e,t,n,r){for(let s=this.findIndex(t,-1e9,!0),o=this.findIndex(n,1e9,!1,s);s<o;s++)if(r(this.from[s]+e,this.to[s]+e,this.value[s])===!1)return!1}map(e,t,n,r,s){let o=[],l=[],a=[],h=-1,c=-1;e:for(let f=0;f<this.value.length;f++){let u=this.value[f],d=this.from[f]+e,p=this.to[f]+e,m,g;if(d==p){let y=t.mapPos(d,u.startSide,u.mapMode);if(y==null||(m=g=y,u.startSide!=u.endSide&&(g=t.mapPos(d,u.endSide),g<m)))continue}else if(m=t.mapPos(d,u.startSide),g=t.mapPos(p,u.endSide),m>g||m==g&&u.startSide>0&&u.endSide<=0)continue;if(!((g-m||u.endSide-u.startSide)<0))if(h<0&&(h=m),u.point&&(c=Math.max(c,g-m)),(m-n||u.startSide-r)>=0)o.push(u),l.push(m-h),a.push(g-h),n=g,r=u.endSide;else{if(m==g)for(let y=o.length;y>0;y--){if((m-(a[y-1]+h)||u.startSide-o[y-1].endSide)>=0){o.splice(y,0,u),l.splice(y,0,m-h),a.splice(y,0,g-h);continue e}if((m-(l[y-1]+h)||u.endSide-o[y-1].startSide)>0)break}s(m,g,u)}}return{mapped:o.length?new i(l,a,o,c):null,pos:h}}},F=class i{constructor(e,t,n,r){this.chunkPos=e,this.chunk=t,this.nextLayer=n,this.maxPoint=r}static create(e,t,n,r){return new i(e,t,n,r)}get length(){let e=this.chunk.length-1;return e<0?0:Math.max(this.chunkEnd(e),this.nextLayer.length)}get size(){if(this.isEmpty)return 0;let e=this.nextLayer.size;for(let t of this.chunk)e+=t.value.length;return e}chunkEnd(e){return this.chunkPos[e]+this.chunk[e].length}update(e){let{add:t=[],sort:n=!1,filterFrom:r=0,filterTo:s=this.length}=e,o=e.filter;if(t.length==0&&!o)return this;if(n&&(t=t.slice().sort(Ms)),this.isEmpty)return t.length?i.of(t):this;let l=new Ki(this,null,-1).goto(0),a=0,h=[],c=new Ge;for(;l.value||a<t.length;)if(a<t.length&&(l.from-t[a].from||l.startSide-t[a].value.startSide)>=0){let f=t[a++];c.addInner(f.from,f.to,f.value,!1)||h.push(f)}else l.rangeIndex==1&&l.chunkIndex<this.chunk.length&&(a==t.length||this.chunkEnd(l.chunkIndex)<t[a].from)&&(!o||r>this.chunkEnd(l.chunkIndex)||s<this.chunkPos[l.chunkIndex])&&c.addChunk(this.chunkPos[l.chunkIndex],this.chunk[l.chunkIndex])?l.nextChunk():((!o||r>l.to||s<l.from||o(l.from,l.to,l.value))&&(c.addInner(l.from,l.to,l.value,!1)||h.push(Wn.create(l.from,l.to,l.value))),l.next());return c.finishInner(this.nextLayer.isEmpty&&!h.length?i.empty:this.nextLayer.update({add:h,filter:o,filterFrom:r,filterTo:s}))}map(e){if(e.empty||this.isEmpty)return this;let t=[],n=[],r=-1,s,o=(a,h,c)=>{s||(s=new Ge),s.addRange(a,h,c,!1)};for(let a=0;a<this.chunk.length;a++){let h=this.chunkPos[a],c=this.chunk[a],f=e.touchesRange(h,h+c.length);if(f===!1)r=Math.max(r,c.maxPoint),t.push(c),n.push(e.mapPos(h));else if(f===!0){let[u,d]=t.length?[en(n)+en(t).length,en(en(t).value).endSide]:[-1,-1],{mapped:p,pos:m}=c.map(h,e,u,d,o);p&&(r=Math.max(r,p.maxPoint),t.push(p),n.push(m))}}let l=this.nextLayer.map(e);return s&&(l=s.finishInner(l)),t.length==0?l:new i(n,t,l||i.empty,r)}between(e,t,n){if(!this.isEmpty){for(let r=0;r<this.chunk.length;r++){let s=this.chunkPos[r],o=this.chunk[r];if(t>=s&&e<=s+o.length&&o.between(s,e-s,t-s,n)===!1)return}this.nextLayer.between(e,t,n)}}iter(e=0){return jn.from([this]).goto(e)}get isEmpty(){return this.nextLayer==this}static iter(e,t=0){return jn.from(e).goto(t)}static compare(e,t,n,r,s=-1){let o=e.filter(f=>f.maxPoint>0||!f.isEmpty&&f.maxPoint>=s),l=t.filter(f=>f.maxPoint>0||!f.isEmpty&&f.maxPoint>=s),a=va(o,l,n),h=new Bt(o,a,s),c=new Bt(l,a,s);n.iterGaps((f,u,d)=>wa(h,f,c,u,d,r)),n.empty&&n.length==0&&wa(h,0,c,0,0,r)}static eq(e,t,n=0,r){r==null&&(r=999999999);let s=e.filter(c=>!c.isEmpty&&t.indexOf(c)<0),o=t.filter(c=>!c.isEmpty&&e.indexOf(c)<0);if(s.length!=o.length)return!1;if(!s.length)return!0;let l=va(s,o),a=new Bt(s,l,0).goto(n),h=new Bt(o,l,0).goto(n);for(;;){if(a.to!=h.to||!Os(a.active,h.active)||a.point&&(!h.point||!Bs(a.point,h.point)))return!1;if(a.to>r)return!0;a.next(),h.next()}}static spans(e,t,n,r,s=-1){let o=new Bt(e,null,s).goto(t),l=t,a=o.openStart;for(;;){let h=Math.min(o.to,n);if(o.point){let c=o.activeForPoint(o.to),f=o.pointFrom<t?c.length+1:o.point.startSide<0?c.length:Math.min(c.length,a);r.point(l,h,o.point,c,f,o.pointRank),a=Math.min(o.openEnd(h),c.length)}else h>l&&(r.span(l,h,o.active,a),a=o.openEnd(h));if(o.to>n)return a+(o.point&&o.to>n?1:0);l=o.to,o.next()}}static of(e,t=!1){let n=new Ge;for(let r of e instanceof Wn?[e]:t?ed(e):e)n.add(r.from,r.to,r.value);return n.finish()}static join(e){if(!e.length)return i.empty;let t=en(e);for(let n=e.length-2;n>=0;n--)for(let r=e[n];r!=i.empty;r=r.nextLayer)t=new i(r.chunkPos,r.chunk,t,Math.max(r.maxPoint,t.maxPoint));return t}};F.empty=new F([],[],null,-1);function en(i){return i[i.length-1]}function ed(i){if(i.length>1)for(let e=i[0],t=1;t<i.length;t++){let n=i[t];if(Ms(e,n)>0)return i.slice().sort(Ms);e=n}return i}F.empty.nextLayer=F.empty;var Ge=class i{finishChunk(e){this.chunks.push(new Ts(this.from,this.to,this.value,this.maxPoint)),this.chunkPos.push(this.chunkStart),this.chunkStart=-1,this.setMaxPoint=Math.max(this.setMaxPoint,this.maxPoint),this.maxPoint=-1,e&&(this.from=[],this.to=[],this.value=[])}constructor(){this.chunks=[],this.chunkPos=[],this.chunkStart=-1,this.last=null,this.lastFrom=-1e9,this.lastTo=-1e9,this.from=[],this.to=[],this.value=[],this.maxPoint=-1,this.setMaxPoint=-1,this.nextLayer=null}add(e,t,n){this.addRange(e,t,n,!0)}addRange(e,t,n,r){this.addInner(e,t,n,r)||(this.nextLayer||(this.nextLayer=new i)).addRange(e,t,n,r)}addInner(e,t,n,r){let s=e-this.lastTo||n.startSide-this.last.endSide;if(r&&s<=0&&(e-this.lastFrom||n.startSide-this.last.startSide)<0)throw new Error("Ranges must be added sorted by `from` position and `startSide`");return s<0?!1:(this.from.length==250&&this.finishChunk(!0),this.chunkStart<0&&(this.chunkStart=e),this.from.push(e-this.chunkStart),this.to.push(t-this.chunkStart),this.last=n,this.lastFrom=e,this.lastTo=t,this.value.push(n),n.point&&(this.maxPoint=Math.max(this.maxPoint,t-e)),!0)}addChunk(e,t){if((e-this.lastTo||t.value[0].startSide-this.last.endSide)<0)return!1;this.from.length&&this.finishChunk(!0),this.setMaxPoint=Math.max(this.setMaxPoint,t.maxPoint),this.chunks.push(t),this.chunkPos.push(e);let n=t.value.length-1;return this.last=t.value[n],this.lastFrom=t.from[n]+e,this.lastTo=t.to[n]+e,!0}finish(){return this.finishInner(F.empty)}finishInner(e){if(this.from.length&&this.finishChunk(!1),this.chunks.length==0)return e;let t=F.create(this.chunkPos,this.chunks,this.nextLayer?this.nextLayer.finishInner(e):e,this.setMaxPoint);return this.from=null,t}};function va(i,e,t){let n=new Map;for(let s of i)for(let o=0;o<s.chunk.length;o++)s.chunk[o].maxPoint<=0&&n.set(s.chunk[o],s.chunkPos[o]);let r=new Set;for(let s of e)for(let o=0;o<s.chunk.length;o++){let l=n.get(s.chunk[o]);l!=null&&(t?t.mapPos(l):l)==s.chunkPos[o]&&!t?.touchesRange(l,l+s.chunk[o].length)&&r.add(s.chunk[o])}return r}var Ki=class{constructor(e,t,n,r=0){this.layer=e,this.skip=t,this.minPoint=n,this.rank=r}get startSide(){return this.value?this.value.startSide:0}get endSide(){return this.value?this.value.endSide:0}goto(e,t=-1e9){return this.chunkIndex=this.rangeIndex=0,this.gotoInner(e,t,!1),this}gotoInner(e,t,n){for(;this.chunkIndex<this.layer.chunk.length;){let r=this.layer.chunk[this.chunkIndex];if(!(this.skip&&this.skip.has(r)||this.layer.chunkEnd(this.chunkIndex)<e||r.maxPoint<this.minPoint))break;this.chunkIndex++,n=!1}if(this.chunkIndex<this.layer.chunk.length){let r=this.layer.chunk[this.chunkIndex].findIndex(e-this.layer.chunkPos[this.chunkIndex],t,!0);(!n||this.rangeIndex<r)&&this.setRangeIndex(r)}this.next()}forward(e,t){(this.to-e||this.endSide-t)<0&&this.gotoInner(e,t,!0)}next(){for(;;)if(this.chunkIndex==this.layer.chunk.length){this.from=this.to=1e9,this.value=null;break}else{let e=this.layer.chunkPos[this.chunkIndex],t=this.layer.chunk[this.chunkIndex],n=e+t.from[this.rangeIndex];if(this.from=n,this.to=e+t.to[this.rangeIndex],this.value=t.value[this.rangeIndex],this.setRangeIndex(this.rangeIndex+1),this.minPoint<0||this.value.point&&this.to-this.from>=this.minPoint)break}}setRangeIndex(e){if(e==this.layer.chunk[this.chunkIndex].value.length){if(this.chunkIndex++,this.skip)for(;this.chunkIndex<this.layer.chunk.length&&this.skip.has(this.layer.chunk[this.chunkIndex]);)this.chunkIndex++;this.rangeIndex=0}else this.rangeIndex=e}nextChunk(){this.chunkIndex++,this.rangeIndex=0,this.next()}compare(e){return this.from-e.from||this.startSide-e.startSide||this.rank-e.rank||this.to-e.to||this.endSide-e.endSide}},jn=class i{constructor(e){this.heap=e}static from(e,t=null,n=-1){let r=[];for(let s=0;s<e.length;s++)for(let o=e[s];!o.isEmpty;o=o.nextLayer)o.maxPoint>=n&&r.push(new Ki(o,t,n,s));return r.length==1?r[0]:new i(r)}get startSide(){return this.value?this.value.startSide:0}goto(e,t=-1e9){for(let n of this.heap)n.goto(e,t);for(let n=this.heap.length>>1;n>=0;n--)ms(this.heap,n);return this.next(),this}forward(e,t){for(let n of this.heap)n.forward(e,t);for(let n=this.heap.length>>1;n>=0;n--)ms(this.heap,n);(this.to-e||this.value.endSide-t)<0&&this.next()}next(){if(this.heap.length==0)this.from=this.to=1e9,this.value=null,this.rank=-1;else{let e=this.heap[0];this.from=e.from,this.to=e.to,this.value=e.value,this.rank=e.rank,e.value&&e.next(),ms(this.heap,0)}}};function ms(i,e){for(let t=i[e];;){let n=(e<<1)+1;if(n>=i.length)break;let r=i[n];if(n+1<i.length&&r.compare(i[n+1])>=0&&(r=i[n+1],n++),t.compare(r)<0)break;i[n]=t,i[e]=r,e=n}}var Bt=class{constructor(e,t,n){this.minPoint=n,this.active=[],this.activeTo=[],this.activeRank=[],this.minActive=-1,this.point=null,this.pointFrom=0,this.pointRank=0,this.to=-1e9,this.endSide=0,this.openStart=-1,this.cursor=jn.from(e,t,n)}goto(e,t=-1e9){return this.cursor.goto(e,t),this.active.length=this.activeTo.length=this.activeRank.length=0,this.minActive=-1,this.to=e,this.endSide=t,this.openStart=-1,this.next(),this}forward(e,t){for(;this.minActive>-1&&(this.activeTo[this.minActive]-e||this.active[this.minActive].endSide-t)<0;)this.removeActive(this.minActive);this.cursor.forward(e,t)}removeActive(e){Ni(this.active,e),Ni(this.activeTo,e),Ni(this.activeRank,e),this.minActive=Sa(this.active,this.activeTo)}addActive(e){let t=0,{value:n,to:r,rank:s}=this.cursor;for(;t<this.activeRank.length&&(s-this.activeRank[t]||r-this.activeTo[t])>0;)t++;_i(this.active,t,n),_i(this.activeTo,t,r),_i(this.activeRank,t,s),e&&_i(e,t,this.cursor.from),this.minActive=Sa(this.active,this.activeTo)}next(){let e=this.to,t=this.point;this.point=null;let n=this.openStart<0?[]:null;for(;;){let r=this.minActive;if(r>-1&&(this.activeTo[r]-this.cursor.from||this.active[r].endSide-this.cursor.startSide)<0){if(this.activeTo[r]>e){this.to=this.activeTo[r],this.endSide=this.active[r].endSide;break}this.removeActive(r),n&&Ni(n,r)}else if(this.cursor.value)if(this.cursor.from>e){this.to=this.cursor.from,this.endSide=this.cursor.startSide;break}else{let s=this.cursor.value;if(!s.point)this.addActive(n),this.cursor.next();else if(t&&this.cursor.to==this.to&&this.cursor.from<this.cursor.to)this.cursor.next();else{this.point=s,this.pointFrom=this.cursor.from,this.pointRank=this.cursor.rank,this.to=this.cursor.to,this.endSide=s.endSide,this.cursor.next(),this.forward(this.to,this.endSide);break}}else{this.to=this.endSide=1e9;break}}if(n){this.openStart=0;for(let r=n.length-1;r>=0&&n[r]<e;r--)this.openStart++}}activeForPoint(e){if(!this.active.length)return this.active;let t=[];for(let n=this.active.length-1;n>=0&&!(this.activeRank[n]<this.pointRank);n--)(this.activeTo[n]>e||this.activeTo[n]==e&&this.active[n].endSide>=this.point.endSide)&&t.push(this.active[n]);return t.reverse()}openEnd(e){let t=0;for(let n=this.activeTo.length-1;n>=0&&this.activeTo[n]>e;n--)t++;return t}};function wa(i,e,t,n,r,s){i.goto(e),t.goto(n);let o=n+r,l=n,a=n-e,h=!!s.boundChange;for(let c=!1;;){let f=i.to+a-t.to,u=f||i.endSide-t.endSide,d=u<0?i.to+a:t.to,p=Math.min(d,o);if(i.point||t.point?(i.point&&t.point&&Bs(i.point,t.point)&&Os(i.activeForPoint(i.to),t.activeForPoint(t.to))||s.comparePoint(l,p,i.point,t.point),c=!1):(c&&(s.boundChange(l),c=!1),p>l&&!Os(i.active,t.active)&&s.compareRange(l,p,i.active,t.active),h&&p<o&&(f||i.openEnd(d)!=t.openEnd(d))&&(c=!0)),d>o)break;l=d,u<=0&&i.next(),u>=0&&t.next()}}function Os(i,e){if(i.length!=e.length)return!1;for(let t=0;t<i.length;t++)if(i[t]!=e[t]&&!Bs(i[t],e[t]))return!1;return!0}function Ni(i,e){for(let t=e,n=i.length-1;t<n;t++)i[t]=i[t+1];i.pop()}function _i(i,e,t){for(let n=i.length-1;n>=e;n--)i[n+1]=i[n];i[e]=t}function Sa(i,e){let t=-1,n=1e9;for(let r=0;r<e.length;r++)(e[r]-n||i[r].endSide-i[t].endSide)<0&&(t=r,n=e[r]);return t}function Rt(i,e,t=i.length){let n=0;for(let r=0;r<t&&r<i.length;)i.charCodeAt(r)==9?(n+=e-n%e,r++):(n++,r=Z(i,r));return n}function Ra(i,e,t,n){for(let r=0,s=0;;){if(s>=e)return r;if(r==i.length)break;s+=i.charCodeAt(r)==9?t-s%t:1,r=Z(i,r)}return n===!0?-1:i.length}var Pa=typeof Symbol>"u"?"__ͼ":Symbol.for("ͼ"),Is=typeof Symbol>"u"?"__styleSet"+Math.floor(Math.random()*1e8):Symbol("styleSet"),Na=typeof globalThis<"u"?globalThis:typeof window<"u"?window:{},Ee=class{constructor(e,t){this.rules=[];let{finish:n}=t||{};function r(s,o,l,a){let h=[],c=/^@(\w+)\b/.exec(s[0]),f=c&&c[1]=="keyframes";if(c&&o==null)return l.push(s[0]+";");for(let u in o){let d=o[u];if(/&/.test(u))r(u.split(/,\s*/).map(p=>s.map(m=>p.replace(/&/,m))).reduce((p,m)=>p.concat(m)),d,l);else if(d&&typeof d=="object"){if(!c)throw new RangeError("The value of a property ("+u+") should be a primitive value.");r(_a(u),d,h,f)}else d!=null&&(/^--/.test(u)||(u=u.replace(/_.*/,"").replace(/[A-Z]/g,p=>"-"+p.toLowerCase())),h.push(u+": "+d+";"))}(h.length||f)&&l.push((n&&!c&&!a?s.map(n):s).join(", ")+" {"+h.join(" ")+"}")}for(let s in e)r(_a(s),e[s],this.rules)}getRules(){return this.rules.join(`
`)}static newName(){let e=Na[Pa]||1;return Na[Pa]=e+1,"ͼ"+e.toString(36)}static mount(e,t,n){let r=e[Is],s=n&&n.nonce;r?s&&r.setNonce(s):r=new Ls(e,s),r.mount(Array.isArray(t)?t:[t],e)}};function _a(i){if(/^@/.test(i))return[i];let e=[],t=0,n=null,r=0,s=0;for(let o=0;o<i.length;o++){let l=i[o];l=="\\"?o++:l=='"'||l=="'"?l==n?n=!1:n||(n=l):(l=="["||l=="(")&&!n?t++:(l=="]"||l==")")&&!n?t--:l==","&&!t&&!n&&(e.push(i.slice(s,r)),s=o+1),/\S/.test(l)?r=o+1:o==s&&s++}return e.push(i.slice(s,r)),e}var Fa=new Map,Ls=class{constructor(e,t){let n=e.ownerDocument||e,r=n.defaultView;if(!e.head&&e.adoptedStyleSheets&&r.CSSStyleSheet){let s=Fa.get(n);if(s)return e[Is]=s;this.sheet=new r.CSSStyleSheet,Fa.set(n,this)}else this.styleTag=n.createElement("style"),t&&this.styleTag.setAttribute("nonce",t);this.modules=[],e[Is]=this}mount(e,t){let n=this.sheet,r=0,s=0,o=!1;for(let l=0;l<e.length;l++){let a=e[l],h=this.modules.indexOf(a);if(h<s&&h>-1&&(this.modules.splice(h,1),o=!0,s--,h=-1),h==-1){if(this.modules.splice(s++,0,a),o=!0,n)for(let c=0;c<a.rules.length;c++)n.insertRule(a.rules[c],r++)}else{for(;s<h;)r+=this.modules[s++].rules.length;r+=a.rules.length,s++}}if(n)t.adoptedStyleSheets.indexOf(this.sheet)<0&&(t.adoptedStyleSheets=[this.sheet,...t.adoptedStyleSheets]);else{if(o){let a="";for(let h=0;h<this.modules.length;h++)a+=this.modules[h].getRules()+`
`;this.styleTag.textContent=a}let l=t.head||t;this.styleTag.parentNode!=l&&l.insertBefore(this.styleTag,l.firstChild)}}setNonce(e){this.styleTag&&this.styleTag.getAttribute("nonce")!=e&&this.styleTag.setAttribute("nonce",e)}};var st={8:"Backspace",9:"Tab",10:"Enter",12:"NumLock",13:"Enter",16:"Shift",17:"Control",18:"Alt",20:"CapsLock",27:"Escape",32:" ",33:"PageUp",34:"PageDown",35:"End",36:"Home",37:"ArrowLeft",38:"ArrowUp",39:"ArrowRight",40:"ArrowDown",44:"PrintScreen",45:"Insert",46:"Delete",59:";",61:"=",91:"Meta",92:"Meta",106:"*",107:"+",108:",",109:"-",110:".",111:"/",144:"NumLock",145:"ScrollLock",160:"Shift",161:"Shift",162:"Control",163:"Control",164:"Alt",165:"Alt",173:"-",186:";",187:"=",188:",",189:"-",190:".",191:"/",192:"`",219:"[",220:"\\",221:"]",222:"'"},on={48:")",49:"!",50:"@",51:"#",52:"$",53:"%",54:"^",55:"&",56:"*",57:"(",59:":",61:"+",173:"_",186:":",187:"+",188:"<",189:"_",190:">",191:"?",192:"~",219:"{",220:"|",221:"}",222:'"'},td=typeof navigator<"u"&&/Mac/.test(navigator.platform),nd=typeof navigator<"u"&&/MSIE \d|Trident\/(?:[7-9]|\d{2,})\..*rv:(\d+)/.exec(navigator.userAgent);for(ne=0;ne<10;ne++)st[48+ne]=st[96+ne]=String(ne);var ne;for(ne=1;ne<=24;ne++)st[ne+111]="F"+ne;var ne;for(ne=65;ne<=90;ne++)st[ne]=String.fromCharCode(ne+32),on[ne]=String.fromCharCode(ne);var ne;for($i in st)on.hasOwnProperty($i)||(on[$i]=st[$i]);var $i;function Wa(i){var e=td&&i.metaKey&&i.shiftKey&&!i.ctrlKey&&!i.altKey||nd&&i.shiftKey&&i.key&&i.key.length==1||i.key=="Unidentified",t=!e&&i.key||(i.shiftKey?on:st)[i.keyCode]||i.key||"Unidentified";return t=="Esc"&&(t="Escape"),t=="Del"&&(t="Delete"),t=="Left"&&(t="ArrowLeft"),t=="Up"&&(t="ArrowUp"),t=="Right"&&(t="ArrowRight"),t=="Down"&&(t="ArrowDown"),t}function ee(){var i=arguments[0];typeof i=="string"&&(i=document.createElement(i));var e=1,t=arguments[1];if(t&&typeof t=="object"&&t.nodeType==null&&!Array.isArray(t)){for(var n in t)if(Object.prototype.hasOwnProperty.call(t,n)){var r=t[n];typeof r=="string"?i.setAttribute(n,r):r!=null&&(i[n]=r)}e++}for(;e<arguments.length;e++)ja(i,arguments[e]);return i}function ja(i,e){if(typeof e=="string")i.appendChild(document.createTextNode(e));else if(e!=null)if(e.nodeType!=null)i.appendChild(e);else if(Array.isArray(e))for(var t=0;t<e.length;t++)ja(i,e[t]);else throw new RangeError("Unsupported child node: "+e)}var ge=typeof navigator<"u"?navigator:{userAgent:"",vendor:"",platform:""},Hs=typeof document<"u"?document:{documentElement:{style:{}}},Vs=/Edge\/(\d+)/.exec(ge.userAgent),kh=/MSIE \d/.test(ge.userAgent),qs=/Trident\/(?:[7-9]|\d{2,})\..*rv:(\d+)/.exec(ge.userAgent),br=!!(kh||qs||Vs),Ha=!br&&/gecko\/(\d+)/i.test(ge.userAgent),Rs=!br&&/Chrome\/(\d+)/.exec(ge.userAgent),Va="webkitFontSmoothing"in Hs.documentElement.style,zs=!br&&/Apple Computer/.test(ge.vendor),qa=zs&&(/Mobile\/\w+/.test(ge.userAgent)||ge.maxTouchPoints>2),C={mac:qa||/Mac/.test(ge.platform),windows:/Win/.test(ge.platform),linux:/Linux|X11/.test(ge.platform),ie:br,ie_version:kh?Hs.documentMode||6:qs?+qs[1]:Vs?+Vs[1]:0,gecko:Ha,gecko_version:Ha?+(/Firefox\/(\d+)/.exec(ge.userAgent)||[0,0])[1]:0,chrome:!!Rs,chrome_version:Rs?+Rs[1]:0,ios:qa,android:/Android\b/.test(ge.userAgent),webkit:Va,webkit_version:Va?+(/\bAppleWebKit\/(\d+)/.exec(ge.userAgent)||[0,0])[1]:0,safari:zs,safari_version:zs?+(/\bVersion\/(\d+(\.\d+)?)/.exec(ge.userAgent)||[0,0])[1]:0,tabSize:Hs.documentElement.style.tabSize!=null?"tab-size":"-moz-tab-size"};function Qn(i,e){for(let t in i)t=="class"&&e.class?e.class+=" "+i.class:t=="style"&&e.style?e.style+=";"+i.style:e[t]=i[t];return e}var sr=Object.create(null);function Lo(i,e,t){if(i==e)return!0;i||(i=sr),e||(e=sr);let n=Object.keys(i),r=Object.keys(e);if(n.length-0!=r.length-0)return!1;for(let s of n)if(s!=t&&(r.indexOf(s)==-1||i[s]!==e[s]))return!1;return!0}function id(i,e){for(let t=i.attributes.length-1;t>=0;t--){let n=i.attributes[t].name;e[n]==null&&i.removeAttribute(n)}for(let t in e){let n=e[t];t=="style"?i.style.cssText=n:i.getAttribute(t)!=n&&i.setAttribute(t,n)}}function za(i,e,t){let n=!1;if(e)for(let r in e)t&&r in t||(n=!0,r=="style"?i.style.cssText="":i.removeAttribute(r));if(t)for(let r in t)e&&e[r]==t[r]||(n=!0,r=="style"?i.style.cssText=t[r]:i.setAttribute(r,t[r]));return n}function rd(i){let e=Object.create(null);for(let t=0;t<i.attributes.length;t++){let n=i.attributes[t];e[n.name]=n.value}return e}var gt=class{eq(e){return!1}updateDOM(e,t,n){return!1}compare(e){return this==e||this.constructor==e.constructor&&this.eq(e)}get estimatedHeight(){return-1}get lineBreaks(){return 0}ignoreEvent(e){return!0}coordsAt(e,t,n){return null}get isHidden(){return!1}get editable(){return!1}destroy(e){}},ve=(function(i){return i[i.Text=0]="Text",i[i.WidgetBefore=1]="WidgetBefore",i[i.WidgetAfter=2]="WidgetAfter",i[i.WidgetRange=3]="WidgetRange",i})(ve||(ve={})),P=class extends De{constructor(e,t,n,r){super(),this.startSide=e,this.endSide=t,this.widget=n,this.spec=r}get heightRelevant(){return!1}static mark(e){return new Zn(e)}static widget(e){let t=Math.max(-1e4,Math.min(1e4,e.side||0)),n=!!e.block;return t+=n&&!e.inlineOrder?t>0?3e8:-4e8:t>0?1e8:-1e8,new _t(e,t,t,n,e.widget||null,!1)}static replace(e){let t=!!e.block,n,r;if(e.isBlockGap)n=-5e8,r=4e8;else{let{start:s,end:o}=vh(e,t);n=(s?t?-3e8:-1:5e8)-1,r=(o?t?2e8:1:-6e8)+1}return new _t(e,n,r,t,e.widget||null,!0)}static line(e){return new ei(e)}static set(e,t=!1){return F.of(e,t)}hasHeight(){return this.widget?this.widget.estimatedHeight>-1:!1}};P.none=F.empty;var Zn=class i extends P{constructor(e){let{start:t,end:n}=vh(e);super(t?-1:5e8,n?1:-6e8,null,e),this.tagName=e.tagName||"span",this.attrs=e.class&&e.attributes?Qn(e.attributes,{class:e.class}):e.class?{class:e.class}:e.attributes||sr}eq(e){return this==e||e instanceof i&&this.tagName==e.tagName&&Lo(this.attrs,e.attrs)}range(e,t=e){if(e>=t)throw new RangeError("Mark decorations may not be empty");return super.range(e,t)}};Zn.prototype.point=!1;var ei=class i extends P{constructor(e){super(-2e8,-2e8,null,e)}eq(e){return e instanceof i&&this.spec.class==e.spec.class&&Lo(this.spec.attributes,e.spec.attributes)}range(e,t=e){if(t!=e)throw new RangeError("Line decoration ranges must be zero-length");return super.range(e,t)}};ei.prototype.mapMode=fe.TrackBefore;ei.prototype.point=!0;var _t=class i extends P{constructor(e,t,n,r,s,o){super(t,n,s,e),this.block=r,this.isReplace=o,this.mapMode=r?t<=0?fe.TrackBefore:fe.TrackAfter:fe.TrackDel}get type(){return this.startSide!=this.endSide?ve.WidgetRange:this.startSide<=0?ve.WidgetBefore:ve.WidgetAfter}get heightRelevant(){return this.block||!!this.widget&&(this.widget.estimatedHeight>=5||this.widget.lineBreaks>0)}eq(e){return e instanceof i&&sd(this.widget,e.widget)&&this.block==e.block&&this.startSide==e.startSide&&this.endSide==e.endSide}range(e,t=e){if(this.isReplace&&(e>t||e==t&&this.startSide>0&&this.endSide<=0))throw new RangeError("Invalid range for replacement decoration");if(!this.isReplace&&t!=e)throw new RangeError("Widget decorations can only have zero-length ranges");return super.range(e,t)}};_t.prototype.point=!0;function vh(i,e=!1){let{inclusiveStart:t,inclusiveEnd:n}=i;return t==null&&(t=i.inclusive),n==null&&(n=i.inclusive),{start:t??e,end:n??e}}function sd(i,e){return i==e||!!(i&&e&&i.compare(e))}function un(i,e,t,n=0){let r=t.length-1;r>=0&&t[r]+n>=i?t[r]=Math.max(t[r],e):t.push(i,e)}var or=class i extends De{constructor(e,t,n){super(),this.tagName=e,this.attributes=t,this.rank=n}eq(e){return e==this||e instanceof i&&this.tagName==e.tagName&&Lo(this.attributes,e.attributes)}static create(e){return new i(e.tagName,e.attributes||sr,e.rank==null?50:Math.max(0,Math.min(e.rank,100)))}static set(e,t=!1){return F.of(e,t)}};or.prototype.startSide=or.prototype.endSide=-1;var se=i=>i.nodeType==1,gn=i=>i.nodeType==3;function ti(i){let e;return i.nodeType==11?e=i.getSelection?i:i.ownerDocument:e=i,e.getSelection()}function Ks(i,e){return e?i==e||i.contains(e.nodeType!=1?e.parentNode:e):!1}function Kn(i,e){if(!e.anchorNode)return!1;try{return Ks(i,e.anchorNode)}catch{return!1}}function er(i){return gn(i)?ni(i,0,i.nodeValue.length).getClientRects():se(i)?i.getClientRects():[]}function $n(i,e,t,n){return t?Ka(i,e,t,n,-1)||Ka(i,e,t,n,1):!1}function yt(i){for(var e=0;;e++)if(i=i.previousSibling,!i)return e}function dn(i){return se(i)&&/^(DIV|P|LI|UL|OL|BLOCKQUOTE|DD|DT|H\d|SECTION|PRE)$/.test(i.nodeName)}function Ka(i,e,t,n,r){for(;;){if(i==t&&e==n)return!0;if(e==(r<0?0:lt(i))){if(i.nodeName=="DIV")return!1;let s=i.parentNode;if(!s||!se(s))return!1;e=yt(i)+(r<0?0:1),i=s}else if(se(i)){if(i=i.childNodes[e+(r<0?-1:0)],se(i)&&(i.nodeName=="IMG"||i.nodeName=="BR"||i.contentEditable=="false"))return!1;e=r<0?lt(i):0}else return!1}}function lt(i){return gn(i)?i.nodeValue.length:i.childNodes.length}function lr(i,e){let{left:t,right:n}=i;if(t==n)return i;let r=e?t:n;return{left:r,right:r,top:i.top,bottom:i.bottom}}function Ro(i,e){let{left:t,right:n,top:r,bottom:s}=i;for(let o of e)o.left!=null&&(t=Math.max(t,o.left)),o.right!=null&&(n=Math.min(n,o.right)),o.top!=null&&(r=Math.max(r,o.top)),o.bottom!=null&&(s=Math.min(s,o.bottom));return{left:t,right:n,top:r,bottom:s}}function od(i){let e=i.visualViewport;return e?{left:0,right:e.width,top:0,bottom:e.height}:{left:0,right:i.innerWidth,top:0,bottom:i.innerHeight}}function wh(i,e){let t=e.width/i.offsetWidth,n=e.height/i.offsetHeight;return(t>.995&&t<1.005||!isFinite(t)||Math.abs(e.width-i.offsetWidth)<1)&&(t=1),(n>.995&&n<1.005||!isFinite(n)||Math.abs(e.height-i.offsetHeight)<1)&&(n=1),{scaleX:t,scaleY:n}}function ld(i,e,t,n,r,s,o,l,a){let h=i.ownerDocument,c=h.defaultView||window;for(let f=i,u=!1;f&&!u;)if(se(f)){let d,p=f==h.body,m=1,g=1,y=!0,w=!0;if(p)d=od(c);else{let S=getComputedStyle(f);if(/^(fixed|sticky)$/.test(S.position)&&(u=!0),(f.scrollHeight<=f.clientHeight||!/auto|scroll/.test(S.overflowY))&&(w=!1),(f.scrollWidth<=f.clientWidth||!/auto|scroll/.test(S.overflowX))&&(y=!1),!y&&!w){f=f.assignedSlot||f.parentNode;continue}let v=f.getBoundingClientRect();({scaleX:m,scaleY:g}=wh(f,v)),d={left:v.left,right:v.left+f.clientWidth*m,top:v.top,bottom:v.top+f.clientHeight*g}}let x=Ro(d,t),D=0,M=0;if(w)if(s=="nearest")e.top<x.top+l?(M=e.top-(x.top+l),n>0&&e.bottom>x.bottom+M&&(M=e.bottom-x.bottom+l)):e.bottom>x.bottom-l&&(M=e.bottom-x.bottom+l,n<0&&e.top-M<x.top&&(M=e.top-(x.top+l)));else{let S=e.bottom-e.top,v=x.bottom-x.top;M=(s=="center"&&S<=v?e.top+S/2-v/2:s=="start"||s=="center"&&n<0?e.top-l:e.bottom-v+l)-x.top}if(y&&(r=="nearest"?e.left<x.left+o?(D=e.left-(x.left+o),n>0&&e.right>x.right+D&&(D=e.right-x.right+o)):e.right>x.right-o&&(D=e.right-x.right+o,n<0&&e.left<x.left+D&&(D=e.left-(x.left+o))):D=(r=="center"?e.left+(e.right-e.left)/2-(x.right-x.left)/2:r=="start"==a?e.left-o:e.right-(x.right-x.left)+o)-x.left),D||M)if(p)c.scrollBy(D,M);else{let S=0,v=0;if(M){let I=f.scrollTop;f.scrollTop+=M/g,v=(f.scrollTop-I)*g}if(D){let I=f.scrollLeft;f.scrollLeft+=D/m,S=(f.scrollLeft-I)*m}e={left:e.left-S,top:e.top-v,right:e.right-S,bottom:e.bottom-v},S&&Math.abs(S-D)<1&&(r="nearest"),v&&Math.abs(v-M)<1&&(s="nearest")}if(p)break;(e.top<d.top||e.bottom>d.bottom||e.left<d.left||e.right>d.right)&&(e={left:Math.max(e.left,d.left),right:Math.min(e.right,d.right),top:Math.max(e.top,d.top),bottom:Math.min(e.bottom,d.bottom)}),t=t.filter(S=>!f.contains(S.elt)),f=f.assignedSlot||f.parentNode}else if(f.nodeType==11)f=f.host;else break}function Sh(i,e=!0){let t=i.ownerDocument,n=null,r=null;for(let s=i.parentNode;s&&!(s==t.body||(!e||n)&&r);)if(se(s))!r&&s.scrollHeight>s.clientHeight&&/scroll|auto/.test(getComputedStyle(s).overflowY)&&(r=s),e&&!n&&s.scrollWidth>s.clientWidth&&/scroll|auto/.test(getComputedStyle(s).overflowX)&&(n=s),s=s.assignedSlot||s.parentNode;else if(s.nodeType==11)s=s.host;else break;return{x:n,y:r}}var $s=class{constructor(){this.anchorNode=null,this.anchorOffset=0,this.focusNode=null,this.focusOffset=0}eq(e){return this.anchorNode==e.anchorNode&&this.anchorOffset==e.anchorOffset&&this.focusNode==e.focusNode&&this.focusOffset==e.focusOffset}setRange(e){let{anchorNode:t,focusNode:n}=e;this.set(t,Math.min(e.anchorOffset,t?lt(t):0),n,Math.min(e.focusOffset,n?lt(n):0))}set(e,t,n,r){this.anchorNode=e,this.anchorOffset=t,this.focusNode=n,this.focusOffset=r}};function Ch(i){let e=[];for(let t=i;t;t=t.nodeType==11?t.host:t.parentNode)se(t)&&e.push({node:t,left:t.scrollLeft,top:t.scrollTop});return e}function Ah(i,e=!0){for(let{node:t,left:n,top:r}of i)e&&t.scrollTop!=r&&(t.scrollTop=r),t.scrollLeft!=n&&(t.scrollLeft=n)}var Pt=null;C.safari&&C.safari_version>=26&&(Pt=!1);function Mh(i){if(i.setActive)return i.setActive();if(Pt)return i.focus(Pt);let e=Ch(i);i.focus(Pt==null?{get preventScroll(){return Pt={preventScroll:!0},!0}}:void 0),Pt||(Pt=!1,Ah(e))}var $a;function ni(i,e,t=e){let n=$a||($a=document.createRange());return n.setEnd(i,t),n.setStart(i,e),n}function pn(i,e,t,n){let r={key:e,code:e,keyCode:t,which:t,cancelable:!0};n&&({altKey:r.altKey,ctrlKey:r.ctrlKey,shiftKey:r.shiftKey,metaKey:r.metaKey}=n);let s=new KeyboardEvent("keydown",r);s.synthetic=!0,i.dispatchEvent(s);let o=new KeyboardEvent("keyup",r);return o.synthetic=!0,i.dispatchEvent(o),s.defaultPrevented||o.defaultPrevented}function ad(i){for(;i;){if(i&&(i.nodeType==9||i.nodeType==11&&i.host))return i;i=i.assignedSlot||i.parentNode}return null}function hd(i,e){let t=e.focusNode,n=e.focusOffset;if(!t||e.anchorNode!=t||e.anchorOffset!=n)return!1;for(n=Math.min(n,lt(t));;)if(n){if(!se(t))return!1;let r=t.childNodes[n-1];r.contentEditable=="false"?n--:(t=r,n=lt(t))}else{if(t==i)return!0;n=yt(t),t=t.parentNode}}function Th(i){return i instanceof Window?i.pageYOffset>Math.max(0,i.document.documentElement.scrollHeight-i.innerHeight-4):i.scrollTop>Math.max(1,i.scrollHeight-i.clientHeight-4)}function Oh(i,e){for(let t=i,n=e;;){if(gn(t)&&n>0)return{node:t,offset:n};if(se(t)&&n>0){if(t.contentEditable=="false")return null;t=t.childNodes[n-1],n=lt(t)}else if(t.parentNode&&!dn(t))n=yt(t),t=t.parentNode;else return null}}function Dh(i,e){for(let t=i,n=e;;){if(gn(t)&&n<t.nodeValue.length)return{node:t,offset:n};if(se(t)&&n<t.childNodes.length){if(t.contentEditable=="false")return null;t=t.childNodes[n],n=0}else if(t.parentNode&&!dn(t))n=yt(t)+1,t=t.parentNode;else return null}}var Xe=class i{constructor(e,t,n=!0){this.node=e,this.offset=t,this.precise=n}static before(e,t){return new i(e.parentNode,yt(e),t)}static after(e,t){return new i(e.parentNode,yt(e)+1,t)}},V=(function(i){return i[i.LTR=0]="LTR",i[i.RTL=1]="RTL",i})(V||(V={})),yn=V.LTR,Po=V.RTL;function Eh(i){let e=[];for(let t=0;t<i.length;t++)e.push(1<<+i[t]);return e}var cd=Eh("88888888888888888888888888888888888666888888787833333333337888888000000000000000000000000008888880000000000000000000000000088888888888888888888888888888888888887866668888088888663380888308888800000000000000000000000800000000000000000000000000000008"),fd=Eh("4444448826627288999999999992222222222222222222222222222222222222222222222229999999999999999999994444444444644222822222222222222222222222222222222222222222222222222222222222222222222222222222222222222222222222222222999999949999999229989999223333333333"),Us=Object.create(null),Ye=[];for(let i of["()","[]","{}"]){let e=i.charCodeAt(0),t=i.charCodeAt(1);Us[e]=t,Us[t]=-e}function Bh(i){return i<=247?cd[i]:1424<=i&&i<=1524?2:1536<=i&&i<=1785?fd[i-1536]:1774<=i&&i<=2220?4:8192<=i&&i<=8204?256:64336<=i&&i<=65023?4:1}var ud=/[\u0590-\u05f4\u0600-\u06ff\u0700-\u08ac\ufb50-\ufdff]/,Le=class{get dir(){return this.level%2?Po:yn}constructor(e,t,n){this.from=e,this.to=t,this.level=n}side(e,t){return this.dir==t==e?this.to:this.from}forward(e,t){return e==(this.dir==t)}static find(e,t,n,r){let s=-1;for(let o=0;o<e.length;o++){let l=e[o];if(l.from<=t&&l.to>=t){if(l.level==n)return o;(s<0||(r!=0?r<0?l.from<t:l.to>t:e[s].level>l.level))&&(s=o)}}if(s<0)throw new RangeError("Index out of range");return s}};function Ih(i,e){if(i.length!=e.length)return!1;for(let t=0;t<i.length;t++){let n=i[t],r=e[t];if(n.from!=r.from||n.to!=r.to||n.direction!=r.direction||!Ih(n.inner,r.inner))return!1}return!0}var H=[];function dd(i,e,t,n,r){for(let s=0;s<=n.length;s++){let o=s?n[s-1].to:e,l=s<n.length?n[s].from:t,a=s?256:r;for(let h=o,c=a,f=a;h<l;h++){let u=Bh(i.charCodeAt(h));u==512?u=c:u==8&&f==4&&(u=16),H[h]=u==4?2:u,u&7&&(f=u),c=u}for(let h=o,c=a,f=a;h<l;h++){let u=H[h];if(u==128)h<l-1&&c==H[h+1]&&c&24?u=H[h]=c:H[h]=256;else if(u==64){let d=h+1;for(;d<l&&H[d]==64;)d++;let p=h&&c==8||d<t&&H[d]==8?f==1?1:8:256;for(let m=h;m<d;m++)H[m]=p;h=d-1}else u==8&&f==1&&(H[h]=1);c=u,u&7&&(f=u)}}}function pd(i,e,t,n,r){let s=r==1?2:1;for(let o=0,l=0,a=0;o<=n.length;o++){let h=o?n[o-1].to:e,c=o<n.length?n[o].from:t;for(let f=h,u,d,p;f<c;f++)if(d=Us[u=i.charCodeAt(f)])if(d<0){for(let m=l-3;m>=0;m-=3)if(Ye[m+1]==-d){let g=Ye[m+2],y=g&2?r:g&4?g&1?s:r:0;y&&(H[f]=H[Ye[m]]=y),l=m;break}}else{if(Ye.length==189)break;Ye[l++]=f,Ye[l++]=u,Ye[l++]=a}else if((p=H[f])==2||p==1){let m=p==r;a=m?0:1;for(let g=l-3;g>=0;g-=3){let y=Ye[g+2];if(y&2)break;if(m)Ye[g+2]|=2;else{if(y&4)break;Ye[g+2]|=4}}}}}function md(i,e,t,n){for(let r=0,s=n;r<=t.length;r++){let o=r?t[r-1].to:i,l=r<t.length?t[r].from:e;for(let a=o;a<l;){let h=H[a];if(h==256){let c=a+1;for(;;)if(c==l){if(r==t.length)break;c=t[r++].to,l=r<t.length?t[r].from:e}else if(H[c]==256)c++;else break;let f=s==1,u=(c<e?H[c]:n)==1,d=f==u?f?1:2:n;for(let p=c,m=r,g=m?t[m-1].to:i;p>a;)p==g&&(p=t[--m].from,g=m?t[m-1].to:i),H[--p]=d;a=c}else s=h,a++}}}function Gs(i,e,t,n,r,s,o){let l=n%2?2:1;if(n%2==r%2)for(let a=e,h=0;a<t;){let c=!0,f=!1;if(h==s.length||a<s[h].from){let m=H[a];m!=l&&(c=!1,f=m==16)}let u=!c&&l==1?[]:null,d=c?n:n+1,p=a;e:for(;;)if(h<s.length&&p==s[h].from){if(f)break e;let m=s[h];if(!c)for(let g=m.to,y=h+1;;){if(g==t)break e;if(y<s.length&&s[y].from==g)g=s[y++].to;else{if(H[g]==l)break e;break}}if(h++,u)u.push(m);else{m.from>a&&o.push(new Le(a,m.from,d));let g=m.direction==yn!=!(d%2);Js(i,g?n+1:n,r,m.inner,m.from,m.to,o),a=m.to}p=m.to}else{if(p==t||(c?H[p]!=l:H[p]==l))break;p++}u?Gs(i,a,p,n+1,r,u,o):a<p&&o.push(new Le(a,p,d)),a=p}else for(let a=t,h=s.length;a>e;){let c=!0,f=!1;if(!h||a>s[h-1].to){let m=H[a-1];m!=l&&(c=!1,f=m==16)}let u=!c&&l==1?[]:null,d=c?n:n+1,p=a;e:for(;;)if(h&&p==s[h-1].to){if(f)break e;let m=s[--h];if(!c)for(let g=m.from,y=h;;){if(g==e)break e;if(y&&s[y-1].to==g)g=s[--y].from;else{if(H[g-1]==l)break e;break}}if(u)u.push(m);else{m.to<a&&o.push(new Le(m.to,a,d));let g=m.direction==yn!=!(d%2);Js(i,g?n+1:n,r,m.inner,m.from,m.to,o),a=m.from}p=m.from}else{if(p==e||(c?H[p-1]!=l:H[p-1]==l))break;p--}u?Gs(i,p,a,n+1,r,u,o):p<a&&o.push(new Le(p,a,d)),a=p}}function Js(i,e,t,n,r,s,o){let l=e%2?2:1;dd(i,r,s,n,l),pd(i,r,s,n,l),md(r,s,n,l),Gs(i,r,s,e,t,n,o)}function gd(i,e,t){if(!i)return[new Le(0,0,e==Po?1:0)];if(e==yn&&!t.length&&!ud.test(i))return Lh(i.length);if(t.length)for(;i.length>H.length;)H[H.length]=256;let n=[],r=e==yn?0:1;return Js(i,r,r,t,0,i.length,n),n}function Lh(i){return[new Le(0,i,0)]}var Rh="";function yd(i,e,t,n,r){var s;if(!i.length)return null;let o=n.head-i.from,l;if(n.head==i.from&&n.assoc<0){if(!r)return null;o=e[l=0].side(!1,t)}else if(n.head==i.to&&n.assoc>0){if(r)return null;o=e[l=e.length-1].side(!0,t)}else l=Le.find(e,o,(s=n.bidiLevel)!==null&&s!==void 0?s:-1,n.assoc);let a=e[l],h=a.side(r,t);if(o==h){let u=l+=r?1:-1;if(u<0||u>=e.length)return null;a=e[l=u],o=a.side(!r,t),h=a.side(r,t)}let c=Z(i.text,o,a.forward(r,t));(c<a.from||c>a.to)&&(c=h),Rh=i.text.slice(Math.min(o,c),Math.max(o,c));let f=l==(r?e.length-1:0)?null:e[l+(r?1:-1)];if(c==h){if(!f)return r?b.cursor(i.to,1):b.cursor(i.from,-1);if(f.level+(r?0:1)<a.level)return b.cursor(f.side(!r,t)+i.from,f.forward(r,t)?1:-1,f.level)}return b.cursor(c+i.from,a.forward(r,t)?-1:1,a.level)}function bd(i,e,t){for(let n=e;n<t;n++){let r=Bh(i.charCodeAt(n));if(r==1)return yn;if(r==2||r==4)return Po}}var Ph=O.define(),Nh=O.define(),_h=O.define(),Fh=O.define(),Ys=O.define(),Wh=O.define(),jh=O.define(),No=O.define(),_o=O.define(),Hh=O.define({combine:i=>i.some(e=>e)}),xd=O.define({combine:i=>i.some(e=>e)}),Vh=O.define(),Un=class i{constructor(e,t,n,r,s,o=!1){this.range=e,this.y=t,this.x=n,this.yMargin=r,this.xMargin=s,this.isSnapshot=o}map(e){return e.empty?this:new i(this.range.map(e),this.y,this.x,this.yMargin,this.xMargin,this.isSnapshot)}clip(e){return this.range.to<=e.doc.length?this:new i(b.cursor(e.doc.length),this.y,this.x,this.yMargin,this.xMargin,this.isSnapshot)}},Ui=R.define({map:(i,e)=>i.map(e)}),qh=R.define();function ye(i,e,t){let n=i.facet(Fh);n.length?n[0](e):window.onerror&&window.onerror(String(e),t,void 0,void 0,e)||(t?console.error(t+":",e):console.error(e))}var ot=O.define({combine:i=>i.length?i[0]:!0}),kd=0,an=O.define({combine(i){return i.filter((e,t)=>{for(let n=0;n<t;n++)if(i[n].plugin==e.plugin)return!1;return!0})}}),oe=class i{constructor(e,t,n,r,s){this.id=e,this.create=t,this.domEventHandlers=n,this.domEventObservers=r,this.baseExtensions=s(this),this.extension=this.baseExtensions.concat(an.of({plugin:this,arg:void 0}))}of(e){return this.baseExtensions.concat(an.of({plugin:this,arg:e}))}static define(e,t){let{eventHandlers:n,eventObservers:r,provide:s,decorations:o}=t||{};return new i(kd++,e,n,r,l=>{let a=[];return o&&a.push(xr.of(h=>{let c=h.plugin(l);return c?o(c):P.none})),s&&a.push(s(l)),a})}static fromClass(e,t){return i.define((n,r)=>new e(n,r),t)}},Gn=class{constructor(e){this.spec=e,this.mustUpdate=null,this.value=null}get plugin(){return this.spec&&this.spec.plugin}update(e){if(this.value){if(this.mustUpdate){let t=this.mustUpdate;if(this.mustUpdate=null,this.value.update)try{this.value.update(t)}catch(n){if(ye(t.state,n,"CodeMirror plugin crashed"),this.value.destroy)try{this.value.destroy()}catch{}this.deactivate()}}}else if(this.spec)try{this.value=this.spec.plugin.create(e,this.spec.arg)}catch(t){ye(e.state,t,"CodeMirror plugin crashed"),this.deactivate()}return this}destroy(e){var t;if(!((t=this.value)===null||t===void 0)&&t.destroy)try{this.value.destroy()}catch(n){ye(e.state,n,"CodeMirror plugin crashed")}}deactivate(){this.spec=this.value=null}},zh=O.define(),Fo=O.define(),xr=O.define(),Kh=O.define(),Wo=O.define(),ri=O.define(),$h=O.define();function Ua(i,e){let t=i.state.facet($h);if(!t.length)return t;let n=t.map(s=>s instanceof Function?s(i):s),r=[];return F.spans(n,e.from,e.to,{point(){},span(s,o,l,a){let h=s-e.from,c=o-e.from,f=r;for(let u=l.length-1;u>=0;u--,a--){let d=l[u].spec.bidiIsolate,p;if(a>0&&f.length&&(p=f[f.length-1]).to==h&&p.direction==d)p.to=c,f=p.inner;else{let m={from:h,to:c,direction:d,inner:[]};f.push(m),f=m.inner}}}}),Uh(e.text,r)}function Uh(i,e){for(let t of e){if(t.direction==null){for(let n=t.from,r=0;n<t.to;r++){let s=r<t.inner.length?t.inner[r]:null,o=bd(i,n,s?s.from:t.to);if(o!=null){t.direction=o;break}if(!s)break;n=s.to}t.direction==null&&(t.direction=V.LTR)}Uh(i,t.inner)}return e}var Gh=O.define(),Jh=O.define();function jo(i){let e=[];for(let t of i.state.facet(Jh)){let n=t(i);n&&e.push(n)}for(let t of i.state.facet(Gh)){let n=t(i);if(n){let{win:r}=i,s=0,o=r.innerWidth,l=0,a=r.innerHeight;if(i.viewState.scrollParent){let c=i.viewState.scrollParent.getBoundingClientRect();s=Math.max(c.left,s),o=Math.min(c.right,o),l=Math.max(c.top,l),a=Math.min(c.bottom,a)}let h={elt:i.dom};n.left!=null&&(h.left=s+n.left),n.right!=null&&(h.right=o-n.right),n.top!=null&&(h.top=l+n.top),n.bottom!=null&&(h.bottom=a-n.bottom),e.push(h)}}return e}var qn=O.define(),We=class i{constructor(e,t,n,r){this.fromA=e,this.toA=t,this.fromB=n,this.toB=r}join(e){return new i(Math.min(this.fromA,e.fromA),Math.max(this.toA,e.toA),Math.min(this.fromB,e.fromB),Math.max(this.toB,e.toB))}addToSet(e){let t=e.length,n=this;for(;t>0;t--){let r=e[t-1];if(!(r.fromA>n.toA)){if(r.toA<n.fromA)break;n=n.join(r),e.splice(t-1,1)}}return e.splice(t,0,n),e}static extendWithRanges(e,t){if(t.length==0)return e;let n=[];for(let r=0,s=0,o=0;;){let l=r<e.length?e[r].fromB:1e9,a=s<t.length?t[s]:1e9,h=Math.min(l,a);if(h==1e9)break;let c=h+o,f=h,u=c;for(;;)if(s<t.length&&t[s]<=f){let d=t[s+1];s+=2,f=Math.max(f,d);for(let p=r;p<e.length&&e[p].fromB<=f;p++)o=e[p].toA-e[p].toB;u=Math.max(u,d+o)}else if(r<e.length&&e[r].fromB<=f){let d=e[r++];f=Math.max(f,d.toB),u=Math.max(u,d.toA),o=d.toA-d.toB}else break;n.push(new i(c,u,h,f))}return n}},ar=class i{constructor(e,t,n){this.view=e,this.state=t,this.transactions=n,this.flags=0,this.startState=e.state,this.changes=me.empty(this.startState.doc.length);for(let s of n)this.changes=this.changes.compose(s.changes);let r=[];this.changes.iterChangedRanges((s,o,l,a)=>r.push(new We(s,o,l,a))),this.changedRanges=r}static create(e,t,n){return new i(e,t,n)}get viewportChanged(){return(this.flags&4)>0}get viewportMoved(){return(this.flags&8)>0}get heightChanged(){return(this.flags&2)>0}get geometryChanged(){return this.docChanged||(this.flags&18)>0}get focusChanged(){return(this.flags&1)>0}get docChanged(){return!this.changes.empty}get selectionSet(){return this.transactions.some(e=>e.selection)}get empty(){return this.flags==0&&this.transactions.length==0}},vd=[],J=class{constructor(e,t,n=0){this.dom=e,this.length=t,this.flags=n,this.parent=null,e.cmTile=this}get breakAfter(){return this.flags&1}get children(){return vd}isWidget(){return!1}get isHidden(){return!1}isComposite(){return!1}isLine(){return!1}isText(){return!1}isBlock(){return!1}get domAttrs(){return null}sync(e){if(this.flags|=2,this.flags&4){this.flags&=-5;let t=this.domAttrs;t&&id(this.dom,t)}}toString(){return this.constructor.name+(this.children.length?`(${this.children})`:"")+(this.breakAfter?"#":"")}destroy(){this.parent=null}setDOM(e){this.dom=e,e.cmTile=this}get posAtStart(){return this.parent?this.parent.posBefore(this):0}get posAtEnd(){return this.posAtStart+this.length}posBefore(e,t=this.posAtStart){let n=t;for(let r of this.children){if(r==e)return n;n+=r.length+r.breakAfter}throw new RangeError("Invalid child in posBefore")}posAfter(e){return this.posBefore(e)+e.length}covers(e){return!0}coordsIn(e,t,n){return null}domPosFor(e,t){let n=yt(this.dom),r=this.length?e>0:t>0;return new Xe(this.parent.dom,n+(r?1:0),e==0||e==this.length)}markDirty(e){this.flags&=-3,e&&(this.flags|=4),this.parent&&this.parent.flags&2&&this.parent.markDirty(!1)}get overrideDOMText(){return null}get root(){for(let e=this;e;e=e.parent)if(e instanceof xn)return e;return null}static get(e){return e.cmTile}},bn=class extends J{constructor(e){super(e,0),this._children=[]}isComposite(){return!0}get children(){return this._children}get lastChild(){return this.children.length?this.children[this.children.length-1]:null}append(e){this.children.push(e),e.parent=this}sync(e){if(this.flags&2)return;super.sync(e);let t=this.dom,n=null,r,s=e?.node==t?e:null,o=0;for(let l of this.children){if(l.sync(e),o+=l.length+l.breakAfter,r=n?n.nextSibling:t.firstChild,s&&r!=l.dom&&(s.written=!0),l.dom.parentNode==t)for(;r&&r!=l.dom;)r=Ga(r);else t.insertBefore(l.dom,r);n=l.dom}for(r=n?n.nextSibling:t.firstChild,s&&r&&(s.written=!0);r;)r=Ga(r);this.length=o}};function Ga(i){let e=i.nextSibling;return i.parentNode.removeChild(i),e}var xn=class extends bn{constructor(e,t){super(t),this.view=e}owns(e){for(;e;e=e.parent)if(e==this)return!0;return!1}isBlock(){return!0}nearest(e){for(;;){if(!e)return null;let t=J.get(e);if(t&&this.owns(t))return t;e=e.parentNode}}blockTiles(e){for(let t=[],n=this,r=0,s=0;;)if(r==n.children.length){if(!t.length)return;n=n.parent,n.breakAfter&&s++,r=t.pop()}else{let o=n.children[r++];if(o instanceof bt)t.push(r),n=o,r=0;else{let l=s+o.length,a=e(o,s);if(a!==void 0)return a;s=l+o.breakAfter}}}resolveBlock(e,t){let n,r=-1,s,o=-1;if(this.blockTiles((l,a)=>{let h=a+l.length;if(e>=a&&e<=h){if(l.isWidget()&&t>=-1&&t<=1){if(l.flags&32)return!0;l.flags&16&&(n=void 0)}(a<e||e==h&&(t<-1?l.length:l.covers(1)))&&(!n||!l.isWidget()&&n.isWidget())&&(n=l,r=e-a),(h>e||e==a&&(t>1?l.length:l.covers(-1)))&&(!s||!l.isWidget()&&s.isWidget())&&(s=l,o=e-a)}}),!n&&!s)throw new Error("No tile at position "+e);return n&&t<0||!s?{tile:n,offset:r}:{tile:s,offset:o}}},bt=class i extends bn{constructor(e,t,n){super(e),this.wrapper=t,this._attrs=n?Qn(this.wrapper.attributes,{class:"cm-wrapper-partial-top"}):this.wrapper.attributes,this.flags|=4}setPartialBottom(){this._attrs=Qn(this._attrs,{class:"cm-wrapper-partial-bottom"})}isBlock(){return!0}covers(e){return this.children.length?e<0?this.children[0].covers(-1):this.lastChild.covers(1):!1}get domAttrs(){return this._attrs}static of(e,t,n){return new i(n||document.createElement(e.tagName),e,t)}},kn=class i extends bn{constructor(e,t){super(e),this.attrs=t}isLine(){return!0}static start(e,t,n){let r=new i(t||document.createElement("div"),e);return(!t||!n)&&(r.flags|=4),r}get domAttrs(){return this.attrs}resolveInline(e,t,n=!1){let r=null,s=-1,o=null,l=-1;function a(c,f){for(let u=0,d=0;u<c.children.length&&d<=f;u++){let p=c.children[u],m=d+p.length;m>=f&&(p.isComposite()?a(p,f-d):(!o||n&&o.isHidden&&(t>0&&!(o.flags&32)||n&&Sd(o,p)))&&(m>f||p.flags&32&&t<=1)?(o=p,l=f-d):(d<f||p.flags&16&&!(n&&p.isHidden)&&t>=-1)&&(r=p,s=f-d)),d=m}}a(this,e);let h=(t<0?r:o)||r||o;return h?{tile:h,offset:h==r?s:l}:null}coordsIn(e,t,n){let r=this.resolveInline(e,t,!0);return r?r.tile.coordsIn(Math.max(0,r.offset),t,n):wd(this)}domIn(e,t){let n=this.resolveInline(e,t);if(n){let{tile:r,offset:s}=n;if(this.dom.contains(r.dom))return r.isText()?new Xe(r.dom,Math.min(r.dom.nodeValue.length,s)):r.domPosFor(s,r.flags&16?1:r.flags&32?-1:t);let o=n.tile.parent,l=!1;for(let a of o.children){if(l)return new Xe(a.dom,0);a==n.tile&&(l=!0)}}return new Xe(this.dom,0)}};function wd(i){let e=i.dom.lastChild;if(!e)return i.dom.getBoundingClientRect();let t=er(e);return t[t.length-1]||null}function Sd(i,e){let t=i.coordsIn(0,1),n=e.coordsIn(0,1);return t&&n&&n.top<t.bottom}var ke=class i extends bn{constructor(e,t){super(e),this.mark=t}get domAttrs(){return this.mark.attrs}static of(e,t){let n=new i(t||document.createElement(e.tagName),e);return t||(n.flags|=4),n}},Nt=class i extends J{constructor(e,t){super(e,t.length),this.text=t}sync(e){this.flags&2||(super.sync(e),this.dom.nodeValue!=this.text&&(e&&e.node==this.dom&&(e.written=!0),this.dom.nodeValue=this.text))}isText(){return!0}toString(){return JSON.stringify(this.text)}coordsIn(e,t,n){let r=this.dom.nodeValue.length;e>r&&(e=r);let s=e,o=e,l=0;e==0&&t<0||e==r&&t>=0?C.chrome||C.gecko||(e?(s--,l=1):o<r&&(o++,l=-1)):t<0?s--:o<r&&o++;let a=ni(this.dom,s,o).getClientRects();if(!a.length)return null;let h=a[(l?l<0:t>=0)?0:a.length-1];return C.safari&&!l&&h.width==0&&(h=Array.prototype.find.call(a,c=>c.width)||h),n==null?h:lr(h,(l?l>0:t<0)==n)}static of(e,t){let n=new i(t||document.createTextNode(e),e);return t||(n.flags|=2),n}},Ft=class i extends J{constructor(e,t,n,r){super(e,t,r),this.widget=n}isWidget(){return!0}get isHidden(){return this.widget.isHidden}covers(e){return this.flags&48?!1:(this.flags&(e<0?64:128))>0}coordsIn(e,t){return this.coordsInWidget(e,t,!1)}coordsInWidget(e,t,n){let r=this.widget.coordsAt(this.dom,e,t);if(r)return r;if(n)return lr(this.dom.getBoundingClientRect(),this.length?e==0:t<=0);{let s=this.dom.getClientRects(),o=null;if(!s.length)return null;let l=this.flags&16?!0:this.flags&32?!1:e>0;for(let a=l?s.length-1:0;o=s[a],!(e>0?a==0:a==s.length-1||o.top<o.bottom);a+=l?-1:1);return lr(o,!l)}}get overrideDOMText(){if(!this.length)return N.empty;let{root:e}=this;if(!e)return N.empty;let t=this.posAtStart;return e.view.state.doc.slice(t,t+this.length)}destroy(){super.destroy(),this.widget.destroy(this.dom)}static of(e,t,n,r,s){return s||(s=e.toDOM(t),e.editable||(s.contentEditable="false")),new i(s,n,e,r)}},vn=class extends J{constructor(e){let t=document.createElement("img");t.className="cm-widgetBuffer",t.setAttribute("aria-hidden","true"),super(t,0,e)}get isHidden(){return!0}get overrideDOMText(){return N.empty}coordsIn(e,t,n){let r=this.dom.getBoundingClientRect();return n==null?r:lr(r,t>0==n)}},Xs=class{constructor(e){this.index=0,this.beforeBreak=!1,this.parents=[],this.tile=e}advance(e,t,n){let{tile:r,index:s,beforeBreak:o,parents:l}=this;for(;e||t>0;)if(r.isComposite())if(o){if(!e)break;n&&n.break(),e--,o=!1}else if(s==r.children.length){if(!e&&!l.length)break;n&&n.leave(r),o=!!r.breakAfter,{tile:r,index:s}=l.pop(),s++}else{let a=r.children[s],h=a.breakAfter;(t>0?a.length<=e:a.length<e)&&(!n||n.skip(a,0,a.length)!==!1||!a.isComposite)?(o=!!h,s++,e-=a.length):(l.push({tile:r,index:s}),r=a,s=0,n&&a.isComposite()&&n.enter(a))}else{let a=r.length;if(s<a&&e){let h=Math.min(e,a-s);n&&n.skip(r,s,s+h),e-=h,s+=h}if(s==a)o=!!r.breakAfter,{tile:r,index:s}=l.pop(),s++;else if(!e)break}return this.tile=r,this.index=s,this.beforeBreak=o,this}get root(){return this.parents.length?this.parents[0].tile:this.tile}},Qs=class{constructor(e,t,n,r){this.from=e,this.to=t,this.wrapper=n,this.rank=r}},Zs=class{constructor(e,t){this.tile=e,this.to=t}},eo=class{constructor(e,t,n){this.cache=e,this.root=t,this.blockWrappers=n,this.curLine=null,this.lastBlock=null,this.afterWidget=null,this.pos=0,this.activeWrappers=[],this.wrapperPos=0,this.openWrappers=[],this.lastGapEnd=0}addText(e,t,n,r){var s;this.flushBuffer();let o=this.ensureMarks(t,n),l=o.lastChild;if(l&&l.isText()&&!(l.flags&8)&&l.length+e.length<512){this.cache.reused.set(l,2);let a=o.children[o.children.length-1]=new Nt(l.dom,l.text+e);a.parent=o}else o.append(r||Nt.of(e,(s=this.cache.find(Nt))===null||s===void 0?void 0:s.dom));this.pos+=e.length,this.afterWidget=null}addComposition(e,t){let n=this.curLine;n.dom!=t.line.dom&&(n.setDOM(this.cache.reused.has(t.line)?Ps(t.line.dom):t.line.dom),this.cache.reused.set(t.line,2));let r=n;for(let l=t.marks.length-1;l>=0;l--){let a=t.marks[l],h=r.lastChild;if(h instanceof ke&&h.mark.eq(a.mark))h.dom!=a.dom&&h.setDOM(Ps(a.dom)),r=h;else{let{dom:c}=a;this.cache.reused.get(a)&&J.get(a.dom)&&(c=Ps(a.dom));let f=ke.of(a.mark,c);r.append(f),r=f}this.cache.reused.set(a,2)}let s=J.get(e.text);s&&this.cache.reused.set(s,2);let o=new Nt(e.text,e.text.nodeValue);o.flags|=8,this.pos=e.range.toB,r.append(o)}addInlineWidget(e,t,n){let r=this.afterWidget&&e.flags&48&&(this.afterWidget.flags&48)==(e.flags&48);r||this.flushBuffer();let s=this.ensureMarks(t,n);!r&&!(e.flags&16)&&s.append(this.getBuffer(1)),s.append(e),this.pos+=e.length,this.afterWidget=e}addMark(e,t,n){this.flushBuffer(),this.ensureMarks(t,n).append(e),this.pos+=e.length,this.afterWidget=null}addBlockWidget(e){if(e.widget instanceof mn){for(;this.openWrappers.length;)this.openWrappers.pop().tile.setPartialBottom();this.root.append(e),this.lastGapEnd=this.pos}else this.getBlockPos().append(e);this.pos+=e.length,this.lastBlock=e,this.endLine()}continueWidget(e){let t=this.afterWidget||this.lastBlock;t.length+=e,this.pos+=e}addLineStart(e,t){var n;e||(e=Yh);let r=kn.start(e,t||((n=this.cache.find(kn))===null||n===void 0?void 0:n.dom),!!t);this.getBlockPos().append(this.lastBlock=this.curLine=r)}addLine(e){this.getBlockPos().append(e),this.pos+=e.length,this.lastBlock=e,this.endLine()}addBreak(){this.lastBlock.flags|=1,this.endLine(),this.pos++}addLineStartIfNotCovered(e){this.blockPosCovered()||this.addLineStart(e)}ensureLine(e){this.curLine||this.addLineStart(e)}ensureMarks(e,t){var n;let r=this.curLine;for(let s=e.length-1;s>=0;s--){let o=e[s],l;if(t>0&&(l=r.lastChild)&&l instanceof ke&&l.mark.eq(o))r=l,t--;else{let a=ke.of(o,(n=this.cache.find(ke,h=>h.mark.eq(o)))===null||n===void 0?void 0:n.dom);r.append(a),r=a,t=0}}return r}endLine(){if(this.curLine){this.flushBuffer();let e=this.curLine.lastChild;(!e||!Ja(this.curLine,!1)||e.dom.nodeName!="BR"&&e.isWidget()&&!(C.ios&&Ja(this.curLine,!0)))&&this.curLine.append(this.cache.findWidget(Ns,0,32)||new Ft(Ns.toDOM(),0,Ns,32)),this.curLine=this.afterWidget=null}}updateActiveWrappers(){let e=this.activeWrappers;this.wrapperPos>this.pos+1e4&&(this.blockWrappers.goto(this.pos),e.length=0);for(let t=e.length-1;t>=0;t--)e[t].to<this.pos&&e.splice(t,1);for(let t=this.blockWrappers;t.value&&t.from<=this.pos;t.next())if(t.to>=this.pos){let n=t.rank*102+t.value.rank,r=new Qs(t.from,t.to,t.value,n),s=e.length;for(;s>0&&(e[s-1].rank-r.rank||e[s-1].to-r.to)<0;)s--;e.splice(s,0,r)}this.wrapperPos=this.pos}updateOpenWrappers(){for(;this.openWrappers.length>this.activeWrappers.length;)this.openWrappers.pop();let e=this.root;for(let t=0,n=!0;t<this.activeWrappers.length;t++){let r=this.activeWrappers[t],s=n&&t<this.openWrappers.length?this.openWrappers[t]:null;if(s&&s.to>=this.pos&&s.tile.wrapper.eq(r.wrapper))e=this.openWrappers[t].tile;else{let o=this.cache.find(bt,a=>a.wrapper.eq(r.wrapper)),l=bt.of(r.wrapper,r.from<this.lastGapEnd,o?.dom);this.openWrappers[t]=new Zs(l,r.to),e.append(l),e=l,n=!1}}return e}getBlockPos(){return this.updateActiveWrappers(),this.updateOpenWrappers()}blockPosCovered(){let e=this.lastBlock;return e!=null&&!e.breakAfter&&(!e.isWidget()||(e.flags&160)>0)}getBuffer(e){let t=2|(e<0?16:32),n=this.cache.find(vn,void 0,1);return n&&(n.flags=t),n||new vn(t)}flushBuffer(){this.afterWidget&&!(this.afterWidget.flags&32)&&(this.afterWidget.parent.append(this.getBuffer(-1)),this.afterWidget=null)}},to=class{constructor(e){this.skipCount=0,this.text="",this.textOff=0,this.cursor=e.iter()}skip(e){this.textOff+e<=this.text.length?this.textOff+=e:(this.skipCount+=e-(this.text.length-this.textOff),this.text="",this.textOff=0)}next(e){if(this.textOff==this.text.length){let{value:r,lineBreak:s,done:o}=this.cursor.next(this.skipCount);if(this.skipCount=0,o)throw new Error("Ran out of text content when drawing inline views");this.text=r;let l=this.textOff=Math.min(e,r.length);return s?null:r.slice(0,l)}let t=Math.min(this.text.length,this.textOff+e),n=this.text.slice(this.textOff,t);return this.textOff=t,n}},hr=[Ft,kn,Nt,ke,vn,bt,xn];for(let i=0;i<hr.length;i++)hr[i].bucket=i;var no=class{constructor(e){this.view=e,this.buckets=hr.map(()=>[]),this.index=hr.map(()=>0),this.reused=new Map,this.dir=1}add(e){let t=e.constructor.bucket,n=this.buckets[t];n.length<6?n.push(e):n[this.index[t]=(this.index[t]+1)%6]=e}find(e,t,n=2){let r=e.bucket,s=this.buckets[r],o=this.index[r],[l,a,h]=this.dir>0?[0,s.length,1]:[s.length-1,-1,-1];for(let c=l;c!=a;c+=h){let f=(c+o)%s.length,u=s[f];if((!t||t(u))&&!this.reused.has(u))return s.splice(f,1),f<o&&this.index[r]--,this.reused.set(u,n),u}return null}findWidget(e,t,n){let r=this.buckets[0];if(r.length)for(let s=0,o=0;;s++){if(s==r.length){if(o)return null;o=1,s=0}let l=r[s];if(!this.reused.has(l)&&(o==0?l.widget.compare(e):l.widget.constructor==e.constructor&&e.updateDOM(l.dom,this.view,l.widget)))return r.splice(s,1),s<this.index[0]&&this.index[0]--,l.widget==e&&l.length==t&&(l.flags&497)==n?(this.reused.set(l,1),l):(this.reused.set(l,2),new Ft(l.dom,t,e,l.flags&-498|n))}}reuse(e){return this.reused.set(e,1),e}maybeReuse(e,t=2){if(!this.reused.has(e))return this.reused.set(e,t),e.dom}clear(){for(let e=0;e<this.buckets.length;e++)this.buckets[e].length=this.index[e]=0}},io=class{constructor(e,t,n,r,s){this.view=e,this.decorations=r,this.disallowBlockEffectsFor=s,this.openWidget=!1,this.openMarks=0,this.cache=new no(e),this.text=new to(e.state.doc),this.builder=new eo(this.cache,new xn(e,e.contentDOM),F.iter(n)),this.cache.reused.set(t,2),this.old=new Xs(t),this.reuseWalker={skip:(o,l,a)=>{if(this.cache.add(o),o.isComposite())return!1},enter:o=>this.cache.add(o),leave:()=>{},break:()=>{}}}run(e,t){let n=t&&this.getCompositionContext(t.text);for(let r=0,s=0,o=0;;){let l=o<e.length?e[o++]:null,a=l?l.fromA:this.old.root.length;if(a>r){let h=a-r;this.cache.dir=-1,this.preserve(h,!o,!l),this.cache.dir=1,r=a,s+=h}if(!l)break;t&&l.fromA<=t.range.fromA&&l.toA>=t.range.toA?(this.forward(l.fromA,t.range.fromA,t.range.fromA<t.range.toA?1:-1),this.emit(s,t.range.fromB),this.builder.flushBuffer(),this.cache.clear(),this.builder.addComposition(t,n),this.text.skip(t.range.toB-t.range.fromB),this.forward(t.range.fromA,l.toA),this.emit(t.range.toB,l.toB)):(this.forward(l.fromA,l.toA),this.emit(s,l.toB)),s=l.toB,r=l.toA}return this.builder.curLine&&this.builder.endLine(),this.builder.root}preserve(e,t,n){let r=Md(this.old),s=this.openMarks;this.old.advance(e,n?1:-1,{skip:(o,l,a)=>{if(o.isWidget())if(this.openWidget)this.builder.continueWidget(a-l);else{let h=a>0||l<o.length?Ft.of(o.widget,this.view,a-l,o.flags&496,this.cache.maybeReuse(o)):this.cache.reuse(o);h.flags&256?(h.flags&=-2,this.builder.addBlockWidget(h)):(this.builder.ensureLine(null),this.builder.addInlineWidget(h,r,s),s=r.length)}else if(o.isText())this.builder.ensureLine(null),!l&&a==o.length&&!this.cache.reused.has(o)?this.builder.addText(o.text,r,s,this.cache.reuse(o)):(this.cache.add(o),this.builder.addText(o.text.slice(l,a),r,s)),s=r.length;else if(o.isLine())o.flags&=-2,this.cache.reused.set(o,1),this.builder.addLine(o);else if(o instanceof vn)this.cache.add(o);else if(o instanceof ke)this.builder.ensureLine(null),this.builder.addMark(o,r,s),this.cache.reused.set(o,1),s=r.length;else return!1;this.openWidget=!1},enter:o=>{o.isLine()?this.builder.addLineStart(o.attrs,this.cache.maybeReuse(o)):(this.cache.add(o),o instanceof ke&&r.unshift(o.mark)),this.openWidget=!1},leave:o=>{o.isLine()?r.length&&(r.length=s=0):o instanceof ke&&(r.shift(),s=Math.min(s,r.length))},break:()=>{this.builder.addBreak(),this.openWidget=!1}}),this.text.skip(e)}emit(e,t){let n=null,r=this.builder,s=-1,o=F.spans(this.decorations,e,t,{point:(l,a,h,c,f,u)=>{if(h instanceof _t){if(this.disallowBlockEffectsFor[u]){if(h.block)throw new RangeError("Block decorations may not be specified via plugins");if(a>this.view.state.doc.lineAt(l).to)throw new RangeError("Decorations that replace line breaks may not be specified via plugins")}if(s=c.length,f>c.length)r.continueWidget(a-l);else{let d=h.widget||(h.block?xt.block:xt.inline),p=Cd(h),m=this.cache.findWidget(d,a-l,p)||Ft.of(d,this.view,a-l,p);h.block?(h.startSide>0&&r.addLineStartIfNotCovered(n),r.addBlockWidget(m)):(r.ensureLine(n),r.addInlineWidget(m,c,f))}n=null}else n=Ad(n,h);a>l&&this.text.skip(a-l)},span:(l,a,h,c)=>{for(let f=l;f<a;){let u=this.text.next(Math.min(512,a-f));u==null?(r.addLineStartIfNotCovered(n),r.addBreak(),f++):(r.ensureLine(n),r.addText(u,h,f==l?c:h.length),f+=u.length),n=null}s=h.length}});s>-1&&(this.openWidget=o>s),this.openWidget||r.addLineStartIfNotCovered(n),this.openMarks=o}forward(e,t,n=1){t-e<=10?this.old.advance(t-e,n,this.reuseWalker):(this.old.advance(5,-1,this.reuseWalker),this.old.advance(t-e-10,-1),this.old.advance(5,n,this.reuseWalker))}getCompositionContext(e){let t=[],n=null;for(let r=e.parentNode;;r=r.parentNode){let s=J.get(r);if(r==this.view.contentDOM)break;s instanceof ke?t.push(s):s?.isLine()?n=s:s instanceof bt||(r.nodeName=="DIV"&&!n?n=new kn(r,Yh):n||t.push(ke.of(new Zn({tagName:r.nodeName.toLowerCase(),attributes:rd(r)}),r)))}return n?{line:n,marks:t}:null}};function Ja(i,e){let t=n=>{for(let r of n.children)if((e?r.isText():r.length)||t(r))return!0;return!1};return t(i)}function Cd(i){let e=i.isReplace?(i.startSide<0?64:0)|(i.endSide>0?128:0):i.startSide>0?32:16;return i.block&&(e|=256),e}var Yh={class:"cm-line"};function Ad(i,e){let t=e.spec.attributes,n=e.spec.class;return!t&&!n||(i||(i={class:"cm-line"}),t&&Qn(t,i),n&&(i.class+=" "+n)),i}function Md(i){let e=[];for(let t=i.parents.length;t>1;t--){let n=t==i.parents.length?i.tile:i.parents[t].tile;n instanceof ke&&e.push(n.mark)}return e}function Ps(i){let e=J.get(i);return e&&e.setDOM(i.cloneNode()),i}var xt=class extends gt{constructor(e){super(),this.tag=e}eq(e){return e.tag==this.tag}toDOM(){return document.createElement(this.tag)}updateDOM(e){return e.nodeName.toLowerCase()==this.tag}get isHidden(){return!0}};xt.inline=new xt("span");xt.block=new xt("div");var Ns=new class extends gt{toDOM(){return document.createElement("br")}get isHidden(){return!0}get editable(){return!0}},mn=class extends gt{constructor(e){super(),this.height=e}toDOM(){let e=document.createElement("div");return e.className="cm-gap",this.updateDOM(e),e}eq(e){return e.height==this.height}updateDOM(e){return e.style.height=this.height+"px",!0}get editable(){return!0}get estimatedHeight(){return this.height}ignoreEvent(){return!1}},cr=class{constructor(e){this.view=e,this.decorations=[],this.blockWrappers=[],this.dynamicDecorationMap=[!1],this.domChanged=null,this.hasComposition=null,this.editContextFormatting=P.none,this.lastCompositionAfterCursor=!1,this.minWidth=0,this.minWidthFrom=0,this.minWidthTo=0,this.impreciseAnchor=null,this.impreciseHead=null,this.forceSelection=!1,this.lastUpdate=Date.now(),this.updateDeco(),this.tile=new xn(e,e.contentDOM),this.updateInner([new We(0,0,0,e.state.doc.length)],null)}update(e){var t;let n=e.changedRanges;this.minWidth>0&&n.length&&(n.every(({fromA:c,toA:f})=>f<this.minWidthFrom||c>this.minWidthTo)?(this.minWidthFrom=e.changes.mapPos(this.minWidthFrom,1),this.minWidthTo=e.changes.mapPos(this.minWidthTo,1)):this.minWidth=this.minWidthFrom=this.minWidthTo=0),this.updateEditContextFormatting(e);let r=-1;this.view.inputState.composing>=0&&!this.view.observer.editContext&&(!((t=this.domChanged)===null||t===void 0)&&t.newSel?r=this.domChanged.newSel.head:!Rd(e.changes,this.hasComposition)&&!e.selectionSet&&(r=e.state.selection.main.head));let s=r>-1?Od(this.view,e.changes,r):null;if(this.domChanged=null,this.hasComposition){let{from:c,to:f}=this.hasComposition;n=new We(c,f,e.changes.mapPos(c,-1),e.changes.mapPos(f,1)).addToSet(n.slice())}this.hasComposition=s?{from:s.range.fromB,to:s.range.toB}:null,(C.ie||C.chrome)&&!s&&e&&e.state.doc.lines!=e.startState.doc.lines&&(this.forceSelection=!0);let o=this.decorations,l=this.blockWrappers;this.updateDeco();let a=Bd(o,this.decorations,e.changes);a.length&&(n=We.extendWithRanges(n,a));let h=Id(l,this.blockWrappers,e.changes);return h.length&&(n=We.extendWithRanges(n,h)),s&&!n.some(c=>c.fromA<=s.range.fromA&&c.toA>=s.range.toA)&&(n=s.range.addToSet(n.slice())),this.tile.flags&2&&n.length==0?!1:(this.updateInner(n,s),e.transactions.length&&(this.lastUpdate=Date.now()),!0)}updateInner(e,t){this.view.viewState.setMustMeasure();let{observer:n}=this.view;n.ignore(()=>{if(t||e.length){let o=this.tile,l=new io(this.view,o,this.blockWrappers,this.decorations,this.dynamicDecorationMap);t&&J.get(t.text)&&l.cache.reused.set(J.get(t.text),2),this.tile=l.run(e,t),ro(o,l.cache.reused)}this.tile.dom.style.height=this.view.viewState.contentHeight/this.view.scaleY+"px",this.tile.dom.style.flexBasis=this.minWidth?this.minWidth+"px":"";let s=C.chrome||C.ios?{node:n.selectionRange.focusNode,written:!1}:void 0;this.tile.sync(s),s&&(s.written||n.selectionRange.focusNode!=s.node||!this.tile.dom.contains(s.node))&&(this.forceSelection=!0),this.tile.dom.style.height=""});let r=[];if(this.view.viewport.from||this.view.viewport.to<this.view.state.doc.length)for(let s of this.tile.children)s.isWidget()&&s.widget instanceof mn&&r.push(s.dom);n.updateGaps(r)}updateEditContextFormatting(e){this.editContextFormatting=this.editContextFormatting.map(e.changes);for(let t of e.transactions)for(let n of t.effects)n.is(qh)&&(this.editContextFormatting=n.value)}updateSelection(e=!1,t=!1){let{view:n}=this,r=n.state.selection.main;(e||!n.observer.selectionRange.focusNode)&&n.observer.readSelectionRange();let{dom:s}=this.tile,o=n.root.activeElement,l=o==s,a=!l&&!(n.state.facet(ot)||s.tabIndex>-1)&&Kn(s,n.observer.selectionRange)&&!(o&&s.contains(o));if(!(l||t||a))return;if(n.inputState.androidSelection>-1){n.inputState.androidSelectionNeedsFlush=!0;return}let h=this.forceSelection;this.forceSelection=!1;let c,f;if(r.empty?f=c=this.inlineDOMNearPos(r.anchor,r.assoc||1):(f=this.inlineDOMNearPos(r.head,r.head==r.from?1:-1),c=this.inlineDOMNearPos(r.anchor,r.anchor==r.from?1:-1)),C.gecko&&r.empty&&!this.hasComposition&&Td(c)){let d=document.createTextNode("");n.observer.ignore(()=>c.node.insertBefore(d,c.node.childNodes[c.offset]||null)),c=f=new Xe(d,0),h=!0}let u=n.observer.selectionRange;(h||!u.focusNode||(!$n(c.node,c.offset,u.anchorNode,u.anchorOffset)||!$n(f.node,f.offset,u.focusNode,u.focusOffset))&&!this.suppressWidgetCursorChange(u,r))&&(n.observer.ignore(()=>{C.android&&C.chrome&&s.contains(u.focusNode)&&Ld(u.focusNode,s)&&(s.blur(),s.focus({preventScroll:!0}));let d=ti(n.root);if(d)if(r.empty){if(C.gecko){let p=Dd(c.node,c.offset);if(p&&p!=3){let m=(p==1?Oh:Dh)(c.node,c.offset);m&&(c=new Xe(m.node,m.offset))}}d.collapse(c.node,c.offset),r.bidiLevel!=null&&d.caretBidiLevel!==void 0&&(d.caretBidiLevel=r.bidiLevel)}else if(d.extend){d.collapse(c.node,c.offset);try{d.extend(f.node,f.offset)}catch{}}else{let p=document.createRange();r.anchor>r.head&&([c,f]=[f,c]),p.setEnd(f.node,f.offset),p.setStart(c.node,c.offset),d.removeAllRanges(),d.addRange(p)}a&&n.root.activeElement==s&&(s.blur(),o&&o.focus())}),n.observer.setSelectionRange(c,f)),this.impreciseAnchor=c.precise?null:new Xe(u.anchorNode,u.anchorOffset),this.impreciseHead=f.precise?null:new Xe(u.focusNode,u.focusOffset)}suppressWidgetCursorChange(e,t){return this.hasComposition&&t.empty&&$n(e.focusNode,e.focusOffset,e.anchorNode,e.anchorOffset)&&this.posFromDOM(e.focusNode,e.focusOffset)==t.head}enforceCursorAssoc(){if(this.hasComposition)return;let{view:e}=this,t=e.state.selection.main,n=ti(e.root),{anchorNode:r,anchorOffset:s}=e.observer.selectionRange;if(!n||!t.empty||!t.assoc||!n.modify)return;let o=this.lineAt(t.head,t.assoc);if(!o)return;let l=o.posAtStart;if(t.head==l||t.head==l+o.length)return;let a=this.coordsAt(t.head,-1),h=this.coordsAt(t.head,1);if(!a||!h||a.bottom>h.top)return;let c=this.domAtPos(t.head+t.assoc,t.assoc);n.collapse(c.node,c.offset),n.modify("move",t.assoc<0?"forward":"backward","lineboundary"),e.observer.readSelectionRange();let f=e.observer.selectionRange;e.docView.posFromDOM(f.anchorNode,f.anchorOffset)!=t.from&&n.collapse(r,s)}posFromDOM(e,t){let n=this.tile.nearest(e);if(!n)return this.tile.dom.compareDocumentPosition(e)&2?0:this.view.state.doc.length;let r=n.posAtStart;if(n.isComposite()){let s;if(e==n.dom)s=n.dom.childNodes[t];else{let o=lt(e)==0?0:t==0?-1:1;for(;;){let l=e.parentNode;if(l==n.dom)break;o==0&&l.firstChild!=l.lastChild&&(e==l.firstChild?o=-1:o=1),e=l}o<0?s=e:s=e.nextSibling}if(s==n.dom.firstChild)return r;for(;s&&!J.get(s);)s=s.nextSibling;if(!s)return r+n.length;for(let o=0,l=r;;o++){let a=n.children[o];if(a.dom==s)return l;l+=a.length+a.breakAfter}}else return n.isText()?e==n.dom?r+t:r+(t?n.length:0):r}domAtPos(e,t){let{tile:n,offset:r}=this.tile.resolveBlock(e,t);return n.isWidget()?n.domPosFor(r,t):n.domIn(r,t)}inlineDOMNearPos(e,t){let n,r=-1,s=!1,o,l=-1,a=!1;return this.tile.blockTiles((h,c)=>{if(h.isWidget()){if(h.flags&32&&c>=e)return!0;h.flags&16&&(s=!0)}else{let f=c+h.length;if(c<=e&&(n=h,r=e-c,s=f<e),f>=e&&!o&&(o=h,l=e-c,a=c>e),c>e&&o)return!0}}),!n&&!o?this.domAtPos(e,t):(s&&o?n=null:a&&n&&(o=null),n&&t<0||!o?n.domIn(r,t):o.domIn(l,t))}coordsAt(e,t,n){let{tile:r,offset:s}=this.tile.resolveBlock(e,t);return r.isWidget()?r.widget instanceof mn?null:r.coordsInWidget(s,t,!0):r.coordsIn(s,t,n)}lineAt(e,t){let{tile:n}=this.tile.resolveBlock(e,t);return n.isLine()?n:null}coordsForChar(e){let{tile:t,offset:n}=this.tile.resolveBlock(e,1);if(!t.isLine())return null;function r(s,o){if(s.isComposite())for(let l of s.children){if(l.length>=o){let a=r(l,o);if(a)return a}if(o-=l.length,o<0)break}else if(s.isText()&&o<s.length){let l=Z(s.text,o);if(l==o)return null;let a=ni(s.dom,o,l).getClientRects();for(let h=0;h<a.length;h++){let c=a[h];if(h==a.length-1||c.top<c.bottom&&c.left<c.right)return c}}return null}return r(t,n)}measureVisibleLineHeights(e){let t=[],{from:n,to:r}=e,s=this.view.contentDOM.clientWidth,o=s>Math.max(this.view.scrollDOM.clientWidth,this.minWidth)+1,l=-1,a=this.view.textDirection==V.LTR,h=0,c=(f,u,d)=>{for(let p=0;p<f.children.length&&!(u>r);p++){let m=f.children[p],g=u+m.length,y=m.dom.getBoundingClientRect(),{height:w}=y;if(d&&!p&&(h+=y.top-d.top),m instanceof bt)g>n&&c(m,u,y);else if(u>=n&&(h>0&&t.push(-h),t.push(w+h),h=0,o)){let x=m.dom.lastChild,D=x?er(x):[];if(D.length){let M=D[D.length-1],S=a?M.right-y.left:y.right-M.left;S>l&&(l=S,this.minWidth=s,this.minWidthFrom=u,this.minWidthTo=g)}}d&&p==f.children.length-1&&(h+=d.bottom-y.bottom),u=g+m.breakAfter}};return c(this.tile,0,null),t}textDirectionAt(e){let{tile:t}=this.tile.resolveBlock(e,1);return getComputedStyle(t.dom).direction=="rtl"?V.RTL:V.LTR}measureTextSize(){let e=this.tile.blockTiles(o=>{if(o.isLine()&&o.children.length&&o.length<=20){let l=0,a;for(let h of o.children){if(!h.isText()||/[^ -~]/.test(h.text))return;let c=er(h.dom);if(c.length!=1)return;l+=c[0].width,a=c[0].height}if(l)return{lineHeight:o.dom.getBoundingClientRect().height,charWidth:l/o.length,textHeight:a}}});if(e)return e;let t=document.createElement("div"),n,r,s;return t.className="cm-line",t.style.width="99999px",t.style.position="absolute",t.textContent="abc def ghi jkl mno pqr stu",this.view.observer.ignore(()=>{this.tile.dom.appendChild(t);let o=er(t.firstChild)[0];n=t.getBoundingClientRect().height,r=o&&o.width?o.width/27:7,s=o&&o.height?o.height:n,t.remove()}),{lineHeight:n,charWidth:r,textHeight:s}}computeBlockGapDeco(){let e=[],t=this.view.viewState;for(let n=0,r=0;;r++){let s=r==t.viewports.length?null:t.viewports[r],o=s?s.from-1:this.view.state.doc.length;if(o>n){let l=(t.lineBlockAt(o).bottom-t.lineBlockAt(n).top)/this.view.scaleY;e.push(P.replace({widget:new mn(l),block:!0,inclusive:!0,isBlockGap:!0}).range(n,o))}if(!s)break;n=s.to+1}return P.set(e)}updateDeco(){let e=1,t=this.view.state.facet(xr).map(s=>(this.dynamicDecorationMap[e++]=typeof s=="function")?s(this.view):s),n=!1,r=this.view.state.facet(Wo).map((s,o)=>{let l=typeof s=="function";return l&&(n=!0),l?s(this.view):s});for(r.length&&(this.dynamicDecorationMap[e++]=n,t.push(F.join(r))),this.decorations=[this.editContextFormatting,...t,this.computeBlockGapDeco(),this.view.viewState.lineGapDeco];e<this.decorations.length;)this.dynamicDecorationMap[e++]=!1;this.blockWrappers=this.view.state.facet(Kh).map(s=>typeof s=="function"?s(this.view):s)}scrollIntoView(e){if(e.isSnapshot){let l=this.view.viewState.lineBlockAt(e.range.head);this.view.scrollDOM.scrollTop=l.top-e.yMargin,this.view.scrollDOM.scrollLeft=e.xMargin;return}for(let l of this.view.state.facet(Vh))try{if(l(this.view,e.range,e))return!0}catch(a){ye(this.view.state,a,"scroll handler")}let{range:t}=e,n=this.coordsAt(t.head,t.assoc||(t.head>t.anchor?-1:1)),r;if(!n)return;!t.empty&&(r=this.coordsAt(t.anchor,t.anchor>t.head?-1:1))&&(n={left:Math.min(n.left,r.left),top:Math.min(n.top,r.top),right:Math.max(n.right,r.right),bottom:Math.max(n.bottom,r.bottom)});let{offsetWidth:s,offsetHeight:o}=this.view.scrollDOM;if(ld(this.view.scrollDOM,n,jo(this.view),t.head<t.anchor?-1:1,e.x,e.y,Math.max(Math.min(e.xMargin,s),-s),Math.max(Math.min(e.yMargin,o),-o),this.view.textDirection==V.LTR),window.visualViewport&&window.innerHeight-window.visualViewport.height>1&&(n.top>window.visualViewport.offsetTop+window.visualViewport.height||n.bottom<window.visualViewport.offsetTop)){let l=this.view.docView.lineAt(t.head,1);if(l){let a=Ch(l.dom);l.dom.scrollIntoView({block:"nearest"}),Ah(a,!1)}}}lineHasWidget(e){let t=n=>n.isWidget()||n.children.some(t);return t(this.tile.resolveBlock(e,1).tile)}destroy(){ro(this.tile)}};function ro(i,e){let t=e?.get(i);if(t!=1){t==null&&i.destroy();for(let n of i.children)ro(n,e)}}function Td(i){return se(i.node)&&i.node.firstChild&&(i.offset==0||i.node.childNodes[i.offset-1].contentEditable=="false")&&(i.offset==i.node.childNodes.length||i.node.childNodes[i.offset].contentEditable=="false")}function Xh(i,e){let t=i.observer.selectionRange;if(!t.focusNode)return null;let n=Oh(t.focusNode,t.focusOffset),r=Dh(t.focusNode,t.focusOffset),s=n||r;if(r&&n&&r.node!=n.node){let l=J.get(r.node);if(!l||l.isText()&&l.text!=r.node.nodeValue)s=r;else if(i.docView.lastCompositionAfterCursor){let a=J.get(n.node);!a||a.isText()&&a.text!=n.node.nodeValue||(s=r)}}if(i.docView.lastCompositionAfterCursor=s!=n,!s)return null;let o=e-s.offset;return{from:o,to:o+s.node.nodeValue.length,node:s.node}}function Od(i,e,t){let n=Xh(i,t);if(!n)return null;let{node:r,from:s,to:o}=n,l=r.nodeValue;if(/[\n\r]/.test(l)||i.state.doc.sliceString(n.from,n.to)!=l)return null;let a=e.invertedDesc;return{range:new We(a.mapPos(s),a.mapPos(o),s,o),text:r}}function Dd(i,e){return se(i)?(e&&i.childNodes[e-1].contentEditable=="false"?1:0)|(e<i.childNodes.length&&i.childNodes[e].contentEditable=="false"?2:0):0}var Ed=class{constructor(){this.changes=[]}compareRange(e,t){un(e,t,this.changes)}comparePoint(e,t){un(e,t,this.changes)}boundChange(e){un(e,e,this.changes)}};function Bd(i,e,t){let n=new Ed;return F.compare(i,e,t,n),n.changes}var so=class{constructor(){this.changes=[]}compareRange(e,t){un(e,t,this.changes)}comparePoint(){}boundChange(e){un(e,e,this.changes)}};function Id(i,e,t){let n=new so;return F.compare(i,e,t,n),n.changes}function Ld(i,e){for(let t=i;t&&t!=e;t=t.assignedSlot||t.parentNode)if(se(t)&&t.contentEditable=="false")return!0;return!1}function Rd(i,e){let t=!1;return e&&i.iterChangedRanges((n,r)=>{n<e.to&&r>e.from&&(t=!0)}),t}function Pd(i,e,t=1){let n=i.charCategorizer(e),r=i.doc.lineAt(e),s=e-r.from;if(r.length==0)return b.cursor(e);s==0?t=1:s==r.length&&(t=-1);let o=s,l=s;t<0?o=Z(r.text,s,!1):l=Z(r.text,s);let a=n(r.text.slice(o,l));for(;o>0;){let h=Z(r.text,o,!1);if(n(r.text.slice(h,o))!=a)break;o=h}for(;l<r.length;){let h=Z(r.text,l);if(n(r.text.slice(l,h))!=a)break;l=h}return b.undirectionalRange(o+r.from,l+r.from)}function Nd(i,e,t,n,r){let s=Math.round((n-e.left)*i.defaultCharacterWidth);if(i.lineWrapping&&t.height>i.defaultLineHeight*1.5){let l=i.viewState.heightOracle.textHeight,a=Math.floor((r-t.top-(i.defaultLineHeight-l)*.5)/l);s+=a*i.viewState.heightOracle.lineLength}let o=i.state.sliceDoc(t.from,t.to);return t.from+Ra(o,s,i.state.tabSize)}function _d(i,e,t){let n=i.lineBlockAt(e);if(Array.isArray(n.type)){let r;for(let s of n.type){if(s.from>e)break;if(!(s.to<e)){if(s.from<e&&s.to>e)return s;(!r||s.type==ve.Text&&(r.type!=s.type||(t<0?s.from<e:s.to>e)))&&(r=s)}}return r||n}return n}function Fd(i,e,t,n){let r=_d(i,e.head,e.assoc||-1),s=!n||r.type!=ve.Text||!(i.lineWrapping||r.widgetLineBreaks)?null:i.coordsAtPos(e.assoc<0&&e.head>r.from?e.head-1:e.head);if(s){let o=i.dom.getBoundingClientRect(),l=i.textDirectionAt(r.from),a=i.posAndSideAtCoords({x:t==(l==V.LTR)?o.right-1:o.left+1,y:(s.top+s.bottom)/2});if(a)return b.cursor(a.pos,a.assoc)}return b.cursor(t?r.to:r.from,t?1:-1)}function Ya(i,e,t,n){let r=i.state.doc.lineAt(e.head),s=i.bidiSpans(r),o=i.textDirectionAt(r.from);for(let l=e,a=null;;){let h=yd(r,s,o,l,t),c=Rh;if(!h){if(r.number==(t?i.state.doc.lines:1))return l;c=`
`,r=i.state.doc.line(r.number+(t?1:-1)),s=i.bidiSpans(r),h=t?b.cursor(r.from,-1):b.cursor(r.to,1)}if(a){if(!a(c))return l}else{if(!n)return h;a=n(c)}l=h}}function Wd(i,e,t){let n=i.state.charCategorizer(e),r=n(t);return s=>{let o=n(s);return r==U.Space&&(r=o),r==o}}function jd(i,e,t,n){let r=e.head,s=t?1:-1;if(r==(t?i.state.doc.length:0))return b.cursor(r,e.assoc);let o=e.goalColumn,l,a=i.contentDOM.getBoundingClientRect(),h=i.coordsAtPos(r,e.assoc||((e.empty?t:e.head==e.from)?1:-1)),c=i.documentTop;if(h)o==null&&(o=h.left-a.left),l=s<0?h.top:h.bottom;else{let p=i.viewState.lineBlockAt(r);o==null&&(o=Math.min(a.right-a.left,i.defaultCharacterWidth*(r-p.from))),l=(s<0?p.top:p.bottom)+c}let f=a.left+o,u=i.viewState.heightOracle.textHeight>>1,d=n??u;for(let p=0;;p+=u){let m=l+(d+p)*s,g=oo(i,{x:f,y:m},!1,s);if(t?m>a.bottom:m<a.top)return b.cursor(g.pos,g.assoc);let y=i.coordsAtPos(g.pos,g.assoc),w=y?(y.top+y.bottom)/2:0;if(!y||(t?w>l:w<l))return b.cursor(g.pos,g.assoc,void 0,o)}}function Jn(i,e,t){for(;;){let n=0;for(let r of i)r.between(e-1,e+1,(s,o,l)=>{if(e>s&&e<o){let a=n||t||(e-s<o-e?-1:1);e=a<0?s:o,n=a}});if(!n)return e}}function Qh(i,e){let t=null;for(let n=0;n<e.ranges.length;n++){let r=e.ranges[n],s=null;if(r.empty){let o=Jn(i,r.from,0);o!=r.from&&(s=b.cursor(o,-1))}else{let o=Jn(i,r.from,-1),l=Jn(i,r.to,1);(o!=r.from||l!=r.to)&&(r.undirectional?s=b.undirectionalRange(r.from,r.to):s=b.range(r.from==r.anchor?o:l,r.from==r.head?o:l))}s&&(t||(t=e.ranges.slice()),t[n]=s)}return t?b.create(t,e.mainIndex):e}function _s(i,e,t){let n=Jn(i.state.facet(ri).map(r=>r(i)),t.from,e.head>t.from?-1:1);return n==t.from?t:b.cursor(n,n<t.from?1:-1)}var Ie=class{constructor(e,t){this.pos=e,this.assoc=t}};function oo(i,e,t,n){let r=i.contentDOM.getBoundingClientRect(),s=r.top+i.viewState.paddingTop,{x:o,y:l}=e,a=l-s,h;for(;;){if(a<0)return new Ie(0,1);if(a>i.viewState.docHeight)return new Ie(i.state.doc.length,-1);if(h=i.elementAtHeight(a),n==null)break;if(h.type==ve.Text){if(n<0?h.to<i.viewport.from:h.from>i.viewport.to)break;let u=i.docView.coordsAt(n<0?h.from:h.to,n>0?-1:1);if(u&&(n<0?u.top<=a+s:u.bottom>=a+s))break}let f=i.viewState.heightOracle.textHeight/2;a=n>0?h.bottom+f:h.top-f}if(i.viewport.from>=h.to||i.viewport.to<=h.from){if(t)return null;if(h.type==ve.Text){let f=Nd(i,r,h,o,l);return new Ie(f,f==h.from?1:-1)}}if(h.type!=ve.Text)return a<(h.top+h.bottom)/2?new Ie(h.from,1):new Ie(h.to,-1);let c=i.docView.lineAt(h.from,2);return(!c||c.length!=h.length)&&(c=i.docView.lineAt(h.from,-2)),new lo(i,o,l,i.textDirectionAt(h.from)).scanTile(c,h.from)}var lo=class{constructor(e,t,n,r){this.view=e,this.x=t,this.y=n,this.baseDir=r,this.line=null,this.spans=null}bidiSpansAt(e){return(!this.line||this.line.from>e||this.line.to<e)&&(this.line=this.view.state.doc.lineAt(e),this.spans=this.view.bidiSpans(this.line)),this}baseDirAt(e,t){let{line:n,spans:r}=this.bidiSpansAt(e);return r[Le.find(r,e-n.from,-1,t)].level==this.baseDir}dirAt(e,t){let{line:n,spans:r}=this.bidiSpansAt(e);return r[Le.find(r,e-n.from,-1,t)].dir}bidiIn(e,t){let{spans:n,line:r}=this.bidiSpansAt(e);return n.length>1||n.length&&(n[0].level!=this.baseDir||n[0].to+r.from<t)}scan(e,t,n=!1){let r=0,s=e.length-1,o=new Set,l=this.bidiIn(e[0],e[s]),a,h,c=-1,f=1e9,u;e:for(;r<s;){let p=s-r,m=r+s>>1;t:if(o.has(m)){for(let w=1;w<p;w++){let x=m+w;if(x>=s&&(x-=p),!o.has(x)){m=x;break t}}break e}o.add(m);let g=t(m),y=0;if(g)for(let w=0;w<g.length;w++){let x=g[w];if(!(x.width==0&&g.length>1))if(x.bottom<this.y)(!a||a.bottom<x.bottom)&&(a=x),y=1;else if(x.top>this.y)(!h||h.top>x.top)&&(h=x),y=-1;else{let D=x.left>this.x?this.x-x.left:x.right<this.x?this.x-x.right:0,M=Math.abs(D);M<f&&(c=m,f=M,u=x),D&&(y=D<0==(this.baseDir==V.LTR)?-1:1)}}y==-1&&(!l||this.baseDirAt(e[m],1))?s=m:y==1&&(!l||this.baseDirAt(e[m+1],-1))&&(r=m+1)}if(!u){if(!h&&!a)return{i:0,after:!1};let p=a&&(!h||this.y-a.bottom<h.top-this.y)?a:h;return this.y=(p.top+p.bottom)/2,this.scan(e,t,!0)}if(f&&!n){let{top:p,bottom:m}=u;if(a&&a.bottom>(p+p+m)/3)return this.y=a.bottom-1,this.scan(e,t,!0);if(h&&h.top<(p+m+m)/3)return this.y=h.top+1,this.scan(e,t,!0)}let d=(l?this.dirAt(e[c],1):this.baseDir)==V.LTR;return{i:c,after:this.x>(u.left+u.right)/2==d}}scanText(e,t){let n=[];for(let s=0;s<e.length;s=Z(e.text,s))n.push(t+s);n.push(t+e.length);let r=this.scan(n,s=>{let o=n[s]-t,l=n[s+1]-t;return ni(e.dom,o,l).getClientRects()});return r.after?new Ie(n[r.i+1],-1):new Ie(n[r.i],1)}scanTile(e,t){if(!e.length)return new Ie(t,1);if(e.children.length==1){let l=e.children[0];if(l.isText())return this.scanText(l,t);if(l.isComposite())return this.scanTile(l,t)}let n=[t];for(let l=0,a=t;l<e.children.length;l++)n.push(a+=e.children[l].length);let r=this.scan(n,l=>{let a=e.children[l];return a.flags&48?null:(se(a.dom)?a.dom:ni(a.dom,0,a.length)).getClientRects()}),s=e.children[r.i],o=n[r.i];return s.isText()?this.scanText(s,o):s.isComposite()?this.scanTile(s,o):r.after?new Ie(n[r.i+1],-1):new Ie(o,1)}},ln="￿",ao=class{constructor(e,t){this.points=e,this.text="",this.afterBreak=!0,this.lineSeparator=t.state.facet(j.lineSeparator),this.top=t.contentDOM}append(e){this.text+=e,e.length&&(this.afterBreak=!1)}lineBreak(){this.text+=ln,this.afterBreak=!0}readRange(e,t,n){for(let r=e;r;)if(t){let s=r.nextSibling;if(s){if(s==n)break;r=s,t=!1}else{r=r.parentNode;let o=J.get(r);if(o&&!o.parent)break;this.findPointAtEnd(r),(o?o.breakAfter:dn(r))&&!this.isAtDocEnd(r)&&this.lineBreak()}}else{this.findPointBefore(r);let s=J.get(r),o=s&&s.overrideDOMText;if(o!=null){this.findPointInside(r,o.length);for(let l=o.iter();!l.next().done;)l.lineBreak?this.lineBreak():this.append(l.value)}else if(gn(r))this.readTextNode(r);else if(r.nodeName=="BR")r.nextSibling&&this.lineBreak();else if(se(r)){(s?s.isBlock():dn(r))&&!this.afterBreak&&this.lineBreak();let l=r.firstChild;if(l){if(l==n)break;r=l;continue}else(s?s.breakAfter:dn(r)&&!this.isAtDocEnd(r))&&this.lineBreak()}t=!0}return this}readTextNode(e){let t=e.nodeValue;for(let n of this.points)n.node==e&&(n.pos=this.text.length+Math.min(n.offset,t.length));for(let n=0,r=this.lineSeparator?null:/\r\n?|\n/g;;){let s=-1,o=1,l;if(this.lineSeparator?(s=t.indexOf(this.lineSeparator,n),o=this.lineSeparator.length):(l=r.exec(t))&&(s=l.index,o=l[0].length),this.append(t.slice(n,s<0?t.length:s)),s<0)break;if(this.lineBreak(),o>1)for(let a of this.points)a.node==e&&a.pos>this.text.length&&(a.pos-=o-1);n=s+o}}findPointBefore(e){let t=e.parentNode;for(let n of this.points)n.node==t&&t.childNodes[n.offset]==e&&(n.pos=this.text.length)}findPointAtEnd(e){for(let t of this.points)t.node==e&&t.offset==e.childNodes.length&&(t.pos=this.text.length)}findPointInside(e,t){for(let n of this.points)(gn(e)?n.node==e:e.contains(n.node))&&(n.pos=this.text.length+(Hd(e,n.node,n.offset)?t:0))}isAtDocEnd(e){let t;e:for(let n=e;;){let r=n.nextSibling;for(;!r;){let o=n.parentNode;if(!o||o==this.top)break e;n=o,r=n.nextSibling}let s=J.get(r);if(!s?.isWidget())return!1;s&&(t||(t=[])).push(s),n=r}return!(t&&t.some(n=>{var r;return(r=n.overrideDOMText)===null||r===void 0?void 0:r.length}))}};function Hd(i,e,t){for(;;){if(!e||t<lt(e))return!1;if(e==i)return!0;t=yt(e)+1,e=e.parentNode}}var fr=class{constructor(e,t){this.node=e,this.offset=t,this.pos=-1}},ho=class{constructor(e,t,n,r){this.typeOver=r,this.bounds=null,this.text="",this.domChanged=t>-1;let{impreciseHead:s,impreciseAnchor:o}=e.docView,l=e.state.selection;if(e.state.readOnly&&t>-1)this.newSel=null;else if(t>-1&&(this.bounds=Vd(e.docView.tile,t,n))){let a=s||o?[]:zd(e),h=new ao(a,e);this.bounds.startDOM?h.readRange(this.bounds.startDOM,!0,this.bounds.endDOM):e.contentDOM.firstChild&&h.readRange(e.contentDOM.firstChild,!1,this.bounds.endDOM),this.text=h.text,this.newSel=Kd(a,this.bounds.from)}else{let a=e.observer.selectionRange,h=s&&s.node==a.focusNode&&s.offset==a.focusOffset||!Ks(e.contentDOM,a.focusNode)?l.main.head:e.docView.posFromDOM(a.focusNode,a.focusOffset),c=o&&o.node==a.anchorNode&&o.offset==a.anchorOffset||!Ks(e.contentDOM,a.anchorNode)?l.main.anchor:e.docView.posFromDOM(a.anchorNode,a.anchorOffset),f=e.viewport;if((C.ios||C.chrome)&&h!=c&&Math.min(h,c)<=l.main.from&&Math.max(h,c)>=l.main.to&&(f.from>0||f.to<e.state.doc.length)){let u=Math.min(h,c),d=Math.max(h,c),p=f.from-u,m=f.to-d;(p==0||p==1||u==0)&&(m==0||m==-1||d==e.state.doc.length)&&!(c==l.main.anchor&&!l.main.empty)&&(h=0,c=e.state.doc.length)}if(e.inputState.composing>-1&&l.ranges.length>1)this.newSel=l.replaceRange(b.range(c,h));else if(e.lineWrapping&&c==h&&!(l.main.empty&&l.main.head==h)&&e.inputState.lastTouchTime>Date.now()-100){let u=e.coordsAtPos(h,-1),d=0;u&&(d=e.inputState.lastTouchY<=u.bottom?-1:1),this.newSel=b.create([b.cursor(h,d)])}else this.newSel=b.single(c,h)}}};function Vd(i,e,t){let n=null,r=null,s=(o,l)=>{for(let a=0;a<o.children.length&&!r;a++){let h=o.children[a],c=l+h.length;h.dom.parentNode==o.dom&&(c<e?n=h:l>t?r=h:(l<e||c>t)&&s(h,l)),l=c+h.breakAfter}};return s(i,0),{from:n?n.posAtEnd+n.breakAfter:0,to:r?r.posAtStart:i.length,startDOM:n?n.dom:null,endDOM:r?r.dom:null}}function Zh(i,e){let t,{newSel:n}=e,{state:r}=i,s=r.selection.main,o=i.inputState.lastKeyTime>Date.now()-100?i.inputState.lastKeyCode:-1;if(e.bounds){let{from:l,to:a}=e.bounds,h=s.from,c=null;(o===8||C.android&&e.text.length<a-l)&&(h=s.to,c="end");let f=r.doc.sliceString(l,a,ln),u,d;!s.empty&&s.from>=l&&s.to<=a&&(e.typeOver||f!=e.text)&&f.slice(0,s.from-l)==e.text.slice(0,s.from-l)&&f.slice(s.to-l)==e.text.slice(u=e.text.length-(f.length-(s.to-l)))?t={from:s.from,to:s.to,insert:N.of(e.text.slice(s.from-l,u).split(ln))}:(d=ec(f,e.text,h-l,c))&&(C.chrome&&o==13&&d.toB==d.from+2&&e.text.slice(d.from,d.toB)==ln+ln&&d.toB--,t={from:l+d.from,to:l+d.toA,insert:N.of(e.text.slice(d.from,d.toB).split(ln))})}else n&&(!i.hasFocus&&r.facet(ot)||co(n,s))&&(n=null);if(!t&&!n)return!1;if((C.mac||C.android)&&t&&t.from==t.to&&t.from==s.head-1&&/^\. ?$/.test(t.insert.toString())&&i.contentDOM.getAttribute("autocorrect")=="off"?(n&&t.insert.length==2&&(n=b.single(n.main.anchor-1,n.main.head-1)),t={from:t.from,to:t.to,insert:N.of([t.insert.toString().replace("."," ")])}):r.doc.lineAt(s.from).to<s.to&&i.docView.lineHasWidget(s.to)&&i.inputState.insertingTextAt>Date.now()-50?t={from:s.from,to:s.to,insert:r.toText(i.inputState.insertingText)}:C.chrome&&t&&t.from==t.to&&t.from==s.head&&t.insert.toString()==`
 `&&i.lineWrapping&&(n&&(n=b.single(n.main.anchor-1,n.main.head-1)),t={from:s.from,to:s.to,insert:N.of([" "])}),t)return Ho(i,t,n,o);if(n&&!co(n,s)){let l=!1,a="select";return i.inputState.lastSelectionTime>Date.now()-50&&(i.inputState.lastSelectionOrigin=="select"&&(l=!0),a=i.inputState.lastSelectionOrigin,a=="select.pointer"&&(n=Qh(r.facet(ri).map(h=>h(i)),n))),i.dispatch({selection:n,scrollIntoView:l,userEvent:a}),!0}else return!1}function Ho(i,e,t,n=-1){if(C.ios&&i.inputState.flushIOSKey(e))return!0;let r=i.state.selection.main;if(C.android&&(e.to==r.to&&(e.from==r.from||e.from==r.from-1&&i.state.sliceDoc(e.from,r.from)==" ")&&e.insert.length==1&&e.insert.lines==2&&pn(i.contentDOM,"Enter",13)||(e.from==r.from-1&&e.to==r.to&&e.insert.length==0||n==8&&e.insert.length<e.to-e.from&&e.to>r.head)&&pn(i.contentDOM,"Backspace",8)||e.from==r.from&&e.to==r.to+1&&e.insert.length==0&&pn(i.contentDOM,"Delete",46)))return!0;let s=e.insert.toString();i.inputState.composing>=0&&i.inputState.composing++;let o,l=()=>o||(o=qd(i,e,t));return i.state.facet(Wh).some(a=>a(i,e.from,e.to,s,l))||i.dispatch(l()),!0}function qd(i,e,t){let n,r=i.state,s=r.selection.main,o=-1;if(e.from==e.to&&e.from<s.from||e.from>s.to){let a=e.from<s.from?-1:1,h=a<0?s.from:s.to,c=Jn(r.facet(ri).map(f=>f(i)),h,a);e.from==c&&(o=c)}if(o>-1)n={changes:e,selection:b.cursor(e.from+e.insert.length,-1)};else if(e.from>=s.from&&e.to<=s.to&&e.to-e.from>=(s.to-s.from)/3&&(!t||t.main.empty&&t.main.from==e.from+e.insert.length)&&i.inputState.composing<0){let a=s.from<e.from?r.sliceDoc(s.from,e.from):"",h=s.to>e.to?r.sliceDoc(e.to,s.to):"";n=r.replaceSelection(i.state.toText(a+e.insert.sliceString(0,void 0,i.state.lineBreak)+h))}else{let a=r.changes(e),h=t&&t.main.to<=a.newLength?t.main:void 0;if(r.selection.ranges.length>1&&(i.inputState.composing>=0||i.inputState.compositionPendingChange)&&e.to<=s.to+10&&e.to>=s.to-10){let c=i.state.sliceDoc(e.from,e.to),f,u=t&&Xh(i,t.main.head);if(u){let p=e.insert.length-(e.to-e.from);f={from:u.from,to:u.to-p}}else f=i.state.doc.lineAt(s.head);let d=s.to-e.to;n=r.changeByRange(p=>{if(p.from==s.from&&p.to==s.to)return{changes:a,range:h||p.map(a)};let m=p.to-d,g=m-c.length;if(i.state.sliceDoc(g,m)!=c||m>=f.from&&g<=f.to)return{range:p};let y=r.changes({from:g,to:m,insert:e.insert}),w=p.to-s.to;return{changes:y,range:h?b.range(Math.max(0,h.anchor+w),Math.max(0,h.head+w)):p.map(y)}})}else n={changes:a,selection:h&&r.selection.replaceRange(h)}}let l="input.type";return(i.composing||i.inputState.compositionPendingChange&&i.inputState.compositionEndedAt>Date.now()-50)&&(i.inputState.compositionPendingChange=!1,l+=".compose",i.inputState.compositionFirstChange&&(l+=".start",i.inputState.compositionFirstChange=!1)),r.update(n,{userEvent:l,scrollIntoView:!0})}function ec(i,e,t,n){let r=Math.min(i.length,e.length),s=0;for(;s<r&&i.charCodeAt(s)==e.charCodeAt(s);)s++;if(s==r&&i.length==e.length)return null;let o=i.length,l=e.length;for(;o>0&&l>0&&i.charCodeAt(o-1)==e.charCodeAt(l-1);)o--,l--;if(n=="end"){let a=Math.max(0,s-Math.min(o,l));t-=o+a-s}if(o<s&&i.length<e.length){let a=t<=s&&t>=o?s-t:0;s-=a,l=s+(l-o),o=s}else if(l<s){let a=t<=s&&t>=l?s-t:0;s-=a,o=s+(o-l),l=s}return{from:s,toA:o,toB:l}}function zd(i){let e=[];if(i.root.activeElement!=i.contentDOM)return e;let{anchorNode:t,anchorOffset:n,focusNode:r,focusOffset:s}=i.observer.selectionRange;return t&&(e.push(new fr(t,n)),(r!=t||s!=n)&&e.push(new fr(r,s))),e}function Kd(i,e){if(i.length==0)return null;let t=i[0].pos,n=i.length==2?i[1].pos:t;return t<0||n<0?null:t==n?b.create([b.cursor(n+e,-1)]):b.single(t+e,n+e)}function co(i,e){return e.head==i.main.head&&e.anchor==i.main.anchor}var fo=class{setSelectionOrigin(e){this.lastSelectionOrigin=e,this.lastSelectionTime=Date.now()}constructor(e){this.view=e,this.lastKeyCode=0,this.lastKeyTime=0,this.touchActive=!1,this.lastTouchTime=0,this.lastTouchX=0,this.lastTouchY=0,this.lastFocusTime=0,this.lastScrollTop=0,this.lastScrollLeft=0,this.lastWheelEvent=0,this.pendingIOSKey=void 0,this.lastIOSMomentumScroll=0,this.tabFocusMode=-1,this.lastSelectionOrigin=null,this.lastSelectionTime=0,this.lastContextMenu=0,this.scrollHandlers=[],this.handlers=Object.create(null),this.composing=-1,this.compositionFirstChange=null,this.compositionEndedAt=0,this.compositionPendingKey=!1,this.compositionPendingChange=!1,this.insertingText="",this.insertingTextAt=0,this.mouseSelection=null,this.draggedContent=null,this.androidSelection=-1,this.androidSelectionNeedsFlush=!1,this.contentOffset=null,this.handleEvent=this.handleEvent.bind(this),this.notifiedFocused=e.hasFocus,C.safari&&e.contentDOM.addEventListener("input",()=>null),C.gecko&&op(e.contentDOM.ownerDocument)}handleEvent(e){!Zd(this.view,e)||this.ignoreDuringComposition(e)||e.type=="keydown"&&this.keydown(e)||(this.view.updateState!=0?Promise.resolve().then(()=>this.runHandlers(e.type,e)):this.runHandlers(e.type,e))}runHandlers(e,t){let n=this.handlers[e];if(n){for(let r of n.observers)r(this.view,t);for(let r of n.handlers){if(t.defaultPrevented)break;if(r(this.view,t)){t.preventDefault();break}}}}ensureHandlers(e){let t=Ud(e),n=this.handlers,r=this.view.contentDOM;for(let s in t)if(s!="scroll"){let o=!t[s].handlers.length,l=n[s];l&&o!=!l.handlers.length&&(r.removeEventListener(s,this.handleEvent),l=null),l||r.addEventListener(s,this.handleEvent,{passive:o})}for(let s in n)s!="scroll"&&!t[s]&&r.removeEventListener(s,this.handleEvent);this.handlers=t}keydown(e){if(this.lastKeyCode=e.keyCode,this.lastKeyTime=Date.now(),this.composing>=0&&e.isComposing===!1&&hc(this.view),e.keyCode==9&&this.tabFocusMode>-1&&(!this.tabFocusMode||Date.now()<=this.tabFocusMode))return!0;if(this.tabFocusMode>0&&e.keyCode!=27&&nc.indexOf(e.keyCode)<0&&(this.tabFocusMode=-1),C.android&&C.chrome&&!e.synthetic&&(e.keyCode==13||e.keyCode==8))return this.view.observer.delayAndroidKey(e.key,e.keyCode),!0;if(C.ios&&!e.synthetic&&!e.altKey&&!e.metaKey&&(tc.some(t=>t.keyCode==e.keyCode)&&!e.ctrlKey||Gd.indexOf(e.key)>-1&&e.ctrlKey)){let t={ctrlKey:e.ctrlKey,altKey:e.altKey,metaKey:e.metaKey,shiftKey:e.shiftKey};t.shiftKey&&C.ios&&!/^(off|none)$/.test(this.view.contentDOM.autocapitalize)&&$d(this.view.win)&&(t.shiftKey=!1);let n=this.pendingIOSKey={key:e.key,keyCode:e.keyCode,mods:t};return setTimeout(()=>{this.pendingIOSKey==n&&this.flushIOSKey()},50),!0}return e.keyCode!=229&&this.view.observer.forceFlush(),!1}flushIOSKey(e){let t=this.pendingIOSKey;return!t||this.view.observer.pendingRecords().length||t.key=="Enter"&&e&&e.from<e.to&&/^\S+$/.test(e.insert.toString())?!1:(this.pendingIOSKey=void 0,pn(this.view.contentDOM,t.key,t.keyCode,t.mods))}offsetContentBy(e,t){this.contentOffset?this.contentOffset.offset+=e:this.contentOffset={offset:e,scroller:t,timeout:0},this.view.scrollDOM.style.setProperty("--scroll-offset",-e+"px"),this.scheduleContentOffsetClear()}scheduleContentOffsetClear(){this.contentOffset&&(this.view.win.clearTimeout(this.contentOffset.timeout),this.contentOffset.timeout=this.view.win.setTimeout(()=>this.clearContentOffset(),300))}clearContentOffset(){let e=this.contentOffset;e&&(this.contentOffset=null,this.view.win.clearTimeout(e.timeout),this.view.scrollDOM.style.removeProperty("--scroll-offset"),e.scroller?e.scroller.scrollTop+=e.offset:this.view.win.scrollBy(0,e.offset))}ignoreDuringComposition(e){return!/^key/.test(e.type)||e.synthetic?!1:this.composing>0?!0:C.safari&&!C.ios&&this.compositionPendingKey&&Date.now()-this.compositionEndedAt<100?(this.compositionPendingKey=!1,!0):!1}startMouseSelection(e){this.mouseSelection&&this.mouseSelection.destroy(),this.mouseSelection=e}update(e){this.view.observer.update(e),this.mouseSelection&&this.mouseSelection.update(e),this.draggedContent&&e.docChanged&&(this.draggedContent=this.draggedContent.map(e.changes)),e.transactions.length&&(this.lastKeyCode=this.lastSelectionTime=0)}destroy(){this.mouseSelection&&this.mouseSelection.destroy(),this.contentOffset&&this.view.win.clearTimeout(this.contentOffset.timeout)}scheduleAndroidSelectionEnd(){this.view.win.clearTimeout(this.androidSelection),this.androidSelection=this.view.win.setTimeout(()=>this.endAndroidSelection(),1e3)}endAndroidSelection(){this.androidSelection>-1&&(this.view.win.clearTimeout(this.androidSelection),this.androidSelection=-1,this.androidSelectionNeedsFlush&&(this.androidSelectionNeedsFlush=!1,this.view.docView.updateSelection(!0)))}};function $d(i){return i.visualViewport?i.visualViewport.height*i.visualViewport.scale/i.document.documentElement.clientHeight<.85:!1}function Xa(i,e){return(t,n)=>{try{return e.call(i,n,t)}catch(r){ye(t.state,r)}}}function Ud(i){let e=Object.create(null);function t(n){return e[n]||(e[n]={observers:[],handlers:[]})}for(let n of i){let r=n.spec,s=r&&r.plugin.domEventHandlers,o=r&&r.plugin.domEventObservers;if(s)for(let l in s){let a=s[l];a&&t(l).handlers.push(Xa(n.value,a))}if(o)for(let l in o){let a=o[l];a&&t(l).observers.push(Xa(n.value,a))}}for(let n in je)t(n).handlers.push(je[n]);for(let n in de)t(n).observers.push(de[n]);return e}var tc=[{key:"Backspace",keyCode:8,inputType:"deleteContentBackward"},{key:"Enter",keyCode:13,inputType:"insertParagraph"},{key:"Enter",keyCode:13,inputType:"insertLineBreak"},{key:"Delete",keyCode:46,inputType:"deleteContentForward"}],Gd="dthko",nc=[16,17,18,20,91,92,224,225],Gi=6;function Ji(i){return Math.max(0,i)*.7+8}function Jd(i,e){return Math.max(Math.abs(i.clientX-e.clientX),Math.abs(i.clientY-e.clientY))}var uo=class{constructor(e,t,n,r){this.view=e,this.startEvent=t,this.style=n,this.mustSelect=r,this.scrollSpeed={x:0,y:0},this.scrolling=-1,this.lastEvent=t,this.scrollParents=Sh(e.contentDOM),this.atoms=e.state.facet(ri).map(o=>o(e));let s=e.contentDOM.ownerDocument;s.addEventListener("mousemove",this.move=this.move.bind(this)),s.addEventListener("mouseup",this.up=this.up.bind(this)),this.extend=t.shiftKey,this.multiple=e.state.facet(j.allowMultipleSelections)&&Yd(e,t),this.dragging=Qd(e,t)&&sc(t)==1?null:!1}start(e){this.dragging===!1&&this.select(e)}move(e){if(e.buttons==0)return this.destroy();if(this.dragging||this.dragging==null&&Jd(this.startEvent,e)<10)return;this.select(this.lastEvent=e);let t=0,n=0,r=0,s=0,o=this.view.win.innerWidth,l=this.view.win.innerHeight;this.scrollParents.x&&({left:r,right:o}=this.scrollParents.x.getBoundingClientRect()),this.scrollParents.y&&({top:s,bottom:l}=this.scrollParents.y.getBoundingClientRect());let a=Ro({left:r,right:o,top:s,bottom:l},jo(this.view));e.clientX<=a.left+Gi?t=-Ji(a.left-e.clientX):e.clientX>=a.right-Gi&&(t=Ji(e.clientX-a.right)),e.clientY<=a.top+Gi?n=-Ji(a.top-e.clientY):e.clientY>=a.bottom-Gi&&(n=Ji(e.clientY-a.bottom)),this.setScrollSpeed(t,n)}up(e){this.dragging==null&&this.select(this.lastEvent),this.dragging||e.preventDefault(),this.destroy()}destroy(){this.setScrollSpeed(0,0);let e=this.view.contentDOM.ownerDocument;e.removeEventListener("mousemove",this.move),e.removeEventListener("mouseup",this.up),this.view.inputState.mouseSelection=this.view.inputState.draggedContent=null}setScrollSpeed(e,t){this.scrollSpeed={x:e,y:t},e||t?this.scrolling<0&&(this.scrolling=setInterval(()=>this.scroll(),50)):this.scrolling>-1&&(clearInterval(this.scrolling),this.scrolling=-1)}scroll(){let{x:e,y:t}=this.scrollSpeed;e&&this.scrollParents.x&&(this.scrollParents.x.scrollLeft+=e,e=0),t&&this.scrollParents.y&&(this.scrollParents.y.scrollTop+=t,t=0),(e||t)&&this.view.win.scrollBy(e,t),this.dragging===!1&&this.select(this.lastEvent)}select(e){let{view:t}=this,n=Qh(this.atoms,this.style.get(e,this.extend,this.multiple));(this.mustSelect||!n.eq(t.state.selection,this.dragging===!1))&&this.view.dispatch({selection:n,userEvent:"select.pointer"}),this.mustSelect=!1}update(e){e.transactions.some(t=>t.isUserEvent("input.type"))?this.destroy():this.style.update(e)&&setTimeout(()=>this.select(this.lastEvent),20)}};function Yd(i,e){let t=i.state.facet(Ph);return t.length?t[0](e):C.mac?e.metaKey:e.ctrlKey}function Xd(i,e){let t=i.state.facet(Nh);return t.length?t[0](e):C.mac?!e.altKey:!e.ctrlKey}function Qd(i,e){let{main:t}=i.state.selection;if(t.empty)return!1;let n=ti(i.root);if(!n||n.rangeCount==0)return!0;let r=n.getRangeAt(0).getClientRects();for(let s=0;s<r.length;s++){let o=r[s];if(o.left<=e.clientX&&o.right>=e.clientX&&o.top<=e.clientY&&o.bottom>=e.clientY)return!0}return!1}function Zd(i,e){if(!e.bubbles)return!0;if(e.defaultPrevented)return!1;for(let t=e.target,n;t!=i.contentDOM;t=t.parentNode)if(!t||t.nodeType==11||(n=J.get(t))&&n.isWidget()&&!n.isHidden&&n.widget.ignoreEvent(e))return!1;return!0}var je=Object.create(null),de=Object.create(null),ic=C.ie&&C.ie_version<15||C.ios&&C.webkit_version<604;function ep(i){let e=i.dom.parentNode;if(!e)return;let t=e.appendChild(document.createElement("textarea"));t.style.cssText="position: fixed; left: -10000px; top: 10px",t.focus(),setTimeout(()=>{i.focus(),t.remove(),rc(i,t.value)},50)}function kr(i,e,t){for(let n of i.facet(e))t=n(t,i);return t}function rc(i,e){e=kr(i.state,No,e);let{state:t}=i,n,r=1,s=t.toText(e),o=s.lines==t.selection.ranges.length;if(po!=null&&t.selection.ranges.every(a=>a.empty)&&po==s.toString()){let a=-1;n=t.changeByRange(h=>{let c=t.doc.lineAt(h.from);if(c.from==a)return{range:h};a=c.from;let f=t.toText((o?s.line(r++).text:e)+t.lineBreak);return{changes:{from:c.from,insert:f},range:b.cursor(h.from+f.length,-1)}})}else o?n=t.changeByRange(a=>{let h=s.line(r++);return{changes:{from:a.from,to:a.to,insert:h.text},range:b.cursor(a.from+h.length,-1)}}):n=t.replaceSelection(s);i.dispatch(n,{userEvent:"input.paste",scrollIntoView:!0})}de.scroll=i=>{let e=i.inputState;e.lastScrollTop=i.scrollDOM.scrollTop,e.lastScrollLeft=i.scrollDOM.scrollLeft,C.ios&&(e.touchActive||(e.lastIOSMomentumScroll=Date.now()),i.inputState.scheduleContentOffsetClear())};de.wheel=de.mousewheel=i=>{i.inputState.lastWheelEvent=Date.now()};je.keydown=(i,e)=>(i.inputState.setSelectionOrigin("select"),e.keyCode==27&&i.inputState.tabFocusMode!=0&&(i.inputState.tabFocusMode=Date.now()+2e3),!1);de.touchstart=(i,e)=>{let t=i.inputState,n=e.targetTouches[0];t.touchActive=!0,t.lastTouchTime=Date.now(),n&&(t.lastTouchX=n.clientX,t.lastTouchY=n.clientY),t.setSelectionOrigin("select.pointer")};de.touchmove=i=>{i.inputState.setSelectionOrigin("select.pointer")};de.touchend=de.touchcancel=(i,e)=>{i.inputState.touchActive=!1};je.mousedown=(i,e)=>{if(i.observer.flush(),i.inputState.lastTouchTime>Date.now()-2e3)return!1;let t=null;for(let r of i.state.facet(_h))if(t=r(i,e),t)break;!t&&e.button==0&&(t=np(i,e));let{hasFocus:n}=i;if(t){i.inputState.startMouseSelection(new uo(i,e,t,!n)),n||i.observer.ignore(()=>{Mh(i.contentDOM);let s=i.root.activeElement;s&&!s.contains(i.contentDOM)&&s.blur()});let r=i.inputState.mouseSelection;if(r)return r.start(e),r.dragging===!1}else!n&&e.button==2&&!i.state.selection.main.empty&&i.focus(),i.inputState.setSelectionOrigin("select.pointer");return!1};function Qa(i,e,t,n){if(n==1)return b.cursor(e,t);if(n==2)return Pd(i.state,e,t);{let r=i.docView.lineAt(e,t),s=i.state.doc.lineAt(r?r.posAtEnd:e),o=r?r.posAtStart:s.from,l=r?r.posAtEnd:s.to;return l<i.state.doc.length&&l==s.to&&l++,b.undirectionalRange(o,l)}}var tp=C.ie&&C.ie_version<=11,Za=null,eh=0,th=0;function sc(i){if(!tp)return i.detail;let e=Za,t=th;return Za=i,th=Date.now(),eh=!e||t>Date.now()-400&&Math.abs(e.clientX-i.clientX)<2&&Math.abs(e.clientY-i.clientY)<2?(eh+1)%3:1}function np(i,e){let t=i.posAndSideAtCoords({x:e.clientX,y:e.clientY},!1),n=sc(e),r=i.state.selection;return{update(s){s.docChanged&&(t.pos=s.changes.mapPos(t.pos),r=r.map(s.changes))},get(s,o,l){let a=i.posAndSideAtCoords({x:s.clientX,y:s.clientY},!1),h,c=Qa(i,a.pos,a.assoc,n);if(t.pos!=a.pos&&!o){let f=Qa(i,t.pos,t.assoc,n),u=Math.min(f.from,c.from),d=Math.max(f.to,c.to);c=u<c.from?b.range(u,d,c.assoc):b.range(d,u,c.assoc)}return o?r.replaceRange(r.main.extend(c.from,c.to,c.assoc)):l&&n==1&&r.ranges.length>1&&(h=ip(r,a.pos))?h:l?r.addRange(c):b.create([c])}}}function ip(i,e){for(let t=0;t<i.ranges.length;t++){let{from:n,to:r}=i.ranges[t];if(n<=e&&r>=e)return b.create(i.ranges.slice(0,t).concat(i.ranges.slice(t+1)),i.mainIndex==t?0:i.mainIndex-(i.mainIndex>t?1:0))}return null}je.dragstart=(i,e)=>{let{selection:{main:t}}=i.state;if(e.target.draggable){let r=i.docView.tile.nearest(e.target);if(r&&r.isWidget()){let s=r.posAtStart,o=s+r.length;(s>=t.to||o<=t.from)&&(t=b.undirectionalRange(s,o))}}let{inputState:n}=i;return n.mouseSelection&&(n.mouseSelection.dragging=!0),n.draggedContent=t,e.dataTransfer&&(e.dataTransfer.setData("Text",kr(i.state,_o,i.state.sliceDoc(t.from,t.to))),e.dataTransfer.effectAllowed="copyMove"),!1};je.dragend=i=>(i.inputState.draggedContent=null,!1);function nh(i,e,t,n){if(t=kr(i.state,No,t),!t)return;let r=i.posAtCoords({x:e.clientX,y:e.clientY},!1),{draggedContent:s}=i.inputState,o=n&&s&&Xd(i,e)?{from:s.from,to:s.to}:null,l={from:r,insert:t},a=i.state.changes(o?[o,l]:l);i.focus(),i.dispatch({changes:a,selection:{anchor:a.mapPos(r,-1),head:a.mapPos(r,1)},userEvent:o?"move.drop":"input.drop"}),i.inputState.draggedContent=null}je.drop=(i,e)=>{if(!e.dataTransfer)return!1;if(i.state.readOnly)return!0;let t=e.dataTransfer.files;if(t&&t.length){let n=Array(t.length),r=0,s=()=>{++r==t.length&&nh(i,e,n.filter(o=>o!=null).join(i.state.lineBreak),!1)};for(let o=0;o<t.length;o++){let l=new FileReader;l.onerror=s,l.onload=()=>{/[\x00-\x08\x0e-\x1f]{2}/.test(l.result)||(n[o]=l.result),s()},l.readAsText(t[o])}return!0}else{let n=e.dataTransfer.getData("Text");if(n)return nh(i,e,n,!0),!0}return!1};je.paste=(i,e)=>{if(i.state.readOnly)return!0;i.observer.flush();let t=ic?null:e.clipboardData;return t?(rc(i,t.getData("text/plain")||t.getData("text/uri-list")),!0):(ep(i),!1)};function rp(i,e){let t=i.dom.parentNode;if(!t)return;let n=t.appendChild(document.createElement("textarea"));n.style.cssText="position: fixed; left: -10000px; top: 10px",n.value=e,n.focus(),n.selectionEnd=e.length,n.selectionStart=0,setTimeout(()=>{n.remove(),i.focus()},50)}function sp(i){let e=[],t=[],n=!1;for(let r of i.selection.ranges)r.empty||(e.push(i.sliceDoc(r.from,r.to)),t.push(r));if(!e.length){let r=-1;for(let{from:s}of i.selection.ranges){let o=i.doc.lineAt(s);o.number>r&&(e.push(o.text),t.push({from:o.from,to:Math.min(i.doc.length,o.to+1)})),r=o.number}n=!0}return{text:kr(i,_o,e.join(i.lineBreak)),ranges:t,linewise:n}}var po=null;je.copy=je.cut=(i,e)=>{if(!Kn(i.contentDOM,i.observer.selectionRange))return!1;let{text:t,ranges:n,linewise:r}=sp(i.state);if(!t&&!r)return!1;po=r?t:null,e.type=="cut"&&!i.state.readOnly&&i.dispatch({changes:n,scrollIntoView:!0,userEvent:"delete.cut"});let s=ic?null:e.clipboardData;return s?(s.clearData(),s.setData("text/plain",t),!0):(rp(i,t),!1)};var oc=xe.define();function lc(i,e){let t=[];for(let n of i.facet(jh)){let r=n(i,e);r&&t.push(r)}return t.length?i.update({effects:t,annotations:oc.of(!0)}):null}function ac(i){setTimeout(()=>{let e=i.hasFocus;if(e!=i.inputState.notifiedFocused){let t=lc(i.state,e);t?i.dispatch(t):i.update([])}},10)}de.focus=i=>{i.inputState.lastFocusTime=Date.now(),!i.scrollDOM.scrollTop&&(i.inputState.lastScrollTop||i.inputState.lastScrollLeft)&&(i.scrollDOM.scrollTop=i.inputState.lastScrollTop,i.scrollDOM.scrollLeft=i.inputState.lastScrollLeft),ac(i)};de.blur=i=>{i.observer.clearSelectionRange(),ac(i)};de.compositionstart=de.compositionupdate=(i,e)=>{if(!i.observer.editContext&&(i.inputState.compositionFirstChange==null&&(i.inputState.compositionFirstChange=!0),i.inputState.composing<0)){let{main:t}=i.state.selection;!t.empty&&i.lineBlockAt(t.from).from!=i.lineBlockAt(t.to).from&&!i.state.readOnly&&i.dispatch({changes:i.state.selection.ranges.filter(n=>!n.empty).map(n=>({from:n.from,to:n.to})),userEvent:"input"}),i.inputState.composing=0}};var hc=de.compositionend=i=>{i.observer.editContext||(i.inputState.composing=-1,i.inputState.compositionEndedAt=Date.now(),i.inputState.compositionPendingKey=!0,i.inputState.compositionPendingChange=i.observer.pendingRecords().length>0,i.inputState.compositionFirstChange=null,C.chrome&&C.android?i.observer.flushSoon():i.inputState.compositionPendingChange?Promise.resolve().then(()=>i.observer.flush()):setTimeout(()=>{i.inputState.composing<0&&i.docView.hasComposition&&i.update([])},50))};de.contextmenu=i=>{i.inputState.endAndroidSelection(),i.inputState.lastContextMenu=Date.now()};je.beforeinput=(i,e)=>{var t,n;if(i.inputState.composing>=0&&e.isComposing===!1&&hc(i),(e.inputType=="insertText"||e.inputType=="insertCompositionText")&&(i.inputState.insertingText=e.data,i.inputState.insertingTextAt=Date.now()),e.inputType=="insertReplacementText"&&i.observer.editContext){let s=(t=e.dataTransfer)===null||t===void 0?void 0:t.getData("text/plain"),o=e.getTargetRanges();if(s&&o.length){let l=o[0],a=i.posAtDOM(l.startContainer,l.startOffset),h=i.posAtDOM(l.endContainer,l.endOffset);return Ho(i,{from:a,to:h,insert:i.state.toText(s)},null),!0}}let r;if(C.chrome&&C.android&&(r=tc.find(s=>s.inputType==e.inputType))&&(i.observer.delayAndroidKey(r.key,r.keyCode),r.key=="Backspace"||r.key=="Delete")){let s=((n=window.visualViewport)===null||n===void 0?void 0:n.height)||0;setTimeout(()=>{var o;(((o=window.visualViewport)===null||o===void 0?void 0:o.height)||0)>s+10&&i.hasFocus&&(i.contentDOM.blur(),i.focus())},100)}return C.ios&&e.inputType=="deleteContentForward"&&i.observer.flushSoon(),C.safari&&e.inputType=="insertText"&&i.inputState.composing>=0&&setTimeout(()=>de.compositionend(i,e),20),!1};var ih=new Set;function op(i){ih.has(i)||(ih.add(i),i.addEventListener("copy",()=>{}),i.addEventListener("cut",()=>{}))}var rh=["pre-wrap","normal","pre-line","break-spaces"],wn=!1;function sh(){wn=!1}var mo=class{constructor(e){this.lineWrapping=e,this.doc=N.empty,this.heightSamples={},this.lineHeight=14,this.charWidth=7,this.textHeight=14,this.lineLength=30}heightForGap(e,t){let n=this.doc.lineAt(t).number-this.doc.lineAt(e).number+1;return this.lineWrapping&&(n+=Math.max(0,Math.ceil((t-e-n*this.lineLength*.5)/this.lineLength))),this.lineHeight*n}heightForLine(e){return this.lineWrapping?(1+Math.max(0,Math.ceil((e-this.lineLength)/Math.max(1,this.lineLength-5))))*this.lineHeight:this.lineHeight}setDoc(e){return this.doc=e,this}mustRefreshForWrapping(e){return rh.indexOf(e)>-1!=this.lineWrapping}mustRefreshForHeights(e){let t=!1;for(let n=0;n<e.length;n++){let r=e[n];r<0?n++:this.heightSamples[Math.floor(r*10)]||(t=!0,this.heightSamples[Math.floor(r*10)]=!0)}return t}refresh(e,t,n,r,s,o){let l=rh.indexOf(e)>-1,a=Math.abs(t-this.lineHeight)>.3||this.lineWrapping!=l;if(this.lineWrapping=l,this.lineHeight=t,this.charWidth=n,this.textHeight=r,this.lineLength=s,a){this.heightSamples={};for(let h=0;h<o.length;h++){let c=o[h];c<0?h++:this.heightSamples[Math.floor(c*10)]=!0}}return a}},go=class{constructor(e,t){this.from=e,this.heights=t,this.index=0}get more(){return this.index<this.heights.length}},Fe=class i{constructor(e,t,n,r,s){this.from=e,this.length=t,this.top=n,this.height=r,this._content=s}get type(){return typeof this._content=="number"?ve.Text:Array.isArray(this._content)?this._content:this._content.type}get to(){return this.from+this.length}get bottom(){return this.top+this.height}get widget(){return this._content instanceof _t?this._content.widget:null}get widgetLineBreaks(){return typeof this._content=="number"?this._content:0}join(e){let t=(Array.isArray(this._content)?this._content:[this]).concat(Array.isArray(e._content)?e._content:[e]);return new i(this.from,this.length+e.length,this.top,this.height+e.height,t)}},z=(function(i){return i[i.ByPos=0]="ByPos",i[i.ByHeight=1]="ByHeight",i[i.ByPosNoHeight=2]="ByPosNoHeight",i})(z||(z={})),tr=.001,Me=class i{constructor(e,t,n=2){this.length=e,this.height=t,this.flags=n}get outdated(){return(this.flags&2)>0}set outdated(e){this.flags=(e?2:0)|this.flags&-3}setHeight(e){this.height!=e&&(Math.abs(this.height-e)>tr&&(wn=!0),this.height=e)}replace(e,t,n){return i.of(n)}decomposeLeft(e,t){t.push(this)}decomposeRight(e,t){t.push(this)}applyChanges(e,t,n,r){let s=this,o=n.doc;for(let l=r.length-1;l>=0;l--){let{fromA:a,toA:h,fromB:c,toB:f}=r[l],u=s.lineAt(a,z.ByPosNoHeight,n.setDoc(t),0,0),d=u.to>=h?u:s.lineAt(h,z.ByPosNoHeight,n,0,0);for(f+=d.to-h,h=d.to;l>0&&u.from<=r[l-1].toA;)a=r[l-1].fromA,c=r[l-1].fromB,l--,a<u.from&&(u=s.lineAt(a,z.ByPosNoHeight,n,0,0));c+=u.from-a,a=u.from;let p=bo.build(n.setDoc(o),e,c,f);s=ur(s,s.replace(a,h,p))}return s.updateHeight(n,0)}static empty(){return new Be(0,0,0)}static of(e){if(e.length==1)return e[0];let t=0,n=e.length,r=0,s=0;for(;;)if(t==n)if(r>s*2){let l=e[t-1];l.break?e.splice(--t,1,l.left,null,l.right):e.splice(--t,1,l.left,l.right),n+=1+l.break,r-=l.size}else if(s>r*2){let l=e[n];l.break?e.splice(n,1,l.left,null,l.right):e.splice(n,1,l.left,l.right),n+=2+l.break,s-=l.size}else break;else if(r<s){let l=e[t++];l&&(r+=l.size)}else{let l=e[--n];l&&(s+=l.size)}let o=!1;return e[t-1]==null?(o=!0,t--):e[t]==null&&(o=!0,n++),new yo(i.of(e.slice(0,t)),o,i.of(e.slice(n)))}};function ur(i,e){return i==e?i:(i.constructor!=e.constructor&&(wn=!0),e)}Me.prototype.size=1;var lp=P.replace({}),dr=class extends Me{constructor(e,t,n){super(e,t),this.deco=n,this.spaceAbove=0}mainBlock(e,t){return new Fe(t,this.length,e+this.spaceAbove,this.height-this.spaceAbove,this.deco||0)}blockAt(e,t,n,r){return this.spaceAbove&&e<n+this.spaceAbove?new Fe(r,0,n,this.spaceAbove,lp):this.mainBlock(n,r)}lineAt(e,t,n,r,s){let o=this.mainBlock(r,s);return this.spaceAbove?this.blockAt(0,n,r,s).join(o):o}forEachLine(e,t,n,r,s,o){e<=s+this.length&&t>=s&&o(this.lineAt(0,z.ByPos,n,r,s))}setMeasuredHeight(e){let t=e.heights[e.index++];t<0?(this.spaceAbove=-t,t=e.heights[e.index++]):this.spaceAbove=0,this.setHeight(t)}updateHeight(e,t=0,n=!1,r){return r&&r.from<=t&&r.more&&this.setMeasuredHeight(r),this.outdated=!1,this}toString(){return`block(${this.length})`}},Be=class i extends dr{constructor(e,t,n){super(e,t,null),this.collapsed=0,this.widgetHeight=0,this.breaks=0,this.spaceAbove=n}mainBlock(e,t){return new Fe(t,this.length,e+this.spaceAbove,this.height-this.spaceAbove,this.breaks)}replace(e,t,n){let r=n[0];return n.length==1&&(r instanceof i||r instanceof mt&&r.flags&4)&&Math.abs(this.length-r.length)<10?(r instanceof mt?r=new i(r.length,this.height,this.spaceAbove):r.height=this.height,this.outdated||(r.outdated=!1),r):Me.of(n)}updateHeight(e,t=0,n=!1,r){return r&&r.from<=t&&r.more?this.setMeasuredHeight(r):(n||this.outdated)&&(this.spaceAbove=0,this.setHeight(Math.max(this.widgetHeight,e.heightForLine(this.length-this.collapsed))+this.breaks*e.lineHeight)),this.outdated=!1,this}toString(){return`line(${this.length}${this.collapsed?-this.collapsed:""}${this.widgetHeight?":"+this.widgetHeight:""})`}},mt=class i extends Me{constructor(e){super(e,0)}heightMetrics(e,t){let n=e.doc.lineAt(t).number,r=e.doc.lineAt(t+this.length).number,s=r-n+1,o,l=0;if(e.lineWrapping){let a=Math.min(this.height,e.lineHeight*s);o=a/s,this.length>s+1&&(l=(this.height-a)/(this.length-s-1))}else o=this.height/s;return{firstLine:n,lastLine:r,perLine:o,perChar:l}}blockAt(e,t,n,r){let{firstLine:s,lastLine:o,perLine:l,perChar:a}=this.heightMetrics(t,r);if(t.lineWrapping){let h=r+(e<t.lineHeight?0:Math.round(Math.max(0,Math.min(1,(e-n)/this.height))*this.length)),c=t.doc.lineAt(h),f=l+c.length*a,u=Math.max(n,e-f/2);return new Fe(c.from,c.length,u,f,0)}else{let h=Math.max(0,Math.min(o-s,Math.floor((e-n)/l))),{from:c,length:f}=t.doc.line(s+h);return new Fe(c,f,n+l*h,l,0)}}lineAt(e,t,n,r,s){if(t==z.ByHeight)return this.blockAt(e,n,r,s);if(t==z.ByPosNoHeight){let{from:d,to:p}=n.doc.lineAt(e);return new Fe(d,p-d,0,0,0)}let{firstLine:o,perLine:l,perChar:a}=this.heightMetrics(n,s),h=n.doc.lineAt(e),c=l+h.length*a,f=h.number-o,u=r+l*f+a*(h.from-s-f);return new Fe(h.from,h.length,Math.max(r,Math.min(u,r+this.height-c)),c,0)}forEachLine(e,t,n,r,s,o){e=Math.max(e,s),t=Math.min(t,s+this.length);let{firstLine:l,perLine:a,perChar:h}=this.heightMetrics(n,s);for(let c=e,f=r;c<=t;){let u=n.doc.lineAt(c);if(c==e){let p=u.number-l;f+=a*p+h*(e-s-p)}let d=a+h*u.length;o(new Fe(u.from,u.length,f,d,0)),f+=d,c=u.to+1}}replace(e,t,n){let r=this.length-t;if(r>0){let s=n[n.length-1];s instanceof i?n[n.length-1]=new i(s.length+r):n.push(null,new i(r-1))}if(e>0){let s=n[0];s instanceof i?n[0]=new i(e+s.length):n.unshift(new i(e-1),null)}return Me.of(n)}decomposeLeft(e,t){t.push(new i(e-1),null)}decomposeRight(e,t){t.push(null,new i(this.length-e-1))}updateHeight(e,t=0,n=!1,r){let s=t+this.length;if(r&&r.from<=t+this.length&&r.more){let o=[],l=Math.max(t,r.from),a=-1;for(r.from>t&&o.push(new i(r.from-t-1).updateHeight(e,t));l<=s&&r.more;){let c=e.doc.lineAt(l).length;o.length&&o.push(null);let f=r.heights[r.index++],u=0;f<0&&(u=-f,f=r.heights[r.index++]),a==-1?a=f:Math.abs(f-a)>=tr&&(a=-2);let d=new Be(c,f,u);d.outdated=!1,o.push(d),l+=c+1}l<=s&&o.push(null,new i(s-l).updateHeight(e,l));let h=Me.of(o);return(a<0||Math.abs(h.height-this.height)>=tr||Math.abs(a-this.heightMetrics(e,t).perLine)>=tr)&&(wn=!0),ur(this,h)}else(n||this.outdated)&&(this.setHeight(e.heightForGap(t,t+this.length)),this.outdated=!1);return this}toString(){return`gap(${this.length})`}},yo=class extends Me{constructor(e,t,n){super(e.length+(t?1:0)+n.length,e.height+n.height,(t?1:0)|(e.outdated||n.outdated?2:0)),this.left=e,this.right=n,this.size=e.size+n.size}get break(){return this.flags&1}blockAt(e,t,n,r){let s=n+this.left.height;return e<s?this.left.blockAt(e,t,n,r):this.right.blockAt(e,t,s,r+this.left.length+this.break)}lineAt(e,t,n,r,s){let o=r+this.left.height,l=s+this.left.length+this.break,a=t==z.ByHeight?e<o:e<l,h=a?this.left.lineAt(e,t,n,r,s):this.right.lineAt(e,t,n,o,l);if(this.break||(a?h.to<l:h.from>l))return h;let c=t==z.ByPosNoHeight?z.ByPosNoHeight:z.ByPos;return a?h.join(this.right.lineAt(l,c,n,o,l)):this.left.lineAt(l,c,n,r,s).join(h)}forEachLine(e,t,n,r,s,o){let l=r+this.left.height,a=s+this.left.length+this.break;if(this.break)e<a&&this.left.forEachLine(e,t,n,r,s,o),t>=a&&this.right.forEachLine(e,t,n,l,a,o);else{let h=this.lineAt(a,z.ByPos,n,r,s);e<h.from&&this.left.forEachLine(e,Math.min(t,h.from-1),n,r,s,o),h.to>=e&&h.from<=t&&o(h),t>h.to&&this.right.forEachLine(Math.max(e,h.to+1),t,n,l,a,o)}}replace(e,t,n){let r=this.left.length+this.break;if(t<r)return this.balanced(this.left.replace(e,t,n),this.right);if(e>this.left.length)return this.balanced(this.left,this.right.replace(e-r,t-r,n));let s=[];e>0&&this.decomposeLeft(e,s);let o=s.length;for(let l of n)s.push(l);if(e>0&&oh(s,o-1),t<this.length){let l=s.length;this.decomposeRight(t,s),oh(s,l)}return Me.of(s)}decomposeLeft(e,t){let n=this.left.length;if(e<=n)return this.left.decomposeLeft(e,t);t.push(this.left),this.break&&(n++,e>=n&&t.push(null)),e>n&&this.right.decomposeLeft(e-n,t)}decomposeRight(e,t){let n=this.left.length,r=n+this.break;if(e>=r)return this.right.decomposeRight(e-r,t);e<n&&this.left.decomposeRight(e,t),this.break&&e<r&&t.push(null),t.push(this.right)}balanced(e,t){return e.size>2*t.size||t.size>2*e.size?Me.of(this.break?[e,null,t]:[e,t]):(this.left=ur(this.left,e),this.right=ur(this.right,t),this.setHeight(e.height+t.height),this.outdated=e.outdated||t.outdated,this.size=e.size+t.size,this.length=e.length+this.break+t.length,this)}updateHeight(e,t=0,n=!1,r){let{left:s,right:o}=this,l=t+s.length+this.break,a=null;return r&&r.from<=t+s.length&&r.more?a=s=s.updateHeight(e,t,n,r):s.updateHeight(e,t,n),r&&r.from<=l+o.length&&r.more?a=o=o.updateHeight(e,l,n,r):o.updateHeight(e,l,n),a?this.balanced(s,o):(this.height=this.left.height+this.right.height,this.outdated=!1,this)}toString(){return this.left+(this.break?" ":"-")+this.right}};function oh(i,e){let t,n;i[e]==null&&(t=i[e-1])instanceof mt&&(n=i[e+1])instanceof mt&&i.splice(e-1,3,new mt(t.length+1+n.length))}var ap=5,bo=class i{constructor(e,t){this.pos=e,this.oracle=t,this.nodes=[],this.lineStart=-1,this.lineEnd=-1,this.covering=null,this.writtenTo=e}get isCovered(){return this.covering&&this.nodes[this.nodes.length-1]==this.covering}span(e,t){if(this.lineStart>-1){let n=Math.min(t,this.lineEnd),r=this.nodes[this.nodes.length-1];r instanceof Be?r.length+=n-this.pos:(n>this.pos||!this.isCovered)&&this.nodes.push(new Be(n-this.pos,-1,0)),this.writtenTo=n,t>n&&(this.nodes.push(null),this.writtenTo++,this.lineStart=-1)}this.pos=t}point(e,t,n){if(e<t||n.heightRelevant){let r=n.widget?n.widget.estimatedHeight:0,s=n.widget?n.widget.lineBreaks:0;r<0&&(r=this.oracle.lineHeight);let o=t-e;n.block?this.addBlock(new dr(o,r,n)):(o||s||r>=ap)&&this.addLineDeco(r,s,o)}else t>e&&this.span(e,t);this.lineEnd>-1&&this.lineEnd<this.pos&&(this.lineEnd=this.oracle.doc.lineAt(this.pos).to)}enterLine(){if(this.lineStart>-1)return;let{from:e,to:t}=this.oracle.doc.lineAt(this.pos);this.lineStart=e,this.lineEnd=t,this.writtenTo<e&&((this.writtenTo<e-1||this.nodes[this.nodes.length-1]==null)&&this.nodes.push(this.blankContent(this.writtenTo,e-1)),this.nodes.push(null)),this.pos>e&&this.nodes.push(new Be(this.pos-e,-1,0)),this.writtenTo=this.pos}blankContent(e,t){let n=new mt(t-e);return this.oracle.doc.lineAt(e).to==t&&(n.flags|=4),n}ensureLine(){this.enterLine();let e=this.nodes.length?this.nodes[this.nodes.length-1]:null;if(e instanceof Be)return e;let t=new Be(0,-1,0);return this.nodes.push(t),t}addBlock(e){this.enterLine();let t=e.deco;t&&t.startSide>0&&!this.isCovered&&this.ensureLine(),this.nodes.push(e),this.writtenTo=this.pos=this.pos+e.length,t&&t.endSide>0&&(this.covering=e)}addLineDeco(e,t,n){let r=this.ensureLine();r.length+=n,r.collapsed+=n,r.widgetHeight=Math.max(r.widgetHeight,e),r.breaks+=t,this.writtenTo=this.pos=this.pos+n}finish(e){let t=this.nodes.length==0?null:this.nodes[this.nodes.length-1];this.lineStart>-1&&!(t instanceof Be)&&!this.isCovered?this.nodes.push(new Be(0,-1,0)):(this.writtenTo<this.pos||t==null)&&this.nodes.push(this.blankContent(this.writtenTo,this.pos));let n=e;for(let r of this.nodes)r instanceof Be&&r.updateHeight(this.oracle,n),n+=r?r.length:1;return this.nodes}static build(e,t,n,r){let s=new i(n,e);return F.spans(t,n,r,s,0),s.finish(n)}};function hp(i,e,t){let n=new xo;return F.compare(i,e,t,n,0),n.changes}var xo=class{constructor(){this.changes=[]}compareRange(){}comparePoint(e,t,n,r){(e<t||n&&n.heightRelevant||r&&r.heightRelevant)&&un(e,t,this.changes,5)}};function cp(i,e){let t=i.getBoundingClientRect(),n=i.ownerDocument,r=n.defaultView||window,s=Math.max(0,t.left),o=Math.min(r.innerWidth,t.right),l=Math.max(0,t.top),a=Math.min(r.innerHeight,t.bottom);for(let h=i.parentNode;h&&h!=n.body;)if(se(h)){let c=window.getComputedStyle(h);if((h.scrollHeight>h.clientHeight||h.scrollWidth>h.clientWidth)&&c.overflow!="visible"){let f=h.getBoundingClientRect();s=Math.max(s,f.left),o=Math.min(o,f.right),l=Math.max(l,f.top),a=Math.min(h==i.parentNode?r.innerHeight:a,f.bottom)}h=c.position=="absolute"||c.position=="fixed"?h.offsetParent:h.parentNode}else if(h.nodeType==11)h=h.host;else break;return{left:s-t.left,right:Math.max(s,o)-t.left,top:l-(t.top+e),bottom:Math.max(l,a)-(t.top+e)}}function fp(i){let e=i.getBoundingClientRect(),t=i.ownerDocument.defaultView||window;return e.left<t.innerWidth&&e.right>0&&e.top<t.innerHeight&&e.bottom>0}function up(i,e){let t=i.getBoundingClientRect();return{left:0,right:t.right-t.left,top:e,bottom:t.bottom-(t.top+e)}}var Yn=class{constructor(e,t,n,r){this.from=e,this.to=t,this.size=n,this.displaySize=r}static same(e,t){if(e.length!=t.length)return!1;for(let n=0;n<e.length;n++){let r=e[n],s=t[n];if(r.from!=s.from||r.to!=s.to||r.size!=s.size)return!1}return!0}draw(e,t){return P.replace({widget:new ko(this.displaySize*(t?e.scaleY:e.scaleX),t)}).range(this.from,this.to)}},ko=class extends gt{constructor(e,t){super(),this.size=e,this.vertical=t}eq(e){return e.size==this.size&&e.vertical==this.vertical}toDOM(){let e=document.createElement("div");return this.vertical?e.style.height=this.size+"px":(e.style.width=this.size+"px",e.style.height="2px",e.style.display="inline-block"),e}get estimatedHeight(){return this.vertical?this.size:-1}},pr=class{constructor(e,t){this.view=e,this.state=t,this.pixelViewport={left:0,right:window.innerWidth,top:0,bottom:0},this.inView=!0,this.paddingTop=0,this.paddingBottom=0,this.contentDOMWidth=0,this.contentDOMHeight=0,this.editorHeight=0,this.editorWidth=0,this.scaleX=1,this.scaleY=1,this.scrollOffset=0,this.scrolledToBottom=!1,this.scrollAnchorPos=0,this.scrollAnchorHeight=-1,this.scaler=vo,this.scrollTarget=null,this.printing=!1,this.mustMeasureContent=!0,this.defaultTextDirection=V.LTR,this.visibleRanges=[],this.mustEnforceCursorAssoc=!1;let n=t.facet(Fo).some(r=>typeof r!="function"&&r.class=="cm-lineWrapping");this.heightOracle=new mo(n),this.stateDeco=lh(t),this.heightMap=Me.empty().applyChanges(this.stateDeco,N.empty,this.heightOracle.setDoc(t.doc),[new We(0,0,0,t.doc.length)]);for(let r=0;r<2&&(this.viewport=this.getViewport(0,null),!!this.updateForViewport());r++);this.updateViewportLines(),this.lineGaps=this.ensureLineGaps([]),this.lineGapDeco=P.set(this.lineGaps.map(r=>r.draw(this,n))),this.scrollParent=e.scrollDOM,this.computeVisibleRanges()}updateForViewport(){let e=[this.viewport],{main:t}=this.state.selection;for(let n=0;n<=1;n++){let r=n?t.head:t.anchor;if(!e.some(({from:s,to:o})=>r>=s&&r<=o)){let{from:s,to:o}=this.lineBlockAt(r);e.push(new hn(s,o))}}return this.viewports=e.sort((n,r)=>n.from-r.from),this.updateScaler()}updateScaler(){let e=this.scaler;return this.scaler=this.heightMap.height<=7e6?vo:wo.get(this.heightOracle,this.heightMap,this.viewports),e.eq(this.scaler)?0:2}updateViewportLines(){this.viewportLines=[],this.heightMap.forEachLine(this.viewport.from,this.viewport.to,this.heightOracle.setDoc(this.state.doc),0,0,e=>{this.viewportLines.push(zn(e,this.scaler))})}update(e,t=null){this.state=e.state;let n=this.stateDeco;this.stateDeco=lh(this.state);let r=e.changedRanges,s=We.extendWithRanges(r,hp(n,this.stateDeco,e?e.changes:me.empty(this.state.doc.length))),o=this.heightMap.height,l=this.scrolledToBottom?null:this.scrollAnchorAt(this.scrollOffset);sh(),this.heightMap=this.heightMap.applyChanges(this.stateDeco,e.startState.doc,this.heightOracle.setDoc(this.state.doc),s),(this.heightMap.height!=o||wn)&&(e.flags|=2),l?(this.scrollAnchorPos=e.changes.mapPos(l.from,-1),this.scrollAnchorHeight=l.top):(this.scrollAnchorPos=-1,this.scrollAnchorHeight=o);let a=s.length?this.mapViewport(this.viewport,e.changes):this.viewport;(t&&(t.range.head<a.from||t.range.head>a.to)||!this.viewportIsAppropriate(a))&&(a=this.getViewport(0,t));let h=a.from!=this.viewport.from||a.to!=this.viewport.to;this.viewport=a,e.flags|=this.updateForViewport(),(h||!e.changes.empty||e.flags&2)&&this.updateViewportLines(),(this.lineGaps.length||this.viewport.to-this.viewport.from>4e3)&&this.updateLineGaps(this.ensureLineGaps(this.mapLineGaps(this.lineGaps,e.changes))),e.flags|=this.computeVisibleRanges(e.changes),t&&(this.scrollTarget=t),!this.mustEnforceCursorAssoc&&(e.selectionSet||e.focusChanged)&&e.view.lineWrapping&&e.state.selection.main.empty&&e.state.selection.main.assoc&&!e.state.facet(xd)&&(this.mustEnforceCursorAssoc=!0)}measure(){let{view:e}=this,t=e.contentDOM,n=window.getComputedStyle(t),r=this.heightOracle,s=n.whiteSpace;this.defaultTextDirection=n.direction=="rtl"?V.RTL:V.LTR;let o=this.heightOracle.mustRefreshForWrapping(s)||this.mustMeasureContent==="refresh",l=t.getBoundingClientRect(),a=o||this.mustMeasureContent||this.contentDOMHeight!=l.height;this.contentDOMHeight=l.height,this.mustMeasureContent=!1;let h=0,c=0;if(l.width&&l.height){let{scaleX:S,scaleY:v}=wh(t,l);(S>.005&&Math.abs(this.scaleX-S)>.005||v>.005&&Math.abs(this.scaleY-v)>.005)&&(this.scaleX=S,this.scaleY=v,h|=16,o=a=!0)}let f=(parseInt(n.paddingTop)||0)*this.scaleY,u=(parseInt(n.paddingBottom)||0)*this.scaleY;(this.paddingTop!=f||this.paddingBottom!=u)&&(this.paddingTop=f,this.paddingBottom=u,h|=18),this.editorWidth!=e.scrollDOM.clientWidth&&(r.lineWrapping&&(a=!0),this.editorWidth=e.scrollDOM.clientWidth,h|=16);let d=Sh(this.view.contentDOM,!1).y;d!=this.scrollParent&&(this.scrollParent=d,this.scrollAnchorHeight=-1,this.scrollOffset=0);let p=this.getScrollOffset();this.scrollOffset!=p&&(this.scrollAnchorHeight=-1,this.scrollOffset=p),this.scrolledToBottom=Th(this.scrollParent||e.win);let m=(this.printing?up:cp)(t,this.paddingTop),g=m.top-this.pixelViewport.top,y=m.bottom-this.pixelViewport.bottom;this.pixelViewport=m;let w=this.pixelViewport.bottom>this.pixelViewport.top&&this.pixelViewport.right>this.pixelViewport.left;if(w!=this.inView&&(this.inView=w,w&&(a=!0)),!this.inView&&!this.scrollTarget&&!fp(e.dom))return 0;let x=l.width,D=this.contentDOMWidth;if((D!=x||this.editorHeight!=e.scrollDOM.clientHeight)&&(this.contentDOMWidth=l.width,this.editorHeight=e.scrollDOM.clientHeight,h|=16),a){let S=e.docView.measureVisibleLineHeights(this.viewport);if(r.mustRefreshForHeights(S)&&(o=!0),o||r.lineWrapping&&Math.abs(x-D)>r.charWidth){let{lineHeight:v,charWidth:I,textHeight:W}=e.docView.measureTextSize();o=v>0&&r.refresh(s,v,I,W,Math.max(5,x/I),S),o&&(e.docView.minWidth=0,h|=16)}g>0&&y>0?c=Math.max(g,y):g<0&&y<0&&(c=Math.min(g,y)),sh();for(let v of this.viewports){let I=v.from==this.viewport.from?S:e.docView.measureVisibleLineHeights(v);this.heightMap=(o?Me.empty().applyChanges(this.stateDeco,N.empty,this.heightOracle,[new We(0,0,0,e.state.doc.length)]):this.heightMap).updateHeight(r,0,o,new go(v.from,I))}wn&&(h|=2)}let M=!this.viewportIsAppropriate(this.viewport,c)||this.scrollTarget&&(this.scrollTarget.range.head<this.viewport.from||this.scrollTarget.range.head>this.viewport.to);return M&&(h&2&&(h|=this.updateScaler()),this.viewport=this.getViewport(c,this.scrollTarget),h|=this.updateForViewport()),(h&2||M)&&this.updateViewportLines(),(this.lineGaps.length||this.viewport.to-this.viewport.from>4e3)&&this.updateLineGaps(this.ensureLineGaps(o?[]:this.lineGaps,e)),h|=this.computeVisibleRanges(),this.mustEnforceCursorAssoc&&this.view.hasFocus&&(this.mustEnforceCursorAssoc=!1,e.docView.enforceCursorAssoc()),h}setMustMeasure(){this.mustMeasureContent||(this.mustMeasureContent=!0)}get visibleTop(){return this.scaler.fromDOM(this.pixelViewport.top)}get visibleBottom(){return this.scaler.fromDOM(this.pixelViewport.bottom)}getViewport(e,t){let n=.5-Math.max(-.5,Math.min(.5,e/1e3/2)),r=this.heightMap,s=this.heightOracle,{visibleTop:o,visibleBottom:l}=this,a=new hn(r.lineAt(o-n*1e3,z.ByHeight,s,0,0).from,r.lineAt(l+(1-n)*1e3,z.ByHeight,s,0,0).to);if(t){let{head:h}=t.range;if(h<a.from||h>a.to){let c=Math.min(this.editorHeight,this.pixelViewport.bottom-this.pixelViewport.top),f=r.lineAt(h,z.ByPos,s,0,0),u;t.y=="center"?u=(f.top+f.bottom)/2-c/2:t.y=="start"||t.y=="nearest"&&h<a.from?u=f.top:u=f.bottom-c,a=new hn(r.lineAt(u-1e3/2,z.ByHeight,s,0,0).from,r.lineAt(u+c+1e3/2,z.ByHeight,s,0,0).to)}}return a}mapViewport(e,t){let n=t.mapPos(e.from,-1),r=t.mapPos(e.to,1);return new hn(this.heightMap.lineAt(n,z.ByPos,this.heightOracle,0,0).from,this.heightMap.lineAt(r,z.ByPos,this.heightOracle,0,0).to)}viewportIsAppropriate({from:e,to:t},n=0){if(!this.inView)return!0;let{top:r}=this.heightMap.lineAt(e,z.ByPos,this.heightOracle,0,0),{bottom:s}=this.heightMap.lineAt(t,z.ByPos,this.heightOracle,0,0),{visibleTop:o,visibleBottom:l}=this;return(e==0||r<=o-Math.max(10,Math.min(-n,250)))&&(t==this.state.doc.length||s>=l+Math.max(10,Math.min(n,250)))&&r>o-2*1e3&&s<l+2*1e3}mapLineGaps(e,t){if(!e.length||t.empty)return e;let n=[];for(let r of e)t.touchesRange(r.from,r.to)||n.push(new Yn(t.mapPos(r.from),t.mapPos(r.to),r.size,r.displaySize));return n}ensureLineGaps(e,t){let n=this.heightOracle.lineWrapping,r=n?1e4:2e3,s=r>>1,o=r<<1;if(this.defaultTextDirection!=V.LTR&&!n)return[];let l=[],a=(c,f,u,d)=>{if(f-c<s)return;let p=this.state.selection.main,m=[p.from];p.empty||m.push(p.to);for(let y of m)if(y>c&&y<f){a(c,y-10,u,d),a(y+10,f,u,d);return}let g=pp(e,y=>y.from>=u.from&&y.to<=u.to&&Math.abs(y.from-c)<s&&Math.abs(y.to-f)<s&&!m.some(w=>y.from<w&&y.to>w));if(!g){if(f<u.to&&t&&n&&t.visibleRanges.some(x=>x.from<=f&&x.to>=f)){let x=t.moveToLineBoundary(b.cursor(f),!1,!0).head;x>c&&(f=x)}let y=this.gapSize(u,c,f,d,e),w=n||y<2e6?y:2e6;g=new Yn(c,f,y,w)}l.push(g)},h=c=>{if(c.length<o||c.type!=ve.Text)return;let f=dp(c.from,c.to,this.stateDeco);if(f.total<o)return;let u=this.scrollTarget?this.scrollTarget.range.head:null,d,p;if(n){let m=r/this.heightOracle.lineLength*this.heightOracle.lineHeight,g,y;if(u!=null){let w=Xi(f,u),x=((this.visibleBottom-this.visibleTop)/2+m)/c.height;g=w-x,y=w+x}else g=(this.visibleTop-c.top-m)/c.height,y=(this.visibleBottom-c.top+m)/c.height;d=Yi(f,g),p=Yi(f,y)}else{let m=f.total*this.heightOracle.charWidth,g=r*this.heightOracle.charWidth,y=0;if(m>2e6)for(let S of e)S.from>=c.from&&S.from<c.to&&S.size!=S.displaySize&&S.from*this.heightOracle.charWidth+y<this.pixelViewport.left&&(y=S.size-S.displaySize);let w=this.pixelViewport.left+y,x=this.pixelViewport.right+y,D,M;if(u!=null){let S=Xi(f,u),v=((x-w)/2+g)/m;D=S-v,M=S+v}else D=(w-g)/m,M=(x+g)/m;d=Yi(f,D),p=Yi(f,M)}d>c.from&&a(c.from,d,c,f),p<c.to&&a(p,c.to,c,f)};for(let c of this.viewportLines)Array.isArray(c.type)?c.type.forEach(h):h(c);return l}gapSize(e,t,n,r,s){let o=Xi(r,n)-Xi(r,t);if(this.heightOracle.lineWrapping){let{height:l,length:a}=e;for(let h of s)h.from>=e.from&&h.to<=e.to&&(l-=h.size,a-=h.to-h.from);return l/a*e.length*o}else return r.total*this.heightOracle.charWidth*o}updateLineGaps(e){Yn.same(e,this.lineGaps)||(this.lineGaps=e,this.lineGapDeco=P.set(e.map(t=>t.draw(this,this.heightOracle.lineWrapping))))}computeVisibleRanges(e){let t=this.stateDeco;this.lineGaps.length&&(t=t.concat(this.lineGapDeco));let n=[];F.spans(t,this.viewport.from,this.viewport.to,{span(s,o){n.push({from:s,to:o})},point(){}},20);let r=0;if(n.length!=this.visibleRanges.length)r=12;else for(let s=0;s<n.length&&!(r&8);s++){let o=this.visibleRanges[s],l=n[s];(o.from!=l.from||o.to!=l.to)&&(r|=4,e&&e.mapPos(o.from,-1)==l.from&&e.mapPos(o.to,1)==l.to||(r|=8))}return this.visibleRanges=n,r}lineBlockAt(e){return e>=this.viewport.from&&e<=this.viewport.to&&this.viewportLines.find(t=>t.from<=e&&t.to>=e)||zn(this.heightMap.lineAt(e,z.ByPos,this.heightOracle,0,0),this.scaler)}lineBlockAtHeight(e){return e>=this.viewportLines[0].top&&e<=this.viewportLines[this.viewportLines.length-1].bottom&&this.viewportLines.find(t=>t.top<=e&&t.bottom>=e)||zn(this.heightMap.lineAt(this.scaler.fromDOM(e),z.ByHeight,this.heightOracle,0,0),this.scaler)}getScrollOffset(){return this.scrollParent==this.view.scrollDOM?this.scrollParent.scrollTop*this.scaleY:(this.scrollParent?this.scrollParent.getBoundingClientRect().top:0)-this.view.contentDOM.getBoundingClientRect().top}scrollAnchorAt(e){let t=this.lineBlockAtHeight(e+12-this.paddingTop);return t.from>=this.viewport.from||this.viewportLines[0].top-e>200?t:this.viewportLines[0]}elementAtHeight(e){return zn(this.heightMap.blockAt(this.scaler.fromDOM(e),this.heightOracle,0,0),this.scaler)}get docHeight(){return this.scaler.toDOM(this.heightMap.height)}get contentHeight(){return this.docHeight+this.paddingTop+this.paddingBottom}},hn=class{constructor(e,t){this.from=e,this.to=t}};function dp(i,e,t){let n=[],r=i,s=0;return F.spans(t,i,e,{span(){},point(o,l){o>r&&(n.push({from:r,to:o}),s+=o-r),r=l}},20),r<e&&(n.push({from:r,to:e}),s+=e-r),{total:s,ranges:n}}function Yi({total:i,ranges:e},t){if(t<=0)return e[0].from;if(t>=1)return e[e.length-1].to;let n=Math.floor(i*t);for(let r=0;;r++){let{from:s,to:o}=e[r],l=o-s;if(n<=l)return s+n;n-=l}}function Xi(i,e){let t=0;for(let{from:n,to:r}of i.ranges){if(e<=r){t+=e-n;break}t+=r-n}return t/i.total}function pp(i,e){for(let t of i)if(e(t))return t}var vo={toDOM(i){return i},fromDOM(i){return i},scale:1,eq(i){return i==this}};function lh(i){let e=i.facet(xr).filter(n=>typeof n!="function"),t=i.facet(Wo).filter(n=>typeof n!="function");return t.length&&e.push(F.join(t)),e}var wo=class i{constructor(e,t){this.scale=e,this.viewports=t}static get(e,t,n){let r=0,s=0,o=0,l=n.map(({from:h,to:c})=>{let f=t.lineAt(h,z.ByPos,e,0,0).top,u=t.lineAt(c,z.ByPos,e,0,0).bottom;return r+=u-f,{from:h,to:c,top:f,bottom:u,domTop:0,domBottom:0}});if(t.height-r<10)return vo;let a=(7e6-r)/(t.height-r);for(let h of l)h.domTop=o+(h.top-s)*a,o=h.domBottom=h.domTop+(h.bottom-h.top),s=h.bottom;return new i(a,l)}toDOM(e){for(let t=0,n=0,r=0;;t++){let s=t<this.viewports.length?this.viewports[t]:null;if(!s||e<s.top)return r+(e-n)*this.scale;if(e<=s.bottom)return s.domTop+(e-s.top);n=s.bottom,r=s.domBottom}}fromDOM(e){for(let t=0,n=0,r=0;;t++){let s=t<this.viewports.length?this.viewports[t]:null;if(!s||e<s.domTop)return n+(e-r)/this.scale;if(e<=s.domBottom)return s.top+(e-s.domTop);n=s.bottom,r=s.domBottom}}eq(e){return e instanceof i?this.scale==e.scale&&this.viewports.length==e.viewports.length&&this.viewports.every((t,n)=>t.from==e.viewports[n].from&&t.to==e.viewports[n].to):!1}};function zn(i,e){if(e.scale==1)return i;let t=e.toDOM(i.top),n=e.toDOM(i.bottom);return new Fe(i.from,i.length,t,n-t,Array.isArray(i._content)?i._content.map(r=>zn(r,e)):i._content)}var Qi=O.define({combine:i=>i.join(" ")}),So=O.define({combine:i=>i.indexOf(!0)>-1}),Co=Ee.newName(),cc=Ee.newName(),fc=Ee.newName(),uc={"&light":"."+cc,"&dark":"."+fc};function Ao(i,e,t){return new Ee(e,{finish(n){return/&/.test(n)?n.replace(/&\w*/,r=>{if(r=="&")return i;if(!t||!t[r])throw new RangeError(`Unsupported selector: ${r}`);return t[r]}):i+" "+n}})}var mp=Ao("."+Co,{"&":{position:"relative !important",boxSizing:"border-box","&.cm-focused":{outline:"1px dotted #212121"},display:"flex !important",flexDirection:"column"},".cm-scroller":{display:"flex !important",alignItems:"flex-start !important",fontFamily:"monospace",lineHeight:1.4,height:"100%",overflowX:"auto",position:"relative",zIndex:0,overflowAnchor:"none","--scroll-offset":"","& > *":{transform:"translateY(var(--scroll-offset))"}},".cm-content":{margin:0,flexGrow:2,flexShrink:0,display:"block",whiteSpace:"pre",wordWrap:"normal",boxSizing:"border-box",minHeight:"100%",padding:"4px 0",outline:"none","&[contenteditable=true]":{WebkitUserModify:"read-write-plaintext-only"}},".cm-lineWrapping":{whiteSpace_fallback:"pre-wrap",whiteSpace:"break-spaces",wordBreak:"break-word",overflowWrap:"anywhere",flexShrink:1},"&light .cm-content":{caretColor:"black"},"&dark .cm-content":{caretColor:"white"},".cm-line":{display:"block",padding:"0 2px 0 6px"},".cm-wrapper-partial-top":{borderTopWidth:"0 !important",paddingTop:"0 !important"},".cm-wrapper-partial-bottom":{borderBottomWidth:"0 !important",paddingBottom:"0 !important"},".cm-layer":{userSelect:"none",position:"absolute",left:0,top:0,contain:"size style","& > *":{position:"absolute"}},"&light .cm-selectionBackground":{background:"#d9d9d9"},"&dark .cm-selectionBackground":{background:"#222"},"&light.cm-focused > .cm-scroller > .cm-selectionLayer .cm-selectionBackground":{background:"#d7d4f0"},"&dark.cm-focused > .cm-scroller > .cm-selectionLayer .cm-selectionBackground":{background:"#233"},".cm-cursorLayer":{pointerEvents:"none"},"&.cm-focused > .cm-scroller > .cm-cursorLayer":{animation:"steps(1) cm-blink 1.2s infinite"},"@keyframes cm-blink":{"0%":{},"50%":{opacity:0},"100%":{}},"@keyframes cm-blink2":{"0%":{},"50%":{opacity:0},"100%":{}},".cm-cursor, .cm-dropCursor":{borderLeft:"1.2px solid black",marginLeft:"-0.6px",pointerEvents:"none"},".cm-cursor":{display:"none"},"&dark .cm-cursor":{borderLeftColor:"#ddd"},".cm-selectionHandle":{backgroundColor:"currentColor",width:"1.5px",display:"none"},".cm-selectionHandle-start::before, .cm-selectionHandle-end::before":{content:'""',backgroundColor:"inherit",borderRadius:"50%",width:"8px",height:"8px",position:"absolute",left:"-3.25px"},".cm-selectionHandle-start::before":{top:"-8px"},".cm-selectionHandle-end::before":{bottom:"-8px"},".cm-dropCursor":{position:"absolute"},"&.cm-focused > .cm-scroller > .cm-cursorLayer .cm-cursor":{display:"block"},"&.cm-focused > .cm-scroller > .cm-selectionLayer .cm-selectionHandle":{display:"block"},".cm-iso":{unicodeBidi:"isolate"},".cm-announced":{position:"fixed",top:"-10000px"},"@media print":{".cm-announced":{display:"none"}},"&light .cm-activeLine":{backgroundColor:"#cceeff44"},"&dark .cm-activeLine":{backgroundColor:"#99eeff33"},"&light .cm-specialChar":{color:"red"},"&dark .cm-specialChar":{color:"#f78"},".cm-gutters":{flexShrink:0,display:"flex",height:"100%",boxSizing:"border-box",zIndex:200},".cm-gutters-before":{insetInlineStart:0},".cm-gutters-after":{insetInlineEnd:0},"&light .cm-gutters":{backgroundColor:"#f5f5f5",color:"#6c6c6c",border:"0px solid #ddd","&.cm-gutters-before":{borderRightWidth:"1px"},"&.cm-gutters-after":{borderLeftWidth:"1px"}},"&dark .cm-gutters":{backgroundColor:"#333338",color:"#ccc"},".cm-gutter":{display:"flex !important",flexDirection:"column",flexShrink:0,boxSizing:"border-box",minHeight:"100%",overflow:"hidden"},".cm-gutterElement":{boxSizing:"border-box"},".cm-lineNumbers .cm-gutterElement":{padding:"0 3px 0 5px",minWidth:"20px",textAlign:"right",whiteSpace:"nowrap"},"&light .cm-activeLineGutter":{backgroundColor:"#e2f2ff"},"&dark .cm-activeLineGutter":{backgroundColor:"#222227"},".cm-panels":{boxSizing:"border-box",position:"sticky",left:0,right:0,zIndex:300},"&light .cm-panels":{backgroundColor:"#f5f5f5",color:"black"},".cm-panels-top":{top:"0"},".cm-panels-bottom":{bottom:"0"},"&light .cm-panels-top":{borderBottom:"1px solid #ddd"},"&light .cm-panels-bottom":{borderTop:"1px solid #ddd"},"&dark .cm-panels":{backgroundColor:"#333338",color:"white"},".cm-dialog":{padding:"2px 19px 4px 6px",position:"relative","& label":{fontSize:"80%"}},".cm-dialog-close":{position:"absolute",top:"3px",right:"4px",backgroundColor:"inherit",border:"none",font:"inherit",fontSize:"14px",padding:"0"},".cm-tab":{display:"inline-block",overflow:"hidden",verticalAlign:"bottom"},".cm-widgetBuffer":{verticalAlign:"baseline",height:"1em",width:0,display:"inline"},".cm-placeholder":{color:"#888",display:"inline-block",verticalAlign:"top",userSelect:"none"},".cm-highlightSpace":{background:"radial-gradient(circle at 50% 55%, #aaa 20%, transparent 0) no-repeat",backgroundSize:".4em",backgroundPosition:"calc(min(50%, 0px)) center"},".cm-highlightTab":{backgroundImage:`url('data:image/svg+xml,<svg xmlns="http://www.w3.org/2000/svg" width="200" height="20"><path stroke="%23888" stroke-width="1" fill="none" d="M1 10H196L190 5M190 15L196 10M197 4L197 16"/></svg>')`,backgroundSize:"auto 100%",backgroundPosition:"right 90%",backgroundRepeat:"no-repeat"},".cm-trailingSpace":{backgroundColor:"#ff332255"},".cm-button":{verticalAlign:"middle",color:"inherit",fontSize:"70%",padding:".2em 1em",borderRadius:"1px"},"&light .cm-button":{backgroundImage:"linear-gradient(#eff1f5, #d9d9df)",border:"1px solid #888","&:active":{backgroundImage:"linear-gradient(#b4b4b4, #d0d3d6)"}},"&dark .cm-button":{backgroundImage:"linear-gradient(#393939, #111)",border:"1px solid #888","&:active":{backgroundImage:"linear-gradient(#111, #333)"}},".cm-textfield":{verticalAlign:"middle",color:"inherit",fontSize:"70%",border:"1px solid silver",padding:".2em .5em"},"&light .cm-textfield":{backgroundColor:"white"},"&dark .cm-textfield":{border:"1px solid #555",backgroundColor:"inherit"}},uc),gp={childList:!0,characterData:!0,subtree:!0,attributes:!0,characterDataOldValue:!0},Fs=C.ie&&C.ie_version<=11,Mo=class{constructor(e){this.view=e,this.active=!1,this.editContext=null,this.selectionRange=new $s,this.selectionChanged=!1,this.delayedFlush=-1,this.resizeTimeout=-1,this.queue=[],this.delayedAndroidKey=null,this.flushingAndroidKey=-1,this.lastChange=0,this.scrollTargets=[],this.intersection=null,this.resizeScroll=null,this.intersecting=!1,this.gapIntersection=null,this.gaps=[],this.printQuery=null,this.parentCheck=-1,this.dom=e.contentDOM,this.observer=new MutationObserver(t=>{for(let n of t)this.queue.push(n);(C.ie&&C.ie_version<=11||C.ios&&e.composing)&&t.some(n=>n.type=="childList"&&n.removedNodes.length||n.type=="characterData"&&n.oldValue.length>n.target.nodeValue.length)?this.flushSoon():C.ios&&t.some(n=>n.type=="childList"&&Array.prototype.some.call(n.addedNodes,dn))?this.flushSoon():this.flush()}),window.EditContext&&C.android&&e.constructor.EDIT_CONTEXT!==!1&&!(C.chrome&&C.chrome_version<126)&&(this.editContext=new To(e),e.state.facet(ot)&&(e.contentDOM.editContext=this.editContext.editContext)),Fs&&(this.onCharData=t=>{this.queue.push({target:t.target,type:"characterData",oldValue:t.prevValue}),this.flushSoon()}),this.onSelectionChange=this.onSelectionChange.bind(this),this.onResize=this.onResize.bind(this),this.onPrint=this.onPrint.bind(this),this.onScroll=this.onScroll.bind(this),this.onScrollEnd=this.onScrollEnd.bind(this),window.matchMedia&&(this.printQuery=window.matchMedia("print")),typeof ResizeObserver=="function"&&(this.resizeScroll=new ResizeObserver(()=>{var t;((t=this.view.docView)===null||t===void 0?void 0:t.lastUpdate)<Date.now()-75&&this.onResize()}),this.resizeScroll.observe(e.scrollDOM)),this.addWindowListeners(this.win=e.win),this.start(),typeof IntersectionObserver=="function"&&(this.intersection=new IntersectionObserver(t=>{this.parentCheck<0&&(this.parentCheck=setTimeout(this.listenForScroll.bind(this),1e3)),t.length>0&&t[t.length-1].intersectionRatio>0!=this.intersecting&&(this.intersecting=!this.intersecting,this.intersecting!=this.view.inView&&this.onScrollChanged(document.createEvent("Event")))},{threshold:[0,.001]}),this.intersection.observe(this.dom),this.gapIntersection=new IntersectionObserver(t=>{t.length>0&&t[t.length-1].intersectionRatio>0&&this.onScrollChanged(document.createEvent("Event"))},{})),this.listenForScroll(),this.readSelectionRange()}onScrollChanged(e){this.view.inputState.runHandlers("scroll",e),this.intersecting&&this.view.measure()}onScroll(e){this.intersecting&&this.flush(this.pendingRecords().length>0),this.editContext&&this.view.requestMeasure(this.editContext.measureReq),this.onScrollChanged(e)}onScrollEnd(e){C.ios&&this.view.inputState.clearContentOffset()}onResize(){this.resizeTimeout<0&&(this.resizeTimeout=setTimeout(()=>{this.resizeTimeout=-1,this.view.requestMeasure()},50))}onPrint(e){(e.type=="change"||!e.type)&&!e.matches||(this.view.viewState.printing=!0,this.view.measure(),setTimeout(()=>{this.view.viewState.printing=!1,this.view.requestMeasure()},500))}updateGaps(e){if(this.gapIntersection&&(e.length!=this.gaps.length||this.gaps.some((t,n)=>t!=e[n]))){this.gapIntersection.disconnect();for(let t of e)this.gapIntersection.observe(t);this.gaps=e}}onSelectionChange(e){let t=this.selectionChanged;if(!this.readSelectionRange()||this.delayedAndroidKey)return;let{view:n}=this,r=this.selectionRange;if(n.state.facet(ot)?n.root.activeElement!=this.dom:!Kn(this.dom,r))return;let s=r.anchorNode&&n.docView.tile.nearest(r.anchorNode);if(s&&s.isWidget()&&s.widget.ignoreEvent(e)){t||(this.selectionChanged=!1);return}(C.ie&&C.ie_version<=11||C.android&&C.chrome)&&!n.state.selection.main.empty&&r.focusNode&&$n(r.focusNode,r.focusOffset,r.anchorNode,r.anchorOffset)?this.flushSoon():this.flush(!1)}readSelectionRange(){let{view:e}=this,t=e.dom.isConnected?ti(e.root):null;if(!t)return!1;let n=C.safari&&e.root.nodeType==11&&e.root.activeElement==this.dom&&yp(this.view,t)||t;if(!n||this.selectionRange.eq(n))return!1;let r=Kn(this.dom,n);return r&&!this.selectionChanged&&e.inputState.lastFocusTime>Date.now()-200&&e.inputState.lastTouchTime<Date.now()-300&&hd(this.dom,n)&&this.view.updateState==0?(this.view.inputState.lastFocusTime=0,e.docView.updateSelection(),!1):(this.selectionRange.setRange(n),r&&(this.selectionChanged=!0),!0)}setSelectionRange(e,t){this.selectionRange.set(e.node,e.offset,t.node,t.offset),this.selectionChanged=!1}clearSelectionRange(){this.selectionRange.set(null,0,null,0)}listenForScroll(){this.parentCheck=-1;let e=0,t=null;for(let n=this.dom;n;)if(se(n))!t&&e<this.scrollTargets.length&&this.scrollTargets[e]==n?e++:t||(t=this.scrollTargets.slice(0,e)),t&&t.push(n),n=n.assignedSlot||n.parentNode;else if(n.nodeType==11)n=n.host;else break;if(e<this.scrollTargets.length&&!t&&(t=this.scrollTargets.slice(0,e)),t){for(let n of this.scrollTargets)n.removeEventListener("scroll",this.onScroll),n.removeEventListener("scrollend",this.onScrollEnd);for(let n of this.scrollTargets=t)n.addEventListener("scroll",this.onScroll),n.addEventListener("scrollend",this.onScrollEnd)}}ignore(e){if(!this.active)return e();try{return this.stop(),e()}finally{this.start(),this.clear()}}start(){this.active||(this.observer.observe(this.dom,gp),Fs&&this.dom.addEventListener("DOMCharacterDataModified",this.onCharData),this.active=!0)}stop(){this.active&&(this.active=!1,this.observer.disconnect(),Fs&&this.dom.removeEventListener("DOMCharacterDataModified",this.onCharData))}clear(){this.processRecords(),this.queue.length=0,this.selectionChanged=!1}delayAndroidKey(e,t){var n;if(!this.delayedAndroidKey){let r=()=>{let s=this.delayedAndroidKey;s&&(this.clearDelayedAndroidKey(),this.view.inputState.lastKeyCode=s.keyCode,this.view.inputState.lastKeyTime=Date.now(),!this.flush()&&s.force&&pn(this.dom,s.key,s.keyCode))};this.flushingAndroidKey=this.view.win.requestAnimationFrame(r)}(!this.delayedAndroidKey||e=="Enter")&&(this.delayedAndroidKey={key:e,keyCode:t,force:this.lastChange<Date.now()-50||!!(!((n=this.delayedAndroidKey)===null||n===void 0)&&n.force)})}clearDelayedAndroidKey(){this.win.cancelAnimationFrame(this.flushingAndroidKey),this.delayedAndroidKey=null,this.flushingAndroidKey=-1}flushSoon(){this.delayedFlush<0&&(this.delayedFlush=this.view.win.requestAnimationFrame(()=>{this.delayedFlush=-1,this.flush()}))}clearDelayedFlush(){this.delayedFlush>=0&&(this.view.win.cancelAnimationFrame(this.delayedFlush),this.delayedFlush=-1)}forceFlush(){this.clearDelayedFlush(),this.flush()}pendingRecords(){for(let e of this.observer.takeRecords())this.queue.push(e);return this.queue}processRecords(){let e=this.pendingRecords();e.length&&(this.queue=[],this.view.viewState.setMustMeasure());let t=-1,n=-1,r=!1;for(let s of e){let o=this.readMutation(s);o&&(o.typeOver&&(r=!0),t==-1?{from:t,to:n}=o:(t=Math.min(o.from,t),n=Math.max(o.to,n)))}return{from:t,to:n,typeOver:r}}readChange(){let{from:e,to:t,typeOver:n}=this.processRecords(),r=this.selectionChanged&&Kn(this.dom,this.selectionRange);if(e<0&&!r)return null;e>-1&&(this.lastChange=Date.now()),this.view.inputState.lastFocusTime=0,this.selectionChanged=!1;let s=new ho(this.view,e,t,n);return this.view.docView.domChanged={newSel:s.newSel?s.newSel.main:null},s}flush(e=!0){if(this.delayedFlush>=0||this.delayedAndroidKey)return!1;e&&this.readSelectionRange();let t=this.selectionChanged,n=this.readChange();if(!n)return this.view.requestMeasure(),!1;let r=this.view.state;C.android&&C.chrome&&!n.domChanged&&n.newSel&&!n.newSel.main.eq(r.selection.main)&&(n.newSel.main.from==r.selection.main.from||n.newSel.main.to==r.selection.main.to)&&this.view.inputState.scheduleAndroidSelectionEnd();let s=Zh(this.view,n);return this.view.state==r&&(n.domChanged||t)&&this.view.update([]),s}readMutation(e){let t=this.view.docView.tile.nearest(e.target);if(!t||t.isWidget())return null;if(t.markDirty(e.type=="attributes"),e.type=="childList"){let n=ah(t,e.previousSibling||e.target.previousSibling,-1),r=ah(t,e.nextSibling||e.target.nextSibling,1);return{from:n?t.posAfter(n):t.posAtStart,to:r?t.posBefore(r):t.posAtEnd,typeOver:!1}}else return e.type=="characterData"?{from:t.posAtStart,to:t.posAtEnd,typeOver:e.target.nodeValue==e.oldValue}:null}setWindow(e){e!=this.win&&(this.removeWindowListeners(this.win),this.win=e,this.addWindowListeners(this.win))}addWindowListeners(e){e.addEventListener("resize",this.onResize),this.printQuery?this.printQuery.addEventListener?this.printQuery.addEventListener("change",this.onPrint):this.printQuery.addListener(this.onPrint):e.addEventListener("beforeprint",this.onPrint),e.addEventListener("scroll",this.onScroll),e.addEventListener("scrollend",this.onScrollEnd),e.document.addEventListener("selectionchange",this.onSelectionChange)}removeWindowListeners(e){e.removeEventListener("scroll",this.onScroll),e.removeEventListener("scrollend",this.onScrollEnd),e.removeEventListener("resize",this.onResize),this.printQuery?this.printQuery.removeEventListener?this.printQuery.removeEventListener("change",this.onPrint):this.printQuery.removeListener(this.onPrint):e.removeEventListener("beforeprint",this.onPrint),e.document.removeEventListener("selectionchange",this.onSelectionChange)}update(e){this.editContext&&(this.editContext.update(e),e.startState.facet(ot)!=e.state.facet(ot)&&(e.view.contentDOM.editContext=e.state.facet(ot)?this.editContext.editContext:null))}destroy(){var e,t,n;this.stop(),(e=this.intersection)===null||e===void 0||e.disconnect(),(t=this.gapIntersection)===null||t===void 0||t.disconnect(),(n=this.resizeScroll)===null||n===void 0||n.disconnect();for(let r of this.scrollTargets)r.removeEventListener("scroll",this.onScroll),r.removeEventListener("scrollend",this.onScrollEnd);this.removeWindowListeners(this.win),clearTimeout(this.parentCheck),clearTimeout(this.resizeTimeout),this.win.cancelAnimationFrame(this.delayedFlush),this.win.cancelAnimationFrame(this.flushingAndroidKey),this.editContext&&(this.view.contentDOM.editContext=null,this.editContext.destroy())}};function ah(i,e,t){for(;e;){let n=J.get(e);if(n&&n.parent==i)return n;let r=e.parentNode;e=r!=i.dom?r:t>0?e.nextSibling:e.previousSibling}return null}function hh(i,e){let t=e.startContainer,n=e.startOffset,r=e.endContainer,s=e.endOffset,o=i.docView.domAtPos(i.state.selection.main.anchor,1);return $n(o.node,o.offset,r,s)&&([t,n,r,s]=[r,s,t,n]),{anchorNode:t,anchorOffset:n,focusNode:r,focusOffset:s}}function yp(i,e){if(e.getComposedRanges){let r=e.getComposedRanges(i.root)[0];if(r)return hh(i,r)}let t=null;function n(r){r.preventDefault(),r.stopImmediatePropagation(),t=r.getTargetRanges()[0]}return i.contentDOM.addEventListener("beforeinput",n,!0),i.dom.ownerDocument.execCommand("indent"),i.contentDOM.removeEventListener("beforeinput",n,!0),t?hh(i,t):null}var To=class{constructor(e){this.from=0,this.to=0,this.pendingContextChange=null,this.handlers=Object.create(null),this.composing=null,this.resetRange(e.state);let t=this.editContext=new window.EditContext({text:e.state.doc.sliceString(this.from,this.to),selectionStart:this.toContextPos(Math.max(this.from,Math.min(this.to,e.state.selection.main.anchor))),selectionEnd:this.toContextPos(e.state.selection.main.head)});this.handlers.textupdate=n=>{let r=e.state.selection.main,{anchor:s,head:o}=r,l=this.toEditorPos(n.updateRangeStart),a=this.toEditorPos(n.updateRangeEnd);e.inputState.composing>=0&&!this.composing&&(this.composing={contextBase:n.updateRangeStart,editorBase:l,drifted:!1});let h=a-l>n.text.length;l==this.from&&s<this.from?l=s:a==this.to&&s>this.to&&(a=s);let c=ec(e.state.sliceDoc(l,a),n.text,(h?r.from:r.to)-l,h?"end":null);if(!c){let u=b.single(this.toEditorPos(n.selectionStart),this.toEditorPos(n.selectionEnd));co(u,r)||e.dispatch({selection:u,userEvent:"select"});return}let f={from:c.from+l,to:c.toA+l,insert:N.of(n.text.slice(c.from,c.toB).split(`
`))};if((C.mac||C.android)&&f.from==o-1&&/^\. ?$/.test(n.text)&&e.contentDOM.getAttribute("autocorrect")=="off"&&(f={from:l,to:a,insert:N.of([n.text.replace("."," ")])}),this.pendingContextChange=f,!e.state.readOnly){let u=this.to-this.from+(f.to-f.from+f.insert.length);Ho(e,f,b.single(this.toEditorPos(n.selectionStart,u),this.toEditorPos(n.selectionEnd,u)))}this.pendingContextChange&&(this.revertPending(e.state),this.setSelection(e.state)),f.from<f.to&&!f.insert.length&&e.inputState.composing>=0&&!/[\\p{Alphabetic}\\p{Number}_]/.test(t.text.slice(Math.max(0,n.updateRangeStart-1),Math.min(t.text.length,n.updateRangeStart+1)))&&this.handlers.compositionend(n)},this.handlers.characterboundsupdate=n=>{let r=[],s=null;for(let o=this.toEditorPos(n.rangeStart),l=this.toEditorPos(n.rangeEnd);o<l;o++){let a=e.coordsForChar(o);s=a&&new DOMRect(a.left,a.top,a.right-a.left,a.bottom-a.top)||s||new DOMRect,r.push(s)}t.updateCharacterBounds(n.rangeStart,r)},this.handlers.textformatupdate=n=>{let r=[];for(let s of n.getTextFormats()){let o=s.underlineStyle,l=s.underlineThickness;if(!/none/i.test(o)&&!/none/i.test(l)){let a=this.toEditorPos(s.rangeStart),h=this.toEditorPos(s.rangeEnd);if(a<h){let c=`text-decoration: underline ${/^[a-z]/.test(o)?o+" ":o=="Dashed"?"dashed ":o=="Squiggle"?"wavy ":""}${/thin/i.test(l)?1:2}px`;r.push(P.mark({attributes:{style:c}}).range(a,h))}}}e.dispatch({effects:qh.of(P.set(r))})},this.handlers.compositionstart=()=>{e.inputState.composing<0&&(e.inputState.composing=0,e.inputState.compositionFirstChange=!0)},this.handlers.compositionend=()=>{if(e.inputState.composing=-1,e.inputState.compositionFirstChange=null,this.composing){let{drifted:n}=this.composing;this.composing=null,n&&this.reset(e.state)}};for(let n in this.handlers)t.addEventListener(n,this.handlers[n]);this.measureReq={read:n=>{let r=ti(n.root);r&&r.rangeCount&&this.editContext.updateSelectionBounds(r.getRangeAt(0).getBoundingClientRect())}}}applyEdits(e){let t=0,n=!1,r=this.pendingContextChange;return e.changes.iterChanges((s,o,l,a,h)=>{if(n)return;let c=h.length-(o-s);if(r&&o>=r.to)if(r.from==s&&r.to==o&&r.insert.eq(h)){r=this.pendingContextChange=null,t+=c,this.to+=c;return}else r=null,this.revertPending(e.state);if(s+=t,o+=t,o<=this.from)this.from+=c,this.to+=c;else if(s<this.to){if(s<this.from||o>this.to||this.to-this.from+h.length>3e4){n=!0;return}this.editContext.updateText(this.toContextPos(s),this.toContextPos(o),h.toString()),this.to+=c}t+=c}),r&&!n&&this.revertPending(e.state),!n}update(e){let t=this.pendingContextChange,n=e.startState.selection.main;this.composing&&(this.composing.drifted||!e.changes.touchesRange(n.from,n.to)&&e.transactions.some(r=>!r.isUserEvent("input.type")&&r.changes.touchesRange(this.from,this.to)))?(this.composing.drifted=!0,this.composing.editorBase=e.changes.mapPos(this.composing.editorBase)):!this.applyEdits(e)||!this.rangeIsValid(e.state)?(this.pendingContextChange=null,this.reset(e.state)):(e.docChanged||e.selectionSet||t)&&this.setSelection(e.state),(e.geometryChanged||e.docChanged||e.selectionSet)&&e.view.requestMeasure(this.measureReq)}resetRange(e){let{head:t}=e.selection.main;this.from=Math.max(0,t-1e4),this.to=Math.min(e.doc.length,t+1e4)}reset(e){this.resetRange(e),this.editContext.updateText(0,this.editContext.text.length,e.doc.sliceString(this.from,this.to)),this.setSelection(e)}revertPending(e){let t=this.pendingContextChange;this.pendingContextChange=null,this.editContext.updateText(this.toContextPos(t.from),this.toContextPos(t.from+t.insert.length),e.doc.sliceString(t.from,t.to))}setSelection(e){let{main:t}=e.selection,n=this.toContextPos(Math.max(this.from,Math.min(this.to,t.anchor))),r=this.toContextPos(t.head);(this.editContext.selectionStart!=n||this.editContext.selectionEnd!=r)&&this.editContext.updateSelection(n,r)}rangeIsValid(e){let{head:t}=e.selection.main;return!(this.from>0&&t-this.from<500||this.to<e.doc.length&&this.to-t<500||this.to-this.from>1e4*3)}toEditorPos(e,t=this.to-this.from){e=Math.min(e,t);let n=this.composing;return n&&n.drifted?n.editorBase+(e-n.contextBase):e+this.from}toContextPos(e){let t=this.composing;return t&&t.drifted?t.contextBase+(e-t.editorBase):e-this.from}destroy(){for(let e in this.handlers)this.editContext.removeEventListener(e,this.handlers[e])}},T=class i{get state(){return this.viewState.state}get viewport(){return this.viewState.viewport}get visibleRanges(){return this.viewState.visibleRanges}get inView(){return this.viewState.inView}get composing(){return!!this.inputState&&this.inputState.composing>0}get compositionStarted(){return!!this.inputState&&this.inputState.composing>=0}get root(){return this._root}get win(){return this.dom.ownerDocument.defaultView||window}constructor(e={}){var t;this.plugins=[],this.pluginMap=new Map,this.editorAttrs={},this.contentAttrs={},this.bidiCache=[],this.destroyed=!1,this.updateState=2,this.measureScheduled=-1,this.measureRequests=[],this.clearAnnouncement=-1,this.contentDOM=document.createElement("div"),this.scrollDOM=document.createElement("div"),this.scrollDOM.tabIndex=-1,this.scrollDOM.className="cm-scroller",this.scrollDOM.appendChild(this.contentDOM),this.announceDOM=document.createElement("div"),this.announceDOM.className="cm-announced",this.announceDOM.setAttribute("aria-live","polite"),this.dom=document.createElement("div"),this.dom.appendChild(this.announceDOM),this.dom.appendChild(this.scrollDOM),e.parent&&e.parent.appendChild(this.dom);let{dispatch:n}=e;this.dispatchTransactions=e.dispatchTransactions||n&&(r=>r.forEach(s=>n(s,this)))||(r=>this.update(r)),this.dispatch=this.dispatch.bind(this),this._root=e.root||ad(e.parent)||document,this.viewState=new pr(this,e.state||j.create(e)),e.scrollTo&&e.scrollTo.is(Ui)&&(this.viewState.scrollTarget=e.scrollTo.value.clip(this.viewState.state)),this.plugins=this.state.facet(an).map(r=>new Gn(r));for(let r of this.plugins)r.update(this);this.observer=new Mo(this),this.inputState=new fo(this),this.inputState.ensureHandlers(this.plugins),this.docView=new cr(this),this.mountStyles(),this.updateAttrs(),this.updateState=0,this.requestMeasure(),!((t=document.fonts)===null||t===void 0)&&t.ready&&document.fonts.ready.then(()=>{this.viewState.mustMeasureContent="refresh",this.requestMeasure()})}dispatch(...e){let t=e.length==1&&e[0]instanceof ie?e:e.length==1&&Array.isArray(e[0])?e[0]:[this.state.update(...e)];this.dispatchTransactions(t,this)}update(e){if(this.updateState!=0)throw new Error("Calls to EditorView.update are not allowed while an update is in progress");let t=!1,n=!1,r,s=this.state;for(let u of e){if(u.startState!=s)throw new RangeError("Trying to update state with a transaction that doesn't start from the previous state.");s=u.state}if(this.destroyed){this.viewState.state=s;return}let o=this.hasFocus,l=0,a=null;e.some(u=>u.annotation(oc))?(this.inputState.notifiedFocused=o,l=1):o!=this.inputState.notifiedFocused&&(this.inputState.notifiedFocused=o,a=lc(s,o),a||(l=1));let h=this.observer.delayedAndroidKey,c=null;if(h?(this.observer.clearDelayedAndroidKey(),c=this.observer.readChange()):this.observer.delayedFlush>-1?(this.observer.clearDelayedFlush(),c=this.observer.readChange()):this.observer.clear(),(c&&!this.state.doc.eq(s.doc)||!this.state.selection.eq(s.selection))&&(c=null),s.facet(j.phrases)!=this.state.facet(j.phrases))return this.setState(s);r=ar.create(this,s,e),r.flags|=l;let f=this.viewState.scrollTarget;try{this.updateState=2;for(let u of e){if(f&&(f=f.map(u.changes)),u.scrollIntoView){let{main:d}=u.state.selection,{x:p,y:m}=this.state.facet(i.cursorScrollMargin);f=new Un(d.empty?d:b.cursor(d.head,d.head>d.anchor?-1:1),"nearest","nearest",m,p)}for(let d of u.effects)d.is(Ui)&&(f=d.value.clip(this.state))}this.viewState.update(r,f),this.bidiCache=mr.update(this.bidiCache,r.changes),r.empty||(this.updatePlugins(r),this.inputState.update(r)),t=this.docView.update(r),this.state.facet(qn)!=this.styleModules&&this.mountStyles(),n=this.updateAttrs(),this.showAnnouncements(e),this.docView.updateSelection(t,e.some(u=>u.isUserEvent("select.pointer")))}finally{this.updateState=0}if(r.startState.facet(Qi)!=r.state.facet(Qi)&&this.viewState.setMustMeasure(),(t||n||f||this.viewState.mustEnforceCursorAssoc||this.viewState.mustMeasureContent)&&this.requestMeasure(),t&&this.docViewUpdate(),!r.empty)for(let u of this.state.facet(Ys))try{u(r)}catch(d){ye(this.state,d,"update listener")}(a||c)&&Promise.resolve().then(()=>{a&&this.state==a.startState&&this.dispatch(a),c&&!Zh(this,c)&&h.force&&pn(this.contentDOM,h.key,h.keyCode)})}setState(e){var t;if(this.updateState!=0)throw new Error("Calls to EditorView.setState are not allowed while an update is in progress");if(this.destroyed){this.viewState.state=e;return}this.updateState=2;let n=this.hasFocus;try{for(let r of this.plugins)r.destroy(this);this.measureRequests=[],this.viewState=new pr(this,e),this.plugins=e.facet(an).map(r=>new Gn(r)),this.pluginMap.clear();for(let r of this.plugins)r.update(this);this.docView.destroy(),this.docView=new cr(this),this.inputState.ensureHandlers(this.plugins),(t=this.inputState.mouseSelection)===null||t===void 0||t.destroy(),this.inputState.draggedContent=null,this.mountStyles(),this.updateAttrs(),this.bidiCache=[]}finally{this.updateState=0}n&&this.focus(),this.requestMeasure()}updatePlugins(e){let t=e.startState.facet(an),n=e.state.facet(an);if(t!=n){let r=[];for(let s of n){let o=t.indexOf(s);if(o<0)r.push(new Gn(s));else{let l=this.plugins[o];l.mustUpdate=e,r.push(l)}}for(let s of this.plugins)s.mustUpdate!=e&&s.destroy(this);this.plugins=r,this.pluginMap.clear()}else for(let r of this.plugins)r.mustUpdate=e;for(let r=0;r<this.plugins.length;r++)this.plugins[r].update(this);t!=n&&this.inputState.ensureHandlers(this.plugins)}docViewUpdate(){for(let e of this.plugins){let t=e.value;if(t&&t.docViewUpdate)try{t.docViewUpdate(this)}catch(n){ye(this.state,n,"doc view update listener")}}}measure(e=!0){if(this.destroyed)return;if(this.measureScheduled>-1&&this.win.cancelAnimationFrame(this.measureScheduled),this.observer.delayedAndroidKey){this.measureScheduled=-1,this.requestMeasure();return}this.measureScheduled=0,e&&this.observer.forceFlush();let t=null,n=this.viewState.scrollParent,r=this.viewState.getScrollOffset(),{scrollAnchorPos:s,scrollAnchorHeight:o,scaleY:l}=this.viewState;Math.abs(r-this.viewState.scrollOffset)>1&&(o=-1),this.viewState.scrollAnchorHeight=-1;try{for(let a=0;;a++){if(o<0){if(Th(n||this.win))s=-1,o=this.viewState.heightMap.height;else{let p=this.viewState.scrollAnchorAt(r);s=p.from,o=p.top}l=this.viewState.scaleY}this.updateState=1;let h=this.viewState.measure();if(!h&&!this.measureRequests.length&&this.viewState.scrollTarget==null)break;if(a>5){console.warn(this.measureRequests.length?"Measure loop restarted more than 5 times":"Viewport failed to stabilize");break}let c=[];h&4||([this.measureRequests,c]=[c,this.measureRequests]);let f=c.map(p=>{try{return p.read(this)}catch(m){return ye(this.state,m),ch}}),u=ar.create(this,this.state,[]),d=!1;u.flags|=h,t?t.flags|=h:t=u,this.updateState=2,u.empty||(this.updatePlugins(u),this.inputState.update(u),this.updateAttrs(),d=this.docView.update(u),d&&this.docViewUpdate());for(let p=0;p<c.length;p++)if(f[p]!=ch)try{let m=c[p];m.write&&m.write(f[p],this)}catch(m){ye(this.state,m)}if(d&&this.docView.updateSelection(!0),!u.viewportChanged&&this.measureRequests.length==0){if(this.viewState.editorHeight)if(this.viewState.scrollTarget){this.docView.scrollIntoView(this.viewState.scrollTarget),this.viewState.scrollTarget=null,o=-1;continue}else{let m=(s<0?this.viewState.heightMap.height:this.viewState.lineBlockAt(s).top)/this.viewState.scaleY-o/l;if((m>1||m<-1)&&(n==this.scrollDOM||this.hasFocus||Math.max(this.inputState.lastWheelEvent,this.inputState.lastTouchTime)>Date.now()-100)){r=r+m,C.ios&&this.inputState.lastIOSMomentumScroll>Date.now()-100?this.inputState.offsetContentBy(m,n):s<0?n?n.scrollTop=n.scrollHeight:this.win.scrollTo(0,1e9):n?n.scrollTop+=m:this.win.scrollBy(0,m),o=-1;continue}}break}}}finally{this.updateState=0,this.measureScheduled=-1}if(t&&!t.empty)for(let a of this.state.facet(Ys))a(t)}get themeClasses(){return Co+" "+(this.state.facet(So)?fc:cc)+" "+this.state.facet(Qi)}updateAttrs(){let e=fh(this,zh,{class:"cm-editor"+(this.hasFocus?" cm-focused ":" ")+this.themeClasses}),t={spellcheck:"false",autocorrect:"off",autocapitalize:"off",writingsuggestions:"false",translate:"no",contenteditable:this.state.facet(ot)?"true":"false",class:"cm-content",style:`${C.tabSize}: ${this.state.tabSize}`,role:"textbox","aria-multiline":"true"};this.state.readOnly&&(t["aria-readonly"]="true"),fh(this,Fo,t);let n=this.observer.ignore(()=>{let r=za(this.contentDOM,this.contentAttrs,t),s=za(this.dom,this.editorAttrs,e);return r||s});return this.editorAttrs=e,this.contentAttrs=t,n}showAnnouncements(e){let t=!0;for(let n of e)for(let r of n.effects)if(r.is(i.announce)){t&&(this.announceDOM.textContent="",this.win.clearTimeout(this.clearAnnouncement),this.clearAnnouncement=this.win.setTimeout(()=>{this.announceDOM.textContent=" "},200),t=!1);let s=this.announceDOM.appendChild(document.createElement("div"));s.textContent=r.value}}mountStyles(){this.styleModules=this.state.facet(qn);let e=this.state.facet(i.cspNonce);Ee.mount(this.root,this.styleModules.concat(mp).reverse(),e?{nonce:e}:void 0)}readMeasured(){if(this.updateState==2)throw new Error("Reading the editor layout isn't allowed during an update");this.updateState==0&&this.measureScheduled>-1&&this.measure(!1)}requestMeasure(e){if(this.measureScheduled<0&&(this.measureScheduled=this.win.requestAnimationFrame(()=>this.measure())),e){if(this.measureRequests.indexOf(e)>-1)return;if(e.key!=null){for(let t=0;t<this.measureRequests.length;t++)if(this.measureRequests[t].key===e.key){this.measureRequests[t]=e;return}}this.measureRequests.push(e)}}plugin(e){let t=this.pluginMap.get(e);return(t===void 0||t&&t.plugin!=e)&&this.pluginMap.set(e,t=this.plugins.find(n=>n.plugin==e)||null),t&&t.update(this).value}get documentTop(){return this.contentDOM.getBoundingClientRect().top+this.viewState.paddingTop}get documentPadding(){return{top:this.viewState.paddingTop,bottom:this.viewState.paddingBottom}}get scaleX(){return this.viewState.scaleX}get scaleY(){return this.viewState.scaleY}elementAtHeight(e){return this.readMeasured(),this.viewState.elementAtHeight(e)}lineBlockAtHeight(e){return this.readMeasured(),this.viewState.lineBlockAtHeight(e)}get viewportLineBlocks(){return this.viewState.viewportLines}lineBlockAt(e){return this.viewState.lineBlockAt(e)}get contentHeight(){return this.viewState.contentHeight}moveByChar(e,t,n){return _s(this,e,Ya(this,e,t,n))}moveByGroup(e,t){return _s(this,e,Ya(this,e,t,n=>Wd(this,e.head,n)))}visualLineSide(e,t){return t?b.cursor(e.to,1):b.cursor(e.from,-1)}moveToLineBoundary(e,t,n=!0){return Fd(this,e,t,n)}moveVertically(e,t,n){return _s(this,e,jd(this,e,t,n))}domAtPos(e,t=1){return this.docView.domAtPos(e,t)}posAtDOM(e,t=0){return this.docView.posFromDOM(e,t)}posAtCoords(e,t=!0){this.readMeasured();let n=oo(this,e,t);return n&&n.pos}posAndSideAtCoords(e,t=!0){return this.readMeasured(),oo(this,e,t)}coordsAtPos(e,t=1){this.readMeasured();let n=this.state.doc.lineAt(e),r=this.bidiSpans(n),s=r[Le.find(r,e-n.from,-1,t)];return n.length&&(e==n.from&&t<0||e==n.to&&t>0)&&s.dir!=this.textDirectionAt(n.from)&&(e==n.to?(e=n.from+s.from,t=1):(e=n.from+s.to,t=-1)),this.docView.coordsAt(e,t,s.dir==V.RTL)}coordsForChar(e){return this.readMeasured(),this.docView.coordsForChar(e)}get defaultCharacterWidth(){return this.viewState.heightOracle.charWidth}get defaultLineHeight(){return this.viewState.heightOracle.lineHeight}get textDirection(){return this.viewState.defaultTextDirection}textDirectionAt(e){return!this.state.facet(Hh)||e<this.viewport.from||e>this.viewport.to?this.textDirection:(this.readMeasured(),this.docView.textDirectionAt(e))}get lineWrapping(){return this.viewState.heightOracle.lineWrapping}bidiSpans(e){if(e.length>bp)return Lh(e.length);let t=this.textDirectionAt(e.from),n;for(let s of this.bidiCache)if(s.from==e.from&&s.dir==t&&(s.fresh||Ih(s.isolates,n=Ua(this,e))))return s.order;n||(n=Ua(this,e));let r=gd(e.text,t,n);return this.bidiCache.push(new mr(e.from,e.to,t,n,!0,r)),r}get hasFocus(){var e;return(this.dom.ownerDocument.hasFocus()||C.safari&&((e=this.inputState)===null||e===void 0?void 0:e.lastContextMenu)>Date.now()-3e4)&&this.root.activeElement==this.contentDOM}focus(){this.observer.ignore(()=>{Mh(this.contentDOM),this.docView.updateSelection()})}setRoot(e){this._root!=e&&(this._root=e,this.observer.setWindow((e.nodeType==9?e:e.ownerDocument).defaultView||window),this.mountStyles())}destroy(){this.root.activeElement==this.contentDOM&&this.contentDOM.blur();for(let e of this.plugins)e.destroy(this);this.plugins=[],this.inputState.destroy(),this.docView.destroy(),this.dom.remove(),this.observer.destroy(),this.win.clearTimeout(this.clearAnnouncement),this.measureScheduled>-1&&this.win.cancelAnimationFrame(this.measureScheduled),this.destroyed=!0}static scrollIntoView(e,t={}){var n,r,s,o;return Ui.of(new Un(typeof e=="number"?b.cursor(e):e,(n=t.y)!==null&&n!==void 0?n:"nearest",(r=t.x)!==null&&r!==void 0?r:"nearest",(s=t.yMargin)!==null&&s!==void 0?s:5,(o=t.xMargin)!==null&&o!==void 0?o:5))}scrollSnapshot(){let{scrollTop:e,scrollLeft:t}=this.scrollDOM,n=this.viewState.scrollAnchorAt(e);return Ui.of(new Un(b.cursor(n.from),"start","start",n.top-e,t,!0))}setTabFocusMode(e){e==null?this.inputState.tabFocusMode=this.inputState.tabFocusMode<0?0:-1:typeof e=="boolean"?this.inputState.tabFocusMode=e?0:-1:this.inputState.tabFocusMode!=0&&(this.inputState.tabFocusMode=Date.now()+e)}static domEventHandlers(e){return oe.define(()=>({}),{eventHandlers:e})}static domEventObservers(e){return oe.define(()=>({}),{eventObservers:e})}static theme(e,t){let n=Ee.newName(),r=[Qi.of(n),qn.of(Ao(`.${n}`,e))];return t&&t.dark&&r.push(So.of(!0)),r}static baseTheme(e){return _e.lowest(qn.of(Ao("."+Co,e,uc)))}static findFromDOM(e){var t;let n=e.querySelector(".cm-content"),r=n&&J.get(n)||J.get(e);return((t=r?.root)===null||t===void 0?void 0:t.view)||null}};T.styleModule=qn;T.inputHandler=Wh;T.clipboardInputFilter=No;T.clipboardOutputFilter=_o;T.scrollHandler=Vh;T.focusChangeEffect=jh;T.perLineTextDirection=Hh;T.exceptionSink=Fh;T.updateListener=Ys;T.editable=ot;T.mouseSelectionStyle=_h;T.dragMovesSelection=Nh;T.clickAddsSelectionRange=Ph;T.decorations=xr;T.blockWrappers=Kh;T.outerDecorations=Wo;T.atomicRanges=ri;T.bidiIsolatedRanges=$h;T.cursorScrollMargin=O.define({combine:i=>{let e=5,t=5;for(let n of i)typeof n=="number"?e=t=n:{x:e,y:t}=n;return{x:e,y:t}}});T.coveredMargins=Jh;T.scrollMargins=Gh;T.darkTheme=So;T.cspNonce=O.define({combine:i=>i.length?i[0]:""});T.contentAttributes=Fo;T.editorAttributes=zh;T.lineWrapping=T.contentAttributes.of({class:"cm-lineWrapping"});T.announce=R.define();var bp=4096,ch={},mr=class i{constructor(e,t,n,r,s,o){this.from=e,this.to=t,this.dir=n,this.isolates=r,this.fresh=s,this.order=o}static update(e,t){if(t.empty&&!e.some(s=>s.fresh))return e;let n=[],r=e.length?e[e.length-1].dir:V.LTR;for(let s=Math.max(0,e.length-10);s<e.length;s++){let o=e[s];o.dir==r&&!t.touchesRange(o.from,o.to)&&n.push(new i(t.mapPos(o.from,1),t.mapPos(o.to,-1),o.dir,o.isolates,!1,o.order))}return n}};function fh(i,e,t){for(let n=i.state.facet(e),r=n.length-1;r>=0;r--){let s=n[r],o=typeof s=="function"?s(i):s;o&&Qn(o,t)}return t}var xp=C.mac?"mac":C.windows?"win":C.linux?"linux":"key";function kp(i,e){let t=i.split(/-(?!$)/),n=t[t.length-1];n=="Space"&&(n=" ");let r,s,o,l;for(let a=0;a<t.length-1;++a){let h=t[a];if(/^(cmd|meta|m)$/i.test(h))l=!0;else if(/^a(lt)?$/i.test(h))r=!0;else if(/^(c|ctrl|control)$/i.test(h))s=!0;else if(/^s(hift)?$/i.test(h))o=!0;else if(/^mod$/i.test(h))e=="mac"?l=!0:s=!0;else throw new Error("Unrecognized modifier name: "+h)}return r&&(n="Alt-"+n),s&&(n="Ctrl-"+n),l&&(n="Meta-"+n),o&&(n="Shift-"+n),n}function Zi(i,e,t){return e.altKey&&(i="Alt-"+i),e.ctrlKey&&(i="Ctrl-"+i),e.metaKey&&(i="Meta-"+i),t!==!1&&e.shiftKey&&(i="Shift-"+i),i}var vp=_e.default(T.domEventHandlers({keydown(i,e){return mc(dc(e.state),i,e,"editor")}})),si=O.define({enables:vp}),uh=new WeakMap;function dc(i){let e=i.facet(si),t=uh.get(e);return t||uh.set(e,t=Sp(e.reduce((n,r)=>n.concat(r),[]))),t}function pc(i,e,t){return mc(dc(i.state),e,i,t)}var pt=null,wp=4e3;function Sp(i,e=xp){let t=Object.create(null),n=Object.create(null),r=(o,l)=>{let a=n[o];if(a==null)n[o]=l;else if(a!=l)throw new Error("Key binding "+o+" is used both as a regular binding and as a multi-stroke prefix")},s=(o,l,a,h,c)=>{var f,u;let d=t[o]||(t[o]=Object.create(null)),p=l.split(/ (?!$)/).map(y=>kp(y,e));for(let y=1;y<p.length;y++){let w=p.slice(0,y).join(" ");r(w,!0),d[w]||(d[w]={preventDefault:!0,stopPropagation:!1,run:[x=>{let D=pt={view:x,prefix:w,scope:o};return setTimeout(()=>{pt==D&&(pt=null)},wp),!0}]})}let m=p.join(" ");r(m,!1);let g=d[m]||(d[m]={preventDefault:!1,stopPropagation:!1,run:((u=(f=d._any)===null||f===void 0?void 0:f.run)===null||u===void 0?void 0:u.slice())||[]});a&&g.run.push(a),h&&(g.preventDefault=!0),c&&(g.stopPropagation=!0)};for(let o of i){let l=o.scope?o.scope.split(" "):["editor"];if(o.any)for(let h of l){let c=t[h]||(t[h]=Object.create(null));c._any||(c._any={preventDefault:!1,stopPropagation:!1,run:[]});let{any:f}=o;for(let u in c)c[u].run.push(d=>f(d,Oo))}let a=o[e]||o.key;if(a)for(let h of l)s(h,a,o.run,o.preventDefault,o.stopPropagation),o.shift&&s(h,"Shift-"+a,o.shift,o.preventDefault,o.stopPropagation)}return t}var Oo=null;function mc(i,e,t,n){Oo=e;let r=Wa(e),s=ue(r,0),o=Ae(s)==r.length&&r!=" ",l="",a=!1,h=!1,c=!1;pt&&pt.view==t&&pt.scope==n&&(l=pt.prefix+" ",nc.indexOf(e.keyCode)<0&&(h=!0,pt=null));let f=new Set,u=g=>{if(g){for(let y of g.run)if(!f.has(y)&&(f.add(y),y(t)))return g.stopPropagation&&(c=!0),!0;g.preventDefault&&(g.stopPropagation&&(c=!0),h=!0)}return!1},d=i[n],p,m;return d&&(u(d[l+Zi(r,e,!o)])?a=!0:o&&(e.altKey||e.metaKey||e.ctrlKey)&&!(C.windows&&e.ctrlKey&&e.altKey)&&!(C.mac&&e.altKey&&!(e.ctrlKey||e.metaKey))&&(p=st[e.keyCode])&&p!=r?(u(d[l+Zi(p,e,!0)])||e.shiftKey&&(m=on[e.keyCode])!=r&&m!=p&&u(d[l+Zi(m,e,!1)]))&&(a=!0):o&&e.shiftKey&&u(d[l+Zi(r,e,!0)])&&(a=!0),!a&&u(d._any)&&(a=!0)),h&&(a=!0),a&&c&&e.stopPropagation(),Oo=null,a}var dh=!C.ios;var Cp=C.gecko&&C.gecko_version==153?"#ffffff01":"transparent",h1=_e.highest(T.theme({".cm-line":{...dh?{"& ::selection, &::selection":{backgroundColor:`${Cp} !important`}}:{},caretColor:"transparent !important"},".cm-content":{caretColor:"transparent !important","& :focus":{caretColor:"initial !important",...dh?{"&::selection, & ::selection":{backgroundColor:"Highlight !important"}}:{}}}}));var c1=/x/.unicode!=null?"gu":"g";function gc(){return Mp}var Ap=P.line({class:"cm-activeLine"}),Mp=oe.fromClass(class{constructor(i){this.decorations=this.getDeco(i)}update(i){(i.docChanged||i.selectionSet)&&(this.decorations=this.getDeco(i.view))}getDeco(i){let e=-1,t=[];for(let n of i.state.selection.ranges){let r=i.lineBlockAt(n.head);r.from>e&&(t.push(Ap.range(r.from)),e=r.from)}return P.set(t)}},{decorations:i=>i.decorations});var Vn="-10000px",Do=class{constructor(e,t,n,r){this.facet=t,this.createTooltipView=n,this.removeTooltipView=r,this.input=e.state.facet(t),this.tooltips=this.input.filter(o=>o);let s=null;this.tooltipViews=this.tooltips.map(o=>s=n(o,s))}update(e,t){var n;let r=e.state.facet(this.facet),s=r.filter(a=>a);if(r===this.input){for(let a of this.tooltipViews)a.update&&a.update(e);return!1}let o=[],l=t?[]:null;for(let a=0;a<s.length;a++){let h=s[a],c=-1;if(h){for(let f=0;f<this.tooltips.length;f++){let u=this.tooltips[f];u&&u.create==h.create&&(c=f)}if(c<0)o[a]=this.createTooltipView(h,a?o[a-1]:null),l&&(l[a]=!!h.above);else{let f=o[a]=this.tooltipViews[c];l&&(l[a]=t[c]),f.update&&f.update(e)}}}for(let a of this.tooltipViews)o.indexOf(a)<0&&(this.removeTooltipView(a),(n=a.destroy)===null||n===void 0||n.call(a));return t&&(l.forEach((a,h)=>t[h]=a),t.length=l.length),this.input=r,this.tooltips=s,this.tooltipViews=o,!0}};function yc(i){let e=i.dom.ownerDocument.documentElement,t=e.clientWidth,n=getComputedStyle(e);if(!/stable/.test(n.scrollbarGutter||""))return{left:0,right:t};let r=e.getBoundingClientRect(),s=i.win.scrollX;return{left:Math.max(0,r.left+s-parseFloat(n.marginLeft)),right:Math.min(t,r.right+s+parseFloat(n.marginRight))}}function Tp(i){let{left:e,right:t}=yc(i);return{top:0,left:e,right:t,bottom:i.dom.ownerDocument.documentElement.clientHeight}}var Ws=O.define({combine:i=>{var e,t,n;return{position:C.ios?"absolute":((e=i.find(r=>r.position))===null||e===void 0?void 0:e.position)||"fixed",parent:((t=i.find(r=>r.parent))===null||t===void 0?void 0:t.parent)||null,tooltipSpace:((n=i.find(r=>r.tooltipSpace))===null||n===void 0?void 0:n.tooltipSpace)||Tp}}}),ph=new WeakMap,bc=oe.fromClass(class{constructor(i){this.view=i,this.above=[],this.inView=!0,this.madeAbsolute=!1,this.lastTransaction=0,this.measureTimeout=-1;let e=i.state.facet(Ws);this.position=e.position,this.parent=e.parent,this.classes=i.themeClasses,this.createContainer(),this.measureReq={read:this.readMeasure.bind(this),write:this.writeMeasure.bind(this),key:this},this.resizeObserver=typeof ResizeObserver=="function"?new ResizeObserver(()=>this.measureSoon()):null,this.manager=new Do(i,oi,(t,n)=>this.createTooltip(t,n),t=>{this.resizeObserver&&this.resizeObserver.unobserve(t.dom),t.dom.remove()}),this.above=this.manager.tooltips.map(t=>!!t.above),this.intersectionObserver=typeof IntersectionObserver=="function"?new IntersectionObserver(t=>{Date.now()>this.lastTransaction-50&&t.length>0&&t[t.length-1].intersectionRatio<1&&this.measureSoon()},{threshold:[1]}):null,this.observeIntersection(),i.win.addEventListener("resize",this.measureSoon=this.measureSoon.bind(this)),this.maybeMeasure()}createContainer(){this.parent?(this.container=document.createElement("div"),this.container.style.position="relative",this.container.className=this.view.themeClasses,this.parent.appendChild(this.container)):this.container=this.view.dom}observeIntersection(){if(this.intersectionObserver){this.intersectionObserver.disconnect();for(let i of this.manager.tooltipViews)this.intersectionObserver.observe(i.dom)}}measureSoon(){this.measureTimeout<0&&(this.measureTimeout=setTimeout(()=>{this.measureTimeout=-1,this.maybeMeasure()},50))}update(i){i.transactions.length&&(this.lastTransaction=Date.now());let e=this.manager.update(i,this.above);e&&this.observeIntersection();let t=e||i.geometryChanged,n=i.state.facet(Ws);if(n.position!=this.position&&!this.madeAbsolute){this.position=n.position;for(let r of this.manager.tooltipViews)r.dom.style.position=this.position;t=!0}if(n.parent!=this.parent){this.parent&&this.container.remove(),this.parent=n.parent,this.createContainer();for(let r of this.manager.tooltipViews)this.container.appendChild(r.dom);t=!0}else this.parent&&this.view.themeClasses!=this.classes&&(this.classes=this.container.className=this.view.themeClasses);t&&this.maybeMeasure()}createTooltip(i,e){let t=i.create(this.view),n=e?e.dom:null;if(t.dom.classList.add("cm-tooltip"),i.arrow&&!t.dom.querySelector(".cm-tooltip > .cm-tooltip-arrow")){let r=document.createElement("div");r.className="cm-tooltip-arrow",t.dom.appendChild(r)}return t.dom.style.position=this.position,t.dom.style.top=Vn,t.dom.style.left="0px",this.container.insertBefore(t.dom,n),t.mount&&t.mount(this.view),this.resizeObserver&&this.resizeObserver.observe(t.dom),t}destroy(){var i,e,t;this.view.win.removeEventListener("resize",this.measureSoon);for(let n of this.manager.tooltipViews)n.dom.remove(),(i=n.destroy)===null||i===void 0||i.call(n);this.parent&&this.container.remove(),(e=this.resizeObserver)===null||e===void 0||e.disconnect(),(t=this.intersectionObserver)===null||t===void 0||t.disconnect(),clearTimeout(this.measureTimeout)}readMeasure(){let i=1,e=1,t=!1,n=0;if(this.position=="fixed"&&this.manager.tooltipViews.length){let{dom:r}=this.manager.tooltipViews[0];if(C.safari){if(r.style.top==Vn&&r.style.left=="0px"){let s=r.getBoundingClientRect();t=Math.abs(s.top+1e4)>1||Math.abs(s.left)>1}}else t=!!r.offsetParent&&r.offsetParent!=this.container.ownerDocument.body}if(t||this.position=="absolute")if(this.parent){let r=this.parent.getBoundingClientRect();r.width&&r.height&&(i=r.width/this.parent.offsetWidth,e=r.height/this.parent.offsetHeight)}else({scaleX:i,scaleY:e}=this.view.viewState);else n=yc(this.view).left;return{visible:Ro(this.view.scrollDOM.getBoundingClientRect(),jo(this.view)),parent:this.parent?this.container.getBoundingClientRect():this.view.dom.getBoundingClientRect(),pos:this.manager.tooltips.map((r,s)=>{let o=this.manager.tooltipViews[s];return o.getCoords?o.getCoords(r.pos):this.view.coordsAtPos(r.pos)}),size:this.manager.tooltipViews.map(({dom:r})=>r.getBoundingClientRect()),space:this.view.state.facet(Ws).tooltipSpace(this.view),scaleX:i,scaleY:e,makeAbsolute:t,fixedLeft:n}}writeMeasure(i){var e;if(i.makeAbsolute){this.madeAbsolute=!0,this.position="absolute";for(let l of this.manager.tooltipViews)l.dom.style.position="absolute"}let{visible:t,space:n,scaleX:r,scaleY:s}=i,o=[];for(let l=0;l<this.manager.tooltips.length;l++){let a=this.manager.tooltips[l],h=this.manager.tooltipViews[l],{dom:c}=h,f=i.pos[l],u=i.size[l];if(!f||a.clip!==!1&&(f.bottom<=Math.max(t.top,n.top)||f.top>=Math.min(t.bottom,n.bottom)||f.right<Math.max(t.left,n.left)-.1||f.left>Math.min(t.right,n.right)+.1)){c.style.top=Vn;continue}let d=a.arrow?h.dom.querySelector(".cm-tooltip-arrow"):null,p=d?7:0,m=u.right-u.left,g=(e=ph.get(h))!==null&&e!==void 0?e:u.bottom-u.top,y=h.offset||Dp,w=this.view.textDirection==V.LTR,x=u.width>n.right-n.left?w?n.left:n.right-u.width:w?Math.max(n.left,Math.min(f.left-(d?14:0)+y.x,n.right-m)):Math.min(Math.max(n.left,f.left-m+(d?14:0)-y.x),n.right-m),D=this.above[l];!a.strictSide&&(D?f.top-g-p-y.y<n.top:f.bottom+g+p+y.y>n.bottom)&&D==n.bottom-f.bottom>f.top-n.top&&(D=this.above[l]=!D);let M=(D?f.top-n.top:n.bottom-f.bottom)-p;if(M<g&&h.resize!==!1){if(M<this.view.defaultLineHeight){c.style.top=Vn;continue}ph.set(h,g),c.style.height=(g=M)/s+"px"}else c.style.height&&(c.style.height="");let S=D?f.top-g-p-y.y:f.bottom+p+y.y,v=x+m;if(h.overlap!==!0)for(let I of o)I.left<v&&I.right>x&&I.top<S+g&&I.bottom>S&&(S=D?I.top-g-2-p:I.bottom+p+2);if(this.position=="absolute"?(c.style.top=(S-i.parent.top)/s+"px",mh(c,(x-i.parent.left)/r)):(c.style.top=S/s+"px",mh(c,(x-i.fixedLeft)/r)),d){let I=f.left+(w?y.x:-y.x)-(x+14-7);d.style.left=I/r+"px"}h.overlap!==!0&&o.push({left:x,top:S,right:v,bottom:S+g}),c.classList.toggle("cm-tooltip-above",D),c.classList.toggle("cm-tooltip-below",!D),h.positioned&&h.positioned(i.space)}}maybeMeasure(){if(this.manager.tooltips.length&&(this.view.inView&&this.view.requestMeasure(this.measureReq),this.inView!=this.view.inView&&(this.inView=this.view.inView,!this.inView)))for(let i of this.manager.tooltipViews)i.dom.style.top=Vn}},{eventObservers:{scroll(){this.maybeMeasure()}}});function mh(i,e){let t=parseInt(i.style.left,10);(isNaN(t)||Math.abs(e-t)>1)&&(i.style.left=e+"px")}var Op=T.baseTheme({".cm-tooltip":{zIndex:500,boxSizing:"border-box"},"&light .cm-tooltip":{border:"1px solid #bbb",backgroundColor:"#f5f5f5"},"&light .cm-tooltip-section:not(:first-child)":{borderTop:"1px solid #bbb"},"&dark .cm-tooltip":{backgroundColor:"#333338",color:"white"},".cm-tooltip-arrow":{height:"7px",width:"14px",position:"absolute",zIndex:-1,overflow:"hidden","&:before, &:after":{content:"''",position:"absolute",width:0,height:0,borderLeft:"7px solid transparent",borderRight:"7px solid transparent"},".cm-tooltip-above &":{bottom:"-7px","&:before":{borderTop:"7px solid #bbb"},"&:after":{borderTop:"7px solid #f5f5f5",bottom:"1px"}},".cm-tooltip-below &":{top:"-7px","&:before":{borderBottom:"7px solid #bbb"},"&:after":{borderBottom:"7px solid #f5f5f5",top:"1px"}}},"&dark .cm-tooltip .cm-tooltip-arrow":{"&:before":{borderTopColor:"#333338",borderBottomColor:"#333338"},"&:after":{borderTopColor:"transparent",borderBottomColor:"transparent"}}}),Dp={x:0,y:0},oi=O.define({enables:[bc,Op]});function Vo(i,e){let t=i.plugin(bc);if(!t)return null;let n=t.manager.tooltips.indexOf(e);return n<0?null:t.manager.tooltipViews[n]}var gh=O.define({combine(i){let e,t;for(let n of i)e=e||n.topContainer,t=t||n.bottomContainer;return{topContainer:e,bottomContainer:t}}});function vr(i,e){let t=i.plugin(xc),n=t?t.specs.indexOf(e):-1;return n>-1?t.panels[n]:null}var xc=oe.fromClass(class{constructor(i){this.input=i.state.facet(ii),this.specs=this.input.filter(t=>t),this.panels=this.specs.map(t=>t(i));let e=i.state.facet(gh);this.top=new cn(i,!0,e.topContainer),this.bottom=new cn(i,!1,e.bottomContainer),this.top.sync(this.panels.filter(t=>t.top)),this.bottom.sync(this.panels.filter(t=>!t.top));for(let t of this.panels)t.dom.classList.add("cm-panel"),t.mount&&t.mount()}update(i){let e=i.state.facet(gh);this.top.container!=e.topContainer&&(this.top.sync([]),this.top=new cn(i.view,!0,e.topContainer)),this.bottom.container!=e.bottomContainer&&(this.bottom.sync([]),this.bottom=new cn(i.view,!1,e.bottomContainer)),this.top.syncClasses(),this.bottom.syncClasses();let t=i.state.facet(ii);if(t!=this.input){let n=t.filter(a=>a),r=[],s=[],o=[],l=[];for(let a of n){let h=this.specs.indexOf(a),c;h<0?(c=a(i.view),l.push(c)):(c=this.panels[h],c.update&&c.update(i)),r.push(c),(c.top?s:o).push(c)}this.specs=n,this.panels=r,this.top.sync(s),this.bottom.sync(o);for(let a of l)a.dom.classList.add("cm-panel"),a.mount&&a.mount()}else for(let n of this.panels)n.update&&n.update(i)}destroy(){this.top.sync([]),this.bottom.sync([])}},{provide:i=>T.coveredMargins.of(e=>{let t=e.plugin(i);if(!t)return null;let n,r,s;return t.top.dom&&!t.top.container&&(n=t.top.dom.getBoundingClientRect().bottom,s=t.top.dom),t.bottom.dom&&!t.bottom.container&&(r=t.bottom.dom.getBoundingClientRect().top,s=t.bottom.dom),s?{top:n,bottom:r,elt:s}:null})}),cn=class{constructor(e,t,n){this.view=e,this.top=t,this.container=n,this.dom=void 0,this.classes="",this.panels=[],this.syncClasses()}sync(e){for(let t of this.panels)t.destroy&&e.indexOf(t)<0&&t.destroy();this.panels=e,this.syncDOM()}syncDOM(){if(this.panels.length==0){this.dom&&(this.dom.remove(),this.dom=void 0);return}if(!this.dom){this.dom=document.createElement("div"),this.dom.className=this.top?"cm-panels cm-panels-top":"cm-panels cm-panels-bottom";let t=this.container||this.view.dom;t.insertBefore(this.dom,this.top?t.firstChild:null)}let e=this.dom.firstChild;for(let t of this.panels)if(t.dom.parentNode==this.dom){for(;e!=t.dom;)e=yh(e);e=e.nextSibling}else this.dom.insertBefore(t.dom,e);for(;e;)e=yh(e)}syncClasses(){if(!(!this.container||this.classes==this.view.themeClasses)){for(let e of this.classes.split(" "))e&&this.container.classList.remove(e);for(let e of(this.classes=this.view.themeClasses).split(" "))e&&this.container.classList.add(e)}}};function yh(i){let e=i.nextSibling;return i.remove(),e}var ii=O.define({enables:xc});function kc(i,e){let t,n=new Promise(o=>t=o),r=o=>Ep(o,e,t);i.state.field(nr,!1)?i.dispatch({effects:wc.of(r)}):i.dispatch({effects:R.appendConfig.of(nr.init(()=>[r]))});let s=Sc.of(r);return{close:s,result:n.then(o=>((i.win.queueMicrotask||(a=>i.win.setTimeout(a,10)))(()=>{i.state.field(nr).indexOf(r)>-1&&i.dispatch({effects:s})}),o))}}function vc(i,e){let t=i.state.field(nr,!1)||[];for(let n of t){let r=vr(i,n);if(r&&r.dom.classList.contains(e))return r}return null}var nr=te.define({create(){return[]},update(i,e){for(let t of e.effects)t.is(wc)?i=[t.value].concat(i):t.is(Sc)&&(i=i.filter(n=>n!=t.value));return i},provide:i=>ii.computeN([i],e=>e.field(i))}),wc=R.define(),Sc=R.define();function Ep(i,e,t){let n=e.content?e.content(i,()=>l(null)):null;if(!n){if(n=ee("form"),e.input){let a=ee("input",e.input);/^(text|password|number|email|tel|url)$/.test(a.type)&&a.classList.add("cm-textfield"),a.name||(a.name="input"),n.appendChild(ee("label",(e.label||"")+": ",a))}else n.appendChild(document.createTextNode(e.label||""));n.appendChild(document.createTextNode(" ")),n.appendChild(ee("button",{class:"cm-button",type:"submit"},e.submitLabel||"OK"))}let r=n.nodeName=="FORM"?[n]:n.querySelectorAll("form");for(let a=0;a<r.length;a++){let h=r[a];h.addEventListener("keydown",c=>{c.keyCode==27?(c.preventDefault(),l(null)):c.keyCode==13&&(c.preventDefault(),l(h))}),h.addEventListener("submit",c=>{c.preventDefault(),l(h)})}let s=ee("div",n,ee("button",{onclick:()=>l(null),"aria-label":i.state.phrase("close"),class:"cm-dialog-close",type:"button"},["×"]));e.class&&(s.className=e.class),s.classList.add("cm-dialog");let o=typeof e.focus=="string"?n.querySelector(e.focus):e.focus?n.querySelector("input")||n.querySelector("button"):null;function l(a){s.contains(s.ownerDocument.activeElement)&&i.focus(),t(a)}return{dom:s,top:e.top,mount:()=>{o&&("select"in o?o.select():"focus"in o&&o.focus())},destroy:()=>t(null)}}var He=class extends De{compare(e){return this==e||this.constructor==e.constructor&&this.eq(e)}eq(e){return!1}destroy(e){}};He.prototype.elementClass="";He.prototype.toDOM=void 0;He.prototype.mapMode=fe.TrackBefore;He.prototype.startSide=He.prototype.endSide=-1;He.prototype.point=!0;var ir=O.define(),Bp=O.define();var rr=O.define();var Eo=O.define({combine:i=>i.some(e=>e)});function Ip(i){let e=[Lp];return i&&i.fixed===!1&&e.push(Eo.of(!0)),e}var Lp=oe.fromClass(class{constructor(i){this.view=i,this.domAfter=null,this.prevViewport=i.viewport,this.dom=document.createElement("div"),this.dom.className="cm-gutters cm-gutters-before",this.dom.setAttribute("aria-hidden","true"),this.dom.style.minHeight=this.view.contentHeight/this.view.scaleY+"px",this.gutters=i.state.facet(rr).map(e=>new gr(i,e)),this.fixed=!i.state.facet(Eo);for(let e of this.gutters)e.config.side=="after"?this.getDOMAfter().appendChild(e.dom):this.dom.appendChild(e.dom);this.fixed&&(this.dom.style.position="sticky"),this.syncGutters(!1),i.scrollDOM.insertBefore(this.dom,i.contentDOM)}getDOMAfter(){return this.domAfter||(this.domAfter=document.createElement("div"),this.domAfter.className="cm-gutters cm-gutters-after",this.domAfter.setAttribute("aria-hidden","true"),this.domAfter.style.minHeight=this.view.contentHeight/this.view.scaleY+"px",this.domAfter.style.position=this.fixed?"sticky":"",this.view.scrollDOM.appendChild(this.domAfter)),this.domAfter}update(i){if(this.updateGutters(i)){let e=this.prevViewport,t=i.view.viewport,n=Math.min(e.to,t.to)-Math.max(e.from,t.from);this.syncGutters(n<(t.to-t.from)*.8)}if(i.geometryChanged){let e=this.view.contentHeight/this.view.scaleY+"px";this.dom.style.minHeight=e,this.domAfter&&(this.domAfter.style.minHeight=e)}this.view.state.facet(Eo)!=!this.fixed&&(this.fixed=!this.fixed,this.dom.style.position=this.fixed?"sticky":"",this.domAfter&&(this.domAfter.style.position=this.fixed?"sticky":"")),this.prevViewport=i.view.viewport}syncGutters(i){let e=this.dom.nextSibling;i&&(this.dom.remove(),this.domAfter&&this.domAfter.remove());let t=F.iter(this.view.state.facet(ir),this.view.viewport.from),n=[],r=this.gutters.map(s=>new Io(s,this.view.viewport,-this.view.documentPadding.top));for(let s of this.view.viewportLineBlocks)if(n.length&&(n=[]),Array.isArray(s.type)){let o=!0;for(let l of s.type)if(l.type==ve.Text&&o){Bo(t,n,l.from);for(let a of r)a.line(this.view,l,n);o=!1}else if(l.widget)for(let a of r)a.widget(this.view,l)}else if(s.type==ve.Text){Bo(t,n,s.from);for(let o of r)o.line(this.view,s,n)}else if(s.widget)for(let o of r)o.widget(this.view,s);for(let s of r)s.finish();i&&(this.view.scrollDOM.insertBefore(this.dom,e),this.domAfter&&this.view.scrollDOM.appendChild(this.domAfter))}updateGutters(i){let e=i.startState.facet(rr),t=i.state.facet(rr),n=i.docChanged||i.heightChanged||i.viewportChanged||!F.eq(i.startState.facet(ir),i.state.facet(ir),i.view.viewport.from,i.view.viewport.to);if(e==t)for(let r of this.gutters)r.update(i)&&(n=!0);else{n=!0;let r=[];for(let s of t){let o=e.indexOf(s);o<0?r.push(new gr(this.view,s)):(this.gutters[o].update(i),r.push(this.gutters[o]))}for(let s of this.gutters)s.dom.remove(),r.indexOf(s)<0&&s.destroy();for(let s of r)s.config.side=="after"?this.getDOMAfter().appendChild(s.dom):this.dom.appendChild(s.dom);this.gutters=r}return n}destroy(){for(let i of this.gutters)i.destroy();this.dom.remove(),this.domAfter&&this.domAfter.remove()}},{provide:i=>T.coveredMargins.of(e=>{var t;let n=e.plugin(i);if(!n||n.gutters.length==0||!n.fixed)return null;let r=n.dom.getBoundingClientRect(),s=(t=n.domAfter)===null||t===void 0?void 0:t.getBoundingClientRect();return e.textDirection==V.LTR?{left:r.right,right:s?.left,elt:n.dom}:{right:r.left,left:s?.right,elt:n.dom}})});function bh(i){return Array.isArray(i)?i:[i]}function Bo(i,e,t){for(;i.value&&i.from<=t;)i.from==t&&e.push(i.value),i.next()}var Io=class{constructor(e,t,n){this.gutter=e,this.height=n,this.i=0,this.cursor=F.iter(e.markers,t.from)}addElement(e,t,n){let{gutter:r}=this,s=(t.top-this.height)/e.scaleY,o=t.height/e.scaleY;if(this.i==r.elements.length){let l=new yr(e,o,s,n);r.elements.push(l),r.dom.appendChild(l.dom)}else r.elements[this.i].update(e,o,s,n);this.height=t.bottom,this.i++}line(e,t,n){let r=[];Bo(this.cursor,r,t.from),n.length&&(r=r.concat(n));let s=this.gutter.config.lineMarker(e,t,r);s&&r.unshift(s);let o=this.gutter;r.length==0&&!o.config.renderEmptyElements||this.addElement(e,t,r)}widget(e,t){let n=this.gutter.config.widgetMarker(e,t.widget,t),r=n?[n]:null;for(let s of e.state.facet(Bp)){let o=s(e,t.widget,t);o&&(r||(r=[])).push(o)}r&&this.addElement(e,t,r)}finish(){let e=this.gutter;for(;e.elements.length>this.i;){let t=e.elements.pop();e.dom.removeChild(t.dom),t.destroy()}}},gr=class{constructor(e,t){this.view=e,this.config=t,this.elements=[],this.spacer=null,this.dom=document.createElement("div"),this.dom.className="cm-gutter"+(this.config.class?" "+this.config.class:"");for(let n in t.domEventHandlers)this.dom.addEventListener(n,r=>{let s=r.target,o;if(s!=this.dom&&this.dom.contains(s)){for(;s.parentNode!=this.dom;)s=s.parentNode;let a=s.getBoundingClientRect();o=(a.top+a.bottom)/2}else o=r.clientY;let l=e.lineBlockAtHeight(o-e.documentTop);t.domEventHandlers[n](e,l,r)&&r.preventDefault()});this.markers=bh(t.markers(e)),t.initialSpacer&&(this.spacer=new yr(e,0,0,[t.initialSpacer(e)]),this.dom.appendChild(this.spacer.dom),this.spacer.dom.style.cssText+="visibility: hidden; pointer-events: none")}update(e){let t=this.markers;if(this.markers=bh(this.config.markers(e.view)),this.spacer&&this.config.updateSpacer){let r=this.config.updateSpacer(this.spacer.markers[0],e);r!=this.spacer.markers[0]&&this.spacer.update(e.view,0,0,[r])}let n=e.view.viewport;return!F.eq(this.markers,t,n.from,n.to)||(this.config.lineMarkerChange?this.config.lineMarkerChange(e):!1)}destroy(){for(let e of this.elements)e.destroy()}},yr=class{constructor(e,t,n,r){this.height=-1,this.above=0,this.markers=[],this.dom=document.createElement("div"),this.dom.className="cm-gutterElement",this.update(e,t,n,r)}update(e,t,n,r){this.height!=t&&(this.height=t,this.dom.style.height=t+"px"),this.above!=n&&(this.dom.style.marginTop=(this.above=n)?n+"px":""),Rp(this.markers,r)||this.setMarkers(e,r)}setMarkers(e,t){let n="cm-gutterElement",r=this.dom.firstChild;for(let s=0,o=0;;){let l=o,a=s<t.length?t[s++]:null,h=!1;if(a){let c=a.elementClass;c&&(n+=" "+c);for(let f=o;f<this.markers.length;f++)if(this.markers[f].compare(a)){l=f,h=!0;break}}else l=this.markers.length;for(;o<l;){let c=this.markers[o++];if(c.toDOM){c.destroy(r);let f=r.nextSibling;r.remove(),r=f}}if(!a)break;a.toDOM&&(h?r=r.nextSibling:this.dom.insertBefore(a.toDOM(e),r)),h&&o++}this.dom.className=n,this.markers=t}destroy(){this.setMarkers(null,[])}};function Rp(i,e){if(i.length!=e.length)return!1;for(let t=0;t<i.length;t++)if(!i[t].compare(e[t]))return!1;return!0}var Pp=O.define(),Np=O.define(),fn=O.define({combine(i){return Je(i,{formatNumber:String,domEventHandlers:{}},{domEventHandlers(e,t){let n=Object.assign({},e);for(let r in t){let s=n[r],o=t[r];n[r]=s?(l,a,h)=>s(l,a,h)||o(l,a,h):o}return n}})}}),Xn=class extends He{constructor(e){super(),this.number=e}eq(e){return this.number==e.number}toDOM(){return document.createTextNode(this.number)}};function js(i,e){return i.state.facet(fn).formatNumber(e,i.state)}var _p=rr.compute([fn],i=>({class:"cm-lineNumbers",renderEmptyElements:!1,markers(e){return e.state.facet(Pp)},lineMarker(e,t,n){return n.some(r=>r.toDOM)?null:new Xn(js(e,e.state.doc.lineAt(t.from).number))},widgetMarker:(e,t,n)=>{for(let r of e.state.facet(Np)){let s=r(e,t,n);if(s)return s}return null},lineMarkerChange:e=>e.startState.facet(fn)!=e.state.facet(fn),initialSpacer(e){return new Xn(js(e,xh(e.state.doc.lines)))},updateSpacer(e,t){let n=js(t.view,xh(t.view.state.doc.lines));return n==e.number?e:new Xn(n)},domEventHandlers:i.facet(fn).domEventHandlers,side:"before"}));function Cc(i={}){return[fn.of(i),Ip(),_p]}function xh(i){let e=9;for(;e<i;)e=e*10+9;return e}var Fp=new class extends He{constructor(){super(...arguments),this.elementClass="cm-activeLineGutter"}},Wp=ir.compute(["selection"],i=>{let e=[],t=-1;for(let n of i.selection.ranges){let r=i.doc.lineAt(n.head).from;r>t&&(t=r,e.push(Fp.range(r)))}return F.of(e)});function Ac(){return Wp}var jp=0,li=class{constructor(e,t){this.from=e,this.to=t}},L=class{constructor(e={}){this.id=jp++,this.perNode=!!e.perNode,this.deserialize=e.deserialize||(()=>{throw new Error("This node type doesn't define a deserialize function")}),this.combine=e.combine||null}add(e){if(this.perNode)throw new RangeError("Can't add per-node props to node types");return typeof e!="function"&&(e=be.match(e)),t=>{let n=e(t);return n===void 0?null:[this,n]}}};L.closedBy=new L({deserialize:i=>i.split(" ")});L.openedBy=new L({deserialize:i=>i.split(" ")});L.group=new L({deserialize:i=>i.split(" ")});L.isolate=new L({deserialize:i=>{if(i&&i!="rtl"&&i!="ltr"&&i!="auto")throw new RangeError("Invalid value for isolate: "+i);return i||"auto"}});L.contextHash=new L({perNode:!0});L.lookAhead=new L({perNode:!0});L.mounted=new L({perNode:!0});var Wt=class{constructor(e,t,n,r=!1){this.tree=e,this.overlay=t,this.parser=n,this.bracketed=r}static get(e){return e&&e.props&&e.props[L.mounted.id]}},Hp=Object.create(null),be=class i{constructor(e,t,n,r=0){this.name=e,this.props=t,this.id=n,this.flags=r}static define(e){let t=e.props&&e.props.length?Object.create(null):Hp,n=(e.top?1:0)|(e.skipped?2:0)|(e.error?4:0)|(e.name==null?8:0),r=new i(e.name||"",t,e.id,n);if(e.props){for(let s of e.props)if(Array.isArray(s)||(s=s(r)),s){if(s[0].perNode)throw new RangeError("Can't store a per-node prop on a node type");t[s[0].id]=s[1]}}return r}prop(e){return this.props[e.id]}get isTop(){return(this.flags&1)>0}get isSkipped(){return(this.flags&2)>0}get isError(){return(this.flags&4)>0}get isAnonymous(){return(this.flags&8)>0}is(e){if(typeof e=="string"){if(this.name==e)return!0;let t=this.prop(L.group);return t?t.indexOf(e)>-1:!1}return this.id==e}static match(e){let t=Object.create(null);for(let n in e)for(let r of n.split(" "))t[r]=e[n];return n=>{for(let r=n.prop(L.group),s=-1;s<(r?r.length:0);s++){let o=t[s<0?n.name:r[s]];if(o)return o}}}};be.none=new be("",Object.create(null),0,8);var Cr=class i{constructor(e){this.types=e;for(let t=0;t<e.length;t++)if(e[t].id!=t)throw new RangeError("Node type ids should correspond to array positions when creating a node set")}extend(...e){let t=[];for(let n of this.types){let r=null;for(let s of e){let o=s(n);if(o){r||(r=Object.assign({},n.props));let l=o[1],a=o[0];a.combine&&a.id in r&&(l=a.combine(r[a.id],l)),r[a.id]=l}}t.push(r?new be(n.name,r,n.id,n.flags):n)}return new i(t)}},wr=new WeakMap,Mc=new WeakMap,Q;(function(i){i[i.ExcludeBuffers=1]="ExcludeBuffers",i[i.IncludeAnonymous=2]="IncludeAnonymous",i[i.IgnoreMounts=4]="IgnoreMounts",i[i.IgnoreOverlays=8]="IgnoreOverlays",i[i.EnterBracketed=16]="EnterBracketed"})(Q||(Q={}));var K=class i{constructor(e,t,n,r,s){if(this.type=e,this.children=t,this.positions=n,this.length=r,this.props=null,s&&s.length){this.props=Object.create(null);for(let[o,l]of s)this.props[typeof o=="number"?o:o.id]=l}}toString(){let e=Wt.get(this);if(e&&!e.overlay)return e.tree.toString();let t="";for(let n of this.children){let r=n.toString();r&&(t&&(t+=","),t+=r)}return this.type.name?(/\W/.test(this.type.name)&&!this.type.isError?JSON.stringify(this.type.name):this.type.name)+(t.length?"("+t+")":""):t}cursor(e=0){return new ci(this.topNode,e)}cursorAt(e,t=0,n=0){let r=wr.get(this)||this.topNode,s=new ci(r);return s.moveTo(e,t),wr.set(this,s._tree),s}get topNode(){return new Qe(this,0,0,null)}resolve(e,t=0){let n=ai(wr.get(this)||this.topNode,e,t,!1);return wr.set(this,n),n}resolveInner(e,t=0){let n=ai(Mc.get(this)||this.topNode,e,t,!0);return Mc.set(this,n),n}resolveStack(e,t=0){return Vp(this,e,t)}iterate(e){let{enter:t,leave:n,from:r=0,to:s=this.length}=e,o=e.mode||0,l=(o&Q.IncludeAnonymous)>0;for(let a=this.cursor(o|Q.IncludeAnonymous);;){let h=!1;if(a.from<=s&&a.to>=r&&(!l&&a.type.isAnonymous||t(a)!==!1)){if(a.firstChild())continue;h=!0}for(;h&&n&&(l||!a.type.isAnonymous)&&n(a),!a.nextSibling();){if(!a.parent())return;h=!0}}}prop(e){return e.perNode?this.props?this.props[e.id]:void 0:this.type.prop(e)}get propValues(){let e=[];if(this.props)for(let t in this.props)e.push([+t,this.props[t]]);return e}balance(e={}){return this.children.length<=8?this:Jo(be.none,this.children,this.positions,0,this.children.length,0,this.length,(t,n,r)=>new i(this.type,t,n,r,this.propValues),e.makeTree||((t,n,r)=>new i(be.none,t,n,r)))}static build(e){return qp(e)}};K.empty=new K(be.none,[],[],0);var qo=class i{constructor(e,t){this.buffer=e,this.index=t}get id(){return this.buffer[this.index-4]}get start(){return this.buffer[this.index-3]}get end(){return this.buffer[this.index-2]}get size(){return this.buffer[this.index-1]}get pos(){return this.index}next(){this.index-=4}fork(){return new i(this.buffer,this.index)}},kt=class i{constructor(e,t,n){this.buffer=e,this.length=t,this.set=n}get type(){return be.none}toString(){let e=[];for(let t=0;t<this.buffer.length;)e.push(this.childString(t)),t=this.buffer[t+3];return e.join(",")}childString(e){let t=this.buffer[e],n=this.buffer[e+3],r=this.set.types[t],s=r.name;if(/\W/.test(s)&&!r.isError&&(s=JSON.stringify(s)),e+=4,n==e)return s;let o=[];for(;e<n;)o.push(this.childString(e)),e=this.buffer[e+3];return s+"("+o.join(",")+")"}findChild(e,t,n,r,s){let{buffer:o}=this,l=-1;for(let a=e;a!=t&&!(Dc(s,r,o[a+1],o[a+2])&&(l=a,n>0));a=o[a+3]);return l}slice(e,t,n){let r=this.buffer,s=new Uint16Array(t-e),o=0;for(let l=e,a=0;l<t;){s[a++]=r[l++],s[a++]=r[l++]-n;let h=s[a++]=r[l++]-n;s[a++]=r[l++]-e,o=Math.max(o,h)}return new i(s,o,this.set)}};function Dc(i,e,t,n){switch(i){case-2:return t<e;case-1:return n>=e&&t<e;case 0:return t<e&&n>e;case 1:return t<=e&&n>e;case 2:return n>e;case 4:return!0}}function ai(i,e,t,n){for(var r;i.from==i.to||(t<1?i.from>=e:i.from>e)||(t>-1?i.to<=e:i.to<e);){let o=!n&&i instanceof Qe&&i.index<0?null:i.parent;if(!o)return i;i=o}let s=n?0:Q.IgnoreOverlays;if(n)for(let o=i,l=o.parent;l;o=l,l=o.parent)o instanceof Qe&&o.index<0&&((r=l.enter(e,t,s))===null||r===void 0?void 0:r.from)!=o.from&&(i=l);for(;;){let o=i.enter(e,t,s);if(!o)return i;i=o}}var Ar=class{cursor(e=0){return new ci(this,e)}getChild(e,t=null,n=null){let r=Tc(this,e,t,n);return r.length?r[0]:null}getChildren(e,t=null,n=null){return Tc(this,e,t,n)}resolve(e,t=0){return ai(this,e,t,!1)}resolveInner(e,t=0){return ai(this,e,t,!0)}matchContext(e){return zo(this.parent,e)}enterUnfinishedNodesBefore(e){let t=this.childBefore(e),n=this;for(;t;){let r=t.lastChild;if(!r||r.to!=t.to)break;r.type.isError&&r.from==r.to?(n=t,t=r.prevSibling):t=r}return n}get node(){return this}get next(){return this.parent}},Qe=class i extends Ar{constructor(e,t,n,r){super(),this._tree=e,this.from=t,this.index=n,this._parent=r}get type(){return this._tree.type}get name(){return this._tree.type.name}get to(){return this.from+this._tree.length}nextChild(e,t,n,r,s=0){for(let o=this;;){for(let{children:l,positions:a}=o._tree,h=t>0?l.length:-1;e!=h;e+=t){let c=l[e],f=a[e]+o.from,u;if(!(!(s&Q.EnterBracketed&&c instanceof K&&(u=Wt.get(c))&&!u.overlay&&u.bracketed&&n>=f&&n<=f+c.length)&&!Dc(r,n,f,f+c.length))){if(c instanceof kt){if(s&Q.ExcludeBuffers)continue;let d=c.findChild(0,c.buffer.length,t,n-f,r);if(d>-1)return new hi(new Ko(o,c,e,f),null,d)}else if(s&Q.IncludeAnonymous||!c.type.isAnonymous||Go(c)){let d;if(!(s&Q.IgnoreMounts)&&(d=Wt.get(c))&&!d.overlay)return new i(d.tree,f,e,o);let p=new i(c,f,e,o);return s&Q.IncludeAnonymous||!p.type.isAnonymous?p:p.nextChild(t<0?c.children.length-1:0,t,n,r,s)}}}if(s&Q.IncludeAnonymous||!o.type.isAnonymous||(o.index>=0?e=o.index+t:e=t<0?-1:o._parent._tree.children.length,o=o._parent,!o))return null}}get firstChild(){return this.nextChild(0,1,0,4)}get lastChild(){return this.nextChild(this._tree.children.length-1,-1,0,4)}childAfter(e){return this.nextChild(0,1,e,2)}childBefore(e){return this.nextChild(this._tree.children.length-1,-1,e,-2)}prop(e){return this._tree.prop(e)}enter(e,t,n=0){let r;if(!(n&Q.IgnoreOverlays)&&(r=Wt.get(this._tree))&&r.overlay){let s=e-this.from,o=n&Q.EnterBracketed&&r.bracketed;for(let{from:l,to:a}of r.overlay)if((t>0||o?l<=s:l<s)&&(t<0||o?a>=s:a>s))return new i(r.tree,r.overlay[0].from+this.from,-1,this)}return this.nextChild(0,1,e,t,n)}nextSignificantParent(){let e=this;for(;e.type.isAnonymous&&e._parent;)e=e._parent;return e}get parent(){return this._parent?this._parent.nextSignificantParent():null}get nextSibling(){return this._parent&&this.index>=0?this._parent.nextChild(this.index+1,1,0,4):null}get prevSibling(){return this._parent&&this.index>=0?this._parent.nextChild(this.index-1,-1,0,4):null}get tree(){return this._tree}toTree(){return this._tree}toString(){return this._tree.toString()}};function Tc(i,e,t,n){let r=i.cursor(),s=[];if(!r.firstChild())return s;if(t!=null){for(let o=!1;!o;)if(o=r.type.is(t),!r.nextSibling())return s}for(;;){if(n!=null&&r.type.is(n))return s;if(r.type.is(e)&&s.push(r.node),!r.nextSibling())return n==null?s:[]}}function zo(i,e,t=e.length-1){for(let n=i;t>=0;n=n.parent){if(!n)return!1;if(!n.type.isAnonymous){if(e[t]&&e[t]!=n.name)return!1;t--}}return!0}var Ko=class{constructor(e,t,n,r){this.parent=e,this.buffer=t,this.index=n,this.start=r}},hi=class i extends Ar{get name(){return this.type.name}get from(){return this.context.start+this.context.buffer.buffer[this.index+1]}get to(){return this.context.start+this.context.buffer.buffer[this.index+2]}constructor(e,t,n){super(),this.context=e,this._parent=t,this.index=n,this.type=e.buffer.set.types[e.buffer.buffer[n]]}child(e,t,n){let{buffer:r}=this.context,s=r.findChild(this.index+4,r.buffer[this.index+3],e,t-this.context.start,n);return s<0?null:new i(this.context,this,s)}get firstChild(){return this.child(1,0,4)}get lastChild(){return this.child(-1,0,4)}childAfter(e){return this.child(1,e,2)}childBefore(e){return this.child(-1,e,-2)}prop(e){return this.type.prop(e)}enter(e,t,n=0){if(n&Q.ExcludeBuffers)return null;let{buffer:r}=this.context,s=r.findChild(this.index+4,r.buffer[this.index+3],t>0?1:-1,e-this.context.start,t);return s<0?null:new i(this.context,this,s)}get parent(){return this._parent||this.context.parent.nextSignificantParent()}externalSibling(e){return this._parent?null:this.context.parent.nextChild(this.context.index+e,e,0,4)}get nextSibling(){let{buffer:e}=this.context,t=e.buffer[this.index+3];return t<(this._parent?e.buffer[this._parent.index+3]:e.buffer.length)?new i(this.context,this._parent,t):this.externalSibling(1)}get prevSibling(){let{buffer:e}=this.context,t=this._parent?this._parent.index+4:0;return this.index==t?this.externalSibling(-1):new i(this.context,this._parent,e.findChild(t,this.index,-1,0,4))}get tree(){return null}toTree(){let e=[],t=[],{buffer:n}=this.context,r=this.index+4,s=n.buffer[this.index+3];if(s>r){let o=n.buffer[this.index+1];e.push(n.slice(r,s,o)),t.push(0)}return new K(this.type,e,t,this.to-this.from)}toString(){return this.context.buffer.childString(this.index)}};function Ec(i){if(!i.length)return null;let e=0,t=i[0];for(let s=1;s<i.length;s++){let o=i[s];(o.from>t.from||o.to<t.to)&&(t=o,e=s)}let n=t instanceof Qe&&t.index<0?null:t.parent,r=i.slice();return n?r[e]=n:r.splice(e,1),new $o(r,t)}var $o=class{constructor(e,t){this.heads=e,this.node=t}get next(){return Ec(this.heads)}};function Vp(i,e,t){let n=i.resolveInner(e,t),r=null;for(let s=n instanceof Qe?n:n.context.parent;s;s=s.parent)if(s.index<0){let o=s.parent;(r||(r=[n])).push(o.resolve(e,t)),s=o}else{let o=Wt.get(s.tree);if(o&&o.overlay&&o.overlay[0].from<=e&&o.overlay[o.overlay.length-1].to>=e){let l=new Qe(o.tree,o.overlay[0].from+s.from,-1,s);(r||(r=[n])).push(ai(l,e,t,!1))}}return r?Ec(r):n}var ci=class{get name(){return this.type.name}constructor(e,t=0){if(this.buffer=null,this.stack=[],this.index=0,this.bufferNode=null,this.mode=t&~Q.EnterBracketed,e instanceof Qe)this.yieldNode(e);else{this._tree=e.context.parent,this.buffer=e.context;for(let n=e._parent;n;n=n._parent)this.stack.unshift(n.index);this.bufferNode=e,this.yieldBuf(e.index)}}yieldNode(e){return e?(this._tree=e,this.type=e.type,this.from=e.from,this.to=e.to,!0):!1}yieldBuf(e,t){this.index=e;let{start:n,buffer:r}=this.buffer;return this.type=t||r.set.types[r.buffer[e]],this.from=n+r.buffer[e+1],this.to=n+r.buffer[e+2],!0}yield(e){return e?e instanceof Qe?(this.buffer=null,this.yieldNode(e)):(this.buffer=e.context,this.yieldBuf(e.index,e.type)):!1}toString(){return this.buffer?this.buffer.buffer.childString(this.index):this._tree.toString()}enterChild(e,t,n){if(!this.buffer)return this.yield(this._tree.nextChild(e<0?this._tree._tree.children.length-1:0,e,t,n,this.mode));let{buffer:r}=this.buffer,s=r.findChild(this.index+4,r.buffer[this.index+3],e,t-this.buffer.start,n);return s<0?!1:(this.stack.push(this.index),this.yieldBuf(s))}firstChild(){return this.enterChild(1,0,4)}lastChild(){return this.enterChild(-1,0,4)}childAfter(e){return this.enterChild(1,e,2)}childBefore(e){return this.enterChild(-1,e,-2)}enter(e,t,n=this.mode){return this.buffer?n&Q.ExcludeBuffers?!1:this.enterChild(1,e,t):this.yield(this._tree.enter(e,t,n))}parent(){if(!this.buffer)return this.yieldNode(this.mode&Q.IncludeAnonymous?this._tree._parent:this._tree.parent);if(this.stack.length)return this.yieldBuf(this.stack.pop());let e=this.mode&Q.IncludeAnonymous?this.buffer.parent:this.buffer.parent.nextSignificantParent();return this.buffer=null,this.yieldNode(e)}sibling(e){if(!this.buffer)return this._tree._parent?this.yield(this._tree.index<0?null:this._tree._parent.nextChild(this._tree.index+e,e,0,4,this.mode)):!1;let{buffer:t}=this.buffer,n=this.stack.length-1;if(e<0){let r=n<0?0:this.stack[n]+4;if(this.index!=r)return this.yieldBuf(t.findChild(r,this.index,-1,0,4))}else{let r=t.buffer[this.index+3];if(r<(n<0?t.buffer.length:t.buffer[this.stack[n]+3]))return this.yieldBuf(r)}return n<0?this.yield(this.buffer.parent.nextChild(this.buffer.index+e,e,0,4,this.mode)):!1}nextSibling(){return this.sibling(1)}prevSibling(){return this.sibling(-1)}atLastNode(e){let t,n,{buffer:r}=this;if(r){if(e>0){if(this.index<r.buffer.buffer.length)return!1}else for(let s=0;s<this.index;s++)if(r.buffer.buffer[s+3]<this.index)return!1;({index:t,parent:n}=r)}else({index:t,_parent:n}=this._tree);for(;n;{index:t,_parent:n}=n)if(t>-1)for(let s=t+e,o=e<0?-1:n._tree.children.length;s!=o;s+=e){let l=n._tree.children[s];if(this.mode&Q.IncludeAnonymous||l instanceof kt||!l.type.isAnonymous||Go(l))return!1}return!0}move(e,t){if(t&&this.enterChild(e,0,4))return!0;for(;;){if(this.sibling(e))return!0;if(this.atLastNode(e)||!this.parent())return!1}}next(e=!0){return this.move(1,e)}prev(e=!0){return this.move(-1,e)}moveTo(e,t=0){for(;(this.from==this.to||(t<1?this.from>=e:this.from>e)||(t>-1?this.to<=e:this.to<e))&&this.parent(););for(;this.enterChild(1,e,t););return this}get node(){if(!this.buffer)return this._tree;let e=this.bufferNode,t=null,n=0;if(e&&e.context==this.buffer)e:for(let r=this.index,s=this.stack.length;s>=0;){for(let o=e;o;o=o._parent)if(o.index==r){if(r==this.index)return o;t=o,n=s+1;break e}r=this.stack[--s]}for(let r=n;r<this.stack.length;r++)t=new hi(this.buffer,t,this.stack[r]);return this.bufferNode=new hi(this.buffer,t,this.index)}get tree(){return this.buffer?null:this._tree._tree}iterate(e,t){for(let n=0;;){let r=!1;if(this.type.isAnonymous||e(this)!==!1){if(this.firstChild()){n++;continue}this.type.isAnonymous||(r=!0)}for(;;){if(r&&t&&t(this),r=this.type.isAnonymous,!n)return;if(this.nextSibling())break;this.parent(),n--,r=!0}}}matchContext(e){if(!this.buffer)return zo(this.node.parent,e);let{buffer:t}=this.buffer,{types:n}=t.set;for(let r=e.length-1,s=this.stack.length-1;r>=0;s--){if(s<0)return zo(this._tree,e,r);let o=n[t.buffer[this.stack[s]]];if(!o.isAnonymous){if(e[r]&&e[r]!=o.name)return!1;r--}}return!0}};function Go(i){return i.children.some(e=>e instanceof kt||!e.type.isAnonymous||Go(e))}function qp(i){var e;let{buffer:t,nodeSet:n,maxBufferLength:r=1024,reused:s=[],minRepeatType:o=n.types.length}=i,l=Array.isArray(t)?new qo(t,t.length):t,a=n.types,h=0,c=0;function f(M,S,v,I,W,Y){let{id:_,start:B,end:$,size:q}=l;if(q<0)if(l.next(),q==-1){let ft=s[_];v.push(ft),I.push(B-M);return}else if(q==-3){h=_;return}else if(q==-4){c=_;return}else throw new RangeError(`Unrecognized record size: ${q}`);let X=a[_],ct,nt,ha=B-M;if($-B<=r&&(nt=g(l.pos-S,W))){let ft=new Uint16Array(nt.size-nt.skip),us=l.pos-nt.size,Qt=ft.length;for(;l.pos>us;)Qt=y(nt.start,ft,Qt);ct=new kt(ft,$-nt.start,n),ha=nt.start-M}else{let ft=c,us=h,Qt=l.pos-q;l.next();let Se=[],ut=[],Ue=_>=o?_:-1,it=0,Zt=$,Pn=ft;for(;l.pos>Qt;)Ue>=0&&l.id==Ue&&l.size>=0?(l.end<=Zt-r&&(p(Se,ut,B,it,l.end,Zt,Ue,Pn,h),it=Se.length,Zt=l.end,Pn=c),l.next()):Y>2500?u(B,Qt,Se,ut):(Ue>=0&&l.size==-1&&s[l.id].type==n.types[Ue]&&(it<Se.length&&p(Se,ut,B,it,l.end,Zt,Ue,Pn,h),it=Se.length+1,Zt=l.start,Pn=c),f(B,Qt,Se,ut,Ue,Y+1));if(Ue>=0&&it>0&&it<Se.length&&p(Se,ut,B,it,B,Zt,Ue,Pn,h),Se.reverse(),ut.reverse(),Ue>-1&&it>0){let ca=d(X);ct=Jo(X,Se,ut,0,Se.length,0,$-B,ca,ca)}else ct=m(X,Se,ut,$-B,ft-$,us)}v.push(ct),I.push(ha)}function u(M,S,v,I){let W=[],Y=0,_=-1;for(;l.pos>S;){let{id:B,start:$,end:q,size:X}=l;if(X>4)l.next();else{if(_>-1&&$<_)break;_<0&&(_=q-r),W.push(B,$,q),Y++,l.next()}}if(Y){let B=new Uint16Array(Y*4),$=W[W.length-2];for(let q=W.length-3,X=0;q>=0;q-=3)B[X++]=W[q],B[X++]=W[q+1]-$,B[X++]=W[q+2]-$,B[X++]=X;v.push(new kt(B,W[2]-$,n)),I.push($-M)}}function d(M){return(S,v,I)=>{var W;let Y=0,_=S.length-1,B,$;if(_>=0&&(B=S[_])instanceof K){if(!_&&B.type==M&&B.length==I)return B;($=B.prop(L.lookAhead))&&(Y=v[_]+B.length+$-I)}let q=0;for(let X=0;X<S.length;X++)if(S[X]instanceof K){q=(W=S[X].prop(L.contextHash))!==null&&W!==void 0?W:0;break}return m(M,S,v,I,Y,q)}}function p(M,S,v,I,W,Y,_,B,$){let q=[],X=[];for(;M.length>I;)q.push(M.pop()),X.push(S.pop()+v-W);M.push(m(n.types[_],q,X,Y-W,B-Y,$)),S.push(W-v)}function m(M,S,v,I,W,Y,_){if(Y){let B=[L.contextHash,Y];_=_?[B].concat(_):[B]}if(W>25){let B=[L.lookAhead,W];_=_?[B].concat(_):[B]}return new K(M,S,v,I,_)}function g(M,S){let v=l.fork(),I=0,W=0,Y=0,_=v.end-r,B={size:0,start:0,skip:0};e:for(let $=v.pos-M;v.pos>$;){let q=v.size;if(v.id==S&&q>=0){B.size=I,B.start=W,B.skip=Y,Y+=4,I+=4,v.next();continue}let X=v.pos-q;if(q<0||X<$||v.start<_)break;let ct=v.id>=o?4:0,nt=v.start;for(v.next();v.pos>X;){if(v.size<0)if(v.size==-3||v.size==-4)ct+=4;else break e;else v.id>=o&&(ct+=4);v.next()}W=nt,I+=q,Y+=ct}return(S<0||I==M)&&(B.size=I,B.start=W,B.skip=Y),B.size>4?B:void 0}function y(M,S,v){let{id:I,start:W,end:Y,size:_}=l;if(l.next(),_>=0&&I<o){let B=v;if(_>4){let $=l.pos-(_-4);for(;l.pos>$;)v=y(M,S,v)}S[--v]=B,S[--v]=Y-M,S[--v]=W-M,S[--v]=I}else _==-3?h=I:_==-4&&(c=I);return v}let w=[],x=[];for(;l.pos>0;)f(i.start||0,i.bufferStart||0,w,x,-1,0);let D=(e=i.length)!==null&&e!==void 0?e:w.length?x[0]+w[0].length:0;return new K(a[i.topID],w.reverse(),x.reverse(),D)}var Oc=new WeakMap;function Sr(i,e){if(!i.isAnonymous||e instanceof kt||e.type!=i)return 1;let t=Oc.get(e);if(t==null){t=1;for(let n of e.children){if(n.type!=i||!(n instanceof K)){t=1;break}t+=Sr(i,n)}Oc.set(e,t)}return t}function Jo(i,e,t,n,r,s,o,l,a){let h=0;for(let p=n;p<r;p++)h+=Sr(i,e[p]);let c=Math.ceil(h*1.5/8),f=[],u=[];function d(p,m,g,y,w){for(let x=g;x<y;){let D=x,M=m[x],S=Sr(i,p[x]);for(x++;x<y;x++){let v=Sr(i,p[x]);if(S+v>=c)break;S+=v}if(x==D+1){if(S>c){let v=p[D];d(v.children,v.positions,0,v.children.length,m[D]+w);continue}f.push(p[D])}else{let v=m[x-1]+p[x-1].length-M;f.push(Jo(i,p,m,D,x,M,v,null,a))}u.push(M+w-s)}}return d(e,t,n,r,0),(l||a)(f,u,o)}var jt=class i{constructor(e,t,n,r,s=!1,o=!1){this.from=e,this.to=t,this.tree=n,this.offset=r,this.open=(s?1:0)|(o?2:0)}get openStart(){return(this.open&1)>0}get openEnd(){return(this.open&2)>0}static addTree(e,t=[],n=!1){let r=[new i(0,e.length,e,0,!1,n)];for(let s of t)s.to>e.length&&r.push(s);return r}static applyChanges(e,t,n=128){if(!t.length)return e;let r=[],s=1,o=e.length?e[0]:null;for(let l=0,a=0,h=0;;l++){let c=l<t.length?t[l]:null,f=c?c.fromA:1e9;if(f-a>=n)for(;o&&o.from<f;){let u=o;if(a>=u.from||f<=u.to||h){let d=Math.max(u.from,a)-h,p=Math.min(u.to,f)-h;u=d>=p?null:new i(d,p,u.tree,u.offset+h,u.openStart||l>0,u.openEnd||!!c)}if(u&&r.push(u),o.to>f)break;o=s<e.length?e[s++]:null}if(!c)break;a=c.toA,h=c.toA-c.toB}return r}},fi=class{startParse(e,t,n){return typeof e=="string"&&(e=new Uo(e)),n=n?n.length?n.map(r=>new li(r.from,r.to)):[new li(0,0)]:[new li(0,e.length)],this.createParse(e,t||[],n)}parse(e,t,n){let r=this.startParse(e,t,n);for(;;){let s=r.advance();if(s)return s}}},Uo=class{constructor(e){this.string=e}get length(){return this.string.length}chunk(e){return this.string.slice(e)}get lineChunks(){return!1}read(e,t){return this.string.slice(e,t)}};var x1=new L({perNode:!0});var zp=0,Ve=class i{constructor(e,t,n,r){this.name=e,this.set=t,this.base=n,this.modified=r,this.id=zp++}toString(){let{name:e}=this;for(let t of this.modified)t.name&&(e=`${t.name}(${e})`);return e}static define(e,t){let n=typeof e=="string"?e:"?";if(e instanceof i&&(t=e),t?.base)throw new Error("Can not derive from a modified tag");let r=new i(n,[],null,[]);if(r.set.push(r),t)for(let s of t.set)r.set.push(s);return r}static defineModifier(e){let t=new Dr(e);return n=>n.modified.indexOf(t)>-1?n:Dr.get(n.base||n,n.modified.concat(t).sort((r,s)=>r.id-s.id))}},Kp=0,Dr=class i{constructor(e){this.name=e,this.instances=[],this.id=Kp++}static get(e,t){if(!t.length)return e;let n=t[0].instances.find(l=>l.base==e&&$p(t,l.modified));if(n)return n;let r=[],s=new Ve(e.name,r,e,t);for(let l of t)l.instances.push(s);let o=Up(t);for(let l of e.set)if(!l.modified.length)for(let a of o)r.push(i.get(l,a));return s}};function $p(i,e){return i.length==e.length&&i.every((t,n)=>t==e[n])}function Up(i){let e=[[]];for(let t=0;t<i.length;t++)for(let n=0,r=e.length;n<r;n++)e.push(e[n].concat(i[t]));return e.sort((t,n)=>n.length-t.length)}function Lc(i){let e=Object.create(null);for(let t in i){let n=i[t];Array.isArray(n)||(n=[n]);for(let r of t.split(" "))if(r){let s=[],o=2,l=r;for(let f=0;;){if(l=="..."&&f>0&&f+3==r.length){o=1;break}let u=/^"(?:[^"\\]|\\.)*?"|[^\/!]+/.exec(l);if(!u)throw new RangeError("Invalid path: "+r);if(s.push(u[0]=="*"?"":u[0][0]=='"'?JSON.parse(u[0]):u[0]),f+=u[0].length,f==r.length)break;let d=r[f++];if(f==r.length&&d=="!"){o=0;break}if(d!="/")throw new RangeError("Invalid path: "+r);l=r.slice(f)}let a=s.length-1,h=s[a];if(!h)throw new RangeError("Invalid path: "+r);let c=new Vt(n,o,a>0?s.slice(0,a):null);e[h]=c.sort(e[h])}}return Rc.add(e)}var Rc=new L({combine(i,e){let t,n,r;for(;i||e;){if(!i||e&&i.depth<=e.depth?(r=e,e=e.next):(r=i,i=i.next),t&&t.mode==r.mode&&!r.context&&!t.context)continue;let s=new Vt(r.tags,r.mode,r.context);t?t.next=s:n=s,t=s}return n}}),Vt=class{constructor(e,t,n,r){this.tags=e,this.mode=t,this.context=n,this.next=r}get opaque(){return this.mode==0}get inherit(){return this.mode==1}sort(e){return!e||e.depth<this.depth?(this.next=e,this):(e.next=this.sort(e.next),e)}get depth(){return this.context?this.context.length:0}};Vt.empty=new Vt([],2,null);function Zo(i,e){let t=Object.create(null);for(let s of i)if(!Array.isArray(s.tag))t[s.tag.id]=s.class;else for(let o of s.tag)t[o.id]=s.class;let{scope:n,all:r=null}=e||{};return{style:s=>{let o=r;for(let l of s)for(let a of l.set){let h=t[a.id];if(h){o=o?o+" "+h:h;break}}return o},scope:n}}function Gp(i,e){let t=null;for(let n of i){let r=n.style(e);r&&(t=t?t+" "+r:r)}return t}function Pc(i,e,t,n=0,r=i.length){let s=new Xo(n,Array.isArray(e)?e:[e],t);s.highlightRange(i.cursor(),n,r,"",s.highlighters),s.flush(r)}var Xo=class{constructor(e,t,n){this.at=e,this.highlighters=t,this.span=n,this.class=""}startSpan(e,t){t!=this.class&&(this.flush(e),e>this.at&&(this.at=e),this.class=t)}flush(e){e>this.at&&this.class&&this.span(this.at,e,this.class)}highlightRange(e,t,n,r,s){let{type:o,from:l,to:a}=e;if(l>=n||a<=t)return;o.isTop&&(s=this.highlighters.filter(d=>!d.scope||d.scope(o)));let h=r,c=Jp(e)||Vt.empty,f=Gp(s,c.tags);if(f&&(h&&(h+=" "),h+=f,c.mode==1&&(r+=(r?" ":"")+f)),this.startSpan(Math.max(t,l),h),c.opaque)return;let u=e.tree&&e.tree.prop(L.mounted);if(u&&u.overlay){let d=e.node.enter(u.overlay[0].from+l,1),p=this.highlighters.filter(g=>!g.scope||g.scope(u.tree.type)),m=e.firstChild();for(let g=0,y=l;;g++){let w=g<u.overlay.length?u.overlay[g]:null,x=w?w.from+l:a,D=Math.max(t,y),M=Math.min(n,x);if(D<M&&m)for(;e.from<M&&(this.highlightRange(e,D,M,r,s),this.startSpan(Math.min(M,e.to),h),!(e.to>=x||!e.nextSibling())););if(!w||x>n)break;y=w.to+l,y>t&&(this.highlightRange(d.cursor(),Math.max(t,w.from+l),Math.min(n,y),"",p),this.startSpan(Math.min(n,y),h))}m&&e.parent()}else if(e.firstChild()){u&&(r="");do if(!(e.to<=t)){if(e.from>=n)break;this.highlightRange(e,t,n,r,s),this.startSpan(Math.min(n,e.to),h)}while(e.nextSibling());e.parent()}}};function Jp(i){let e=i.type.prop(Rc);for(;e&&e.context&&!i.matchContext(e.context);)e=e.next;return e||null}var A=Ve.define,Mr=A(),vt=A(),Bc=A(vt),Ic=A(vt),wt=A(),Tr=A(wt),Yo=A(wt),tt=A(),Ht=A(tt),Ze=A(),et=A(),Qo=A(),ui=A(Qo),Or=A(),k={comment:Mr,lineComment:A(Mr),blockComment:A(Mr),docComment:A(Mr),name:vt,variableName:A(vt),typeName:Bc,tagName:A(Bc),propertyName:Ic,attributeName:A(Ic),className:A(vt),labelName:A(vt),namespace:A(vt),macroName:A(vt),literal:wt,string:Tr,docString:A(Tr),character:A(Tr),attributeValue:A(Tr),number:Yo,integer:A(Yo),float:A(Yo),bool:A(wt),regexp:A(wt),escape:A(wt),color:A(wt),url:A(wt),keyword:Ze,self:A(Ze),null:A(Ze),atom:A(Ze),unit:A(Ze),modifier:A(Ze),operatorKeyword:A(Ze),controlKeyword:A(Ze),definitionKeyword:A(Ze),moduleKeyword:A(Ze),operator:et,derefOperator:A(et),arithmeticOperator:A(et),logicOperator:A(et),bitwiseOperator:A(et),compareOperator:A(et),updateOperator:A(et),definitionOperator:A(et),typeOperator:A(et),controlOperator:A(et),punctuation:Qo,separator:A(Qo),bracket:ui,angleBracket:A(ui),squareBracket:A(ui),paren:A(ui),brace:A(ui),content:tt,heading:Ht,heading1:A(Ht),heading2:A(Ht),heading3:A(Ht),heading4:A(Ht),heading5:A(Ht),heading6:A(Ht),contentSeparator:A(tt),list:A(tt),quote:A(tt),emphasis:A(tt),strong:A(tt),link:A(tt),monospace:A(tt),strikethrough:A(tt),inserted:A(),deleted:A(),changed:A(),invalid:A(),meta:Or,documentMeta:A(Or),annotation:A(Or),processingInstruction:A(Or),definition:Ve.defineModifier("definition"),constant:Ve.defineModifier("constant"),function:Ve.defineModifier("function"),standard:Ve.defineModifier("standard"),local:Ve.defineModifier("local"),special:Ve.defineModifier("special")};for(let i in k){let e=k[i];e instanceof Ve&&(e.name=i)}var S1=Zo([{tag:k.link,class:"tok-link"},{tag:k.heading,class:"tok-heading"},{tag:k.emphasis,class:"tok-emphasis"},{tag:k.strong,class:"tok-strong"},{tag:k.keyword,class:"tok-keyword"},{tag:k.atom,class:"tok-atom"},{tag:k.bool,class:"tok-bool"},{tag:k.url,class:"tok-url"},{tag:k.labelName,class:"tok-labelName"},{tag:k.inserted,class:"tok-inserted"},{tag:k.deleted,class:"tok-deleted"},{tag:k.literal,class:"tok-literal"},{tag:k.string,class:"tok-string"},{tag:k.number,class:"tok-number"},{tag:[k.regexp,k.escape,k.special(k.string)],class:"tok-string2"},{tag:k.variableName,class:"tok-variableName"},{tag:k.local(k.variableName),class:"tok-variableName tok-local"},{tag:k.definition(k.variableName),class:"tok-variableName tok-definition"},{tag:k.special(k.variableName),class:"tok-variableName2"},{tag:k.definition(k.propertyName),class:"tok-propertyName tok-definition"},{tag:k.typeName,class:"tok-typeName"},{tag:k.namespace,class:"tok-namespace"},{tag:k.className,class:"tok-className"},{tag:k.macroName,class:"tok-macroName"},{tag:k.propertyName,class:"tok-propertyName"},{tag:k.operator,class:"tok-operator"},{tag:k.comment,class:"tok-comment"},{tag:k.meta,class:"tok-meta"},{tag:k.invalid,class:"tok-invalid"},{tag:k.punctuation,class:"tok-punctuation"}]);function Nc(i,e,t,n=0,r=0){e==null&&(e=i.search(/[^\s\u00a0]/),e==-1&&(e=i.length));let s=r;for(let o=n;o<e;o++)i.charCodeAt(o)==9?s+=t-s%t:s++;return s}var di=class{constructor(e,t,n,r){this.string=e,this.tabSize=t,this.indentUnit=n,this.overrideIndent=r,this.pos=0,this.start=0,this.lastColumnPos=0,this.lastColumnValue=0}eol(){return this.pos>=this.string.length}sol(){return this.pos==0}peek(){return this.string.charAt(this.pos)||void 0}next(){if(this.pos<this.string.length)return this.string.charAt(this.pos++)}eat(e){let t=this.string.charAt(this.pos),n;if(typeof e=="string"?n=t==e:n=t&&(e instanceof RegExp?e.test(t):e(t)),n)return++this.pos,t}eatWhile(e){let t=this.pos;for(;this.eat(e););return this.pos>t}eatSpace(){let e=this.pos;for(;/[\s\u00a0]/.test(this.string.charAt(this.pos));)++this.pos;return this.pos>e}skipToEnd(){this.pos=this.string.length}skipTo(e){let t=this.string.indexOf(e,this.pos);if(t>-1)return this.pos=t,!0}backUp(e){this.pos-=e}column(){return this.lastColumnPos<this.start&&(this.lastColumnValue=Nc(this.string,this.start,this.tabSize,this.lastColumnPos,this.lastColumnValue),this.lastColumnPos=this.start),this.lastColumnValue}indentation(){var e;return(e=this.overrideIndent)!==null&&e!==void 0?e:Nc(this.string,null,this.tabSize)}match(e,t,n){if(typeof e=="string"){let r=o=>n?o.toLowerCase():o,s=this.string.substr(this.pos,e.length);return r(s)==r(e)?(t!==!1&&(this.pos+=e.length),!0):null}else{let r=this.string.slice(this.pos).match(e);return r&&r.index>0?null:(r&&t!==!1&&(this.pos+=r[0].length),r)}}current(){return this.string.slice(this.start,this.pos)}};var el,Sn=new L;function Yp(i){return O.define({combine:i?e=>e.concat(i):void 0})}var Xp=new L,Te=class{constructor(e,t,n=[],r=""){this.data=e,this.name=r,j.prototype.hasOwnProperty("tree")||Object.defineProperty(j.prototype,"tree",{get(){return ae(this)}}),this.parser=t,this.extension=[Cn.of(this),j.languageData.of((s,o,l)=>{let a=_c(s,o,l),h=a.type.prop(Sn);if(!h)return[];let c=s.facet(h),f=a.type.prop(Xp);if(f){let u=a.resolve(o-a.from,l);for(let d of f)if(d.test(u,s)){let p=s.facet(d.facet);return d.type=="replace"?p:p.concat(c)}}return c})].concat(n)}isActiveAt(e,t,n=-1){return _c(e,t,n).type.prop(Sn)==this.data}findRegions(e){let t=e.facet(Cn);if(t?.data==this.data)return[{from:0,to:e.doc.length}];if(!t||!t.allowsNesting)return[];let n=[],r=(s,o)=>{if(s.prop(Sn)==this.data){n.push({from:o,to:o+s.length});return}let l=s.prop(L.mounted);if(l){if(l.tree.prop(Sn)==this.data){if(l.overlay)for(let a of l.overlay)n.push({from:a.from+o,to:a.to+o});else n.push({from:o,to:o+s.length});return}else if(l.overlay){let a=n.length;if(r(l.tree,l.overlay[0].from+o),n.length>a)return}}for(let a=0;a<s.children.length;a++){let h=s.children[a];h instanceof K&&r(h,s.positions[a]+o)}};return r(ae(e),0),n}get allowsNesting(){return!0}};Te.setState=R.define();function _c(i,e,t){let n=i.facet(Cn),r=ae(i).topNode;if(!n||n.allowsNesting)for(let s=r;s;s=s.enter(e,t,Q.ExcludeBuffers|Q.EnterBracketed))s.type.isTop&&(r=s);return r}function ae(i){let e=i.field(Te.state,!1);return e?e.tree:K.empty}var rl=class{constructor(e){this.doc=e,this.cursorPos=0,this.string="",this.cursor=e.iter()}get length(){return this.doc.length}syncTo(e){return this.string=this.cursor.next(e-this.cursorPos).value,this.cursorPos=e+this.string.length,this.cursorPos-this.string.length}chunk(e){return this.syncTo(e),this.string}get lineChunks(){return!0}read(e,t){let n=this.cursorPos-this.string.length;return e<n||t>=this.cursorPos?this.doc.sliceString(e,t):this.string.slice(e-n,t-n)}},pi=null,mi=class i{constructor(e,t,n=[],r,s,o,l,a){this.parser=e,this.state=t,this.fragments=n,this.tree=r,this.treeLen=s,this.viewport=o,this.skipped=l,this.scheduleOn=a,this.parse=null,this.tempSkipped=[]}static create(e,t,n){return new i(e,t,[],K.empty,0,n,[],null)}startParse(){return this.parser.startParse(new rl(this.state.doc),this.fragments)}work(e,t){return t!=null&&t>=this.state.doc.length&&(t=void 0),this.tree!=K.empty&&this.isDone(t??this.state.doc.length)?(this.takeTree(),!0):this.withContext(()=>{var n;if(typeof e=="number"){let r=Date.now()+e;e=()=>Date.now()>r}for(this.parse||(this.parse=this.startParse()),t!=null&&(this.parse.stoppedAt==null||this.parse.stoppedAt>t)&&t<this.state.doc.length&&this.parse.stopAt(t);;){let r=this.parse.advance();if(r)if(this.fragments=this.withoutTempSkipped(jt.addTree(r,this.fragments,this.parse.stoppedAt!=null)),this.treeLen=(n=this.parse.stoppedAt)!==null&&n!==void 0?n:this.state.doc.length,this.tree=r,this.parse=null,this.treeLen<(t??this.state.doc.length))this.parse=this.startParse();else return!0;if(e())return!1}})}takeTree(){let e,t;this.parse&&(e=this.parse.parsedPos)>=this.treeLen&&((this.parse.stoppedAt==null||this.parse.stoppedAt>e)&&this.parse.stopAt(e),this.withContext(()=>{for(;!(t=this.parse.advance()););}),this.treeLen=e,this.tree=t,this.fragments=this.withoutTempSkipped(jt.addTree(this.tree,this.fragments,!0)),this.parse=null)}withContext(e){let t=pi;pi=this;try{return e()}finally{pi=t}}withoutTempSkipped(e){for(let t;t=this.tempSkipped.pop();)e=Fc(e,t.from,t.to);return e}changes(e,t){let{fragments:n,tree:r,treeLen:s,viewport:o,skipped:l}=this;if(this.takeTree(),!e.empty){let a=[];if(e.iterChangedRanges((h,c,f,u)=>a.push({fromA:h,toA:c,fromB:f,toB:u})),n=jt.applyChanges(n,a),r=K.empty,s=0,o={from:e.mapPos(o.from,-1),to:e.mapPos(o.to,1)},this.skipped.length){l=[];for(let h of this.skipped){let c=e.mapPos(h.from,1),f=e.mapPos(h.to,-1);c<f&&l.push({from:c,to:f})}}}return new i(this.parser,t,n,r,s,o,l,this.scheduleOn)}updateViewport(e){if(this.viewport.from==e.from&&this.viewport.to==e.to)return!1;this.viewport=e;let t=this.skipped.length;for(let n=0;n<this.skipped.length;n++){let{from:r,to:s}=this.skipped[n];r<e.to&&s>e.from&&(this.fragments=Fc(this.fragments,r,s),this.skipped.splice(n--,1))}return this.skipped.length>=t?!1:(this.reset(),!0)}reset(){this.parse&&(this.takeTree(),this.parse=null)}skipUntilInView(e,t){this.skipped.push({from:e,to:t})}static getSkippingParser(e){return new class extends fi{createParse(t,n,r){let s=r[0].from,o=r[r.length-1].to;return{parsedPos:s,advance(){let a=pi;if(a){for(let h of r)a.tempSkipped.push(h);e&&(a.scheduleOn=a.scheduleOn?Promise.all([a.scheduleOn,e]):e)}return this.parsedPos=o,new K(be.none,[],[],o-s)},stoppedAt:null,stopAt(){}}}}}isDone(e){e=Math.min(e,this.state.doc.length);let t=this.fragments;return this.treeLen>=e&&t.length&&t[0].from==0&&t[0].to>=e}static get(){return pi}};function Fc(i,e,t){return jt.applyChanges(i,[{fromA:e,toA:t,fromB:e,toB:t}])}var gi=class i{constructor(e){this.context=e,this.tree=e.tree}apply(e){if(!e.docChanged&&this.tree==this.context.tree)return this;let t=this.context.changes(e.changes,e.state),n=this.context.treeLen==e.startState.doc.length?void 0:Math.max(e.changes.mapPos(this.context.treeLen),t.viewport.to);return t.work(20,n)||t.takeTree(),new i(t)}static init(e){let t=Math.min(3e3,e.doc.length),n=mi.create(e.facet(Cn).parser,e,{from:0,to:t});return n.work(20,t)||n.takeTree(),new i(n)}};Te.state=te.define({create:gi.init,update(i,e){for(let t of e.effects)if(t.is(Te.setState))return t.value;return e.startState.facet(Cn)!=e.state.facet(Cn)?gi.init(e.state):i.apply(e)}});var qc=i=>{let e=setTimeout(()=>i(),500);return()=>clearTimeout(e)};typeof requestIdleCallback<"u"&&(qc=i=>{let e=-1,t=setTimeout(()=>{e=requestIdleCallback(i,{timeout:400})},100);return()=>e<0?clearTimeout(t):cancelIdleCallback(e)});var tl=typeof navigator<"u"&&(!((el=navigator.scheduling)===null||el===void 0)&&el.isInputPending)?()=>navigator.scheduling.isInputPending():null,Qp=oe.fromClass(class{constructor(e){this.view=e,this.working=null,this.workScheduled=0,this.chunkEnd=-1,this.chunkBudget=-1,this.work=this.work.bind(this),this.scheduleWork()}update(e){let t=this.view.state.field(Te.state).context;(t.updateViewport(e.view.viewport)||this.view.viewport.to>t.treeLen)&&this.scheduleWork(),(e.docChanged||e.selectionSet)&&(this.view.hasFocus&&(this.chunkBudget+=50),this.scheduleWork()),this.checkAsyncSchedule(t)}scheduleWork(){if(this.working)return;let{state:e}=this.view,t=e.field(Te.state);(t.tree!=t.context.tree||!t.context.isDone(e.doc.length))&&(this.working=qc(this.work))}work(e){this.working=null;let t=Date.now();if(this.chunkEnd<t&&(this.chunkEnd<0||this.view.hasFocus)&&(this.chunkEnd=t+3e4,this.chunkBudget=3e3),this.chunkBudget<=0)return;let{state:n,viewport:{to:r}}=this.view,s=n.field(Te.state);if(s.tree==s.context.tree&&s.context.isDone(r+1e5))return;let o=Date.now()+Math.min(this.chunkBudget,100,e&&!tl?Math.max(25,e.timeRemaining()-5):1e9),l=s.context.treeLen<r&&n.doc.length>r+1e3,a=s.context.work(()=>tl&&tl()||Date.now()>o,r+(l?0:1e5));this.chunkBudget-=Date.now()-t,(a||this.chunkBudget<=0)&&(s.context.takeTree(),this.view.dispatch({effects:Te.setState.of(new gi(s.context))})),this.chunkBudget>0&&!(a&&!l)&&this.scheduleWork(),this.checkAsyncSchedule(s.context)}checkAsyncSchedule(e){e.scheduleOn&&(this.workScheduled++,e.scheduleOn.then(()=>this.scheduleWork()).catch(t=>ye(this.view.state,t)).then(()=>this.workScheduled--),e.scheduleOn=null)}destroy(){this.working&&this.working()}isWorking(){return!!(this.working||this.workScheduled>0)}},{eventHandlers:{focus(){this.scheduleWork()}}}),Cn=O.define({combine(i){return i.length?i[0]:null},enables:i=>[Te.state,Qp,T.contentAttributes.compute([i],e=>{let t=e.facet(i);return t&&t.name?{"data-language":t.name}:{}})]});var Zp=O.define(),zt=O.define({combine:i=>{if(!i.length)return"  ";let e=i[0];if(!e||/\S/.test(e)||Array.from(e).some(t=>t!=e[0]))throw new Error("Invalid indent unit: "+JSON.stringify(i[0]));return e}});function St(i){let e=i.facet(zt);return e.charCodeAt(0)==9?i.tabSize*e.length:e.length}function Mn(i,e){let t="",n=i.tabSize,r=i.facet(zt)[0];if(r=="	"){for(;e>=n;)t+="	",e-=n;r=" "}for(let s=0;s<e;s++)t+=r;return t}function Ir(i,e){i instanceof j&&(i=new qt(i));for(let n of i.state.facet(Zp)){let r=n(i,e);if(r!==void 0)return r}let t=ae(i.state);return t.length>=e?em(i,t,e):null}var qt=class{constructor(e,t={}){this.state=e,this.options=t,this.unit=St(e)}lineAt(e,t=1){let n=this.state.doc.lineAt(e),{simulateBreak:r,simulateDoubleBreak:s}=this.options;return r!=null&&r>=n.from&&r<=n.to?s&&r==e?{text:"",from:e}:(t<0?r<e:r<=e)?{text:n.text.slice(r-n.from),from:r}:{text:n.text.slice(0,r-n.from),from:n.from}:n}textAfterPos(e,t=1){if(this.options.simulateDoubleBreak&&e==this.options.simulateBreak)return"";let{text:n,from:r}=this.lineAt(e,t);return n.slice(e-r,Math.min(n.length,e+100-r))}column(e,t=1){let{text:n,from:r}=this.lineAt(e,t),s=this.countColumn(n,e-r),o=this.options.overrideIndentation?this.options.overrideIndentation(r):-1;return o>-1&&(s+=o-this.countColumn(n,n.search(/\S|$/))),s}countColumn(e,t=e.length){return Rt(e,this.state.tabSize,t)}lineIndent(e,t=1){let{text:n,from:r}=this.lineAt(e,t),s=this.options.overrideIndentation;if(s){let o=s(r);if(o>-1)return o}return this.countColumn(n,n.search(/\S|$/))}get simulatedBreak(){return this.options.simulateBreak||null}},zc=new L;function em(i,e,t){let n=e.resolveStack(t),r=e.resolveInner(t,-1).resolve(t,0).enterUnfinishedNodesBefore(t);if(r!=n.node){let s=[];for(let o=r;o&&!(o.from<n.node.from||o.to>n.node.to||o.from==n.node.from&&o.type==n.node.type);o=o.parent)s.push(o);for(let o=s.length-1;o>=0;o--)n={node:s[o],next:n}}return Kc(n,i,t)}function Kc(i,e,t){for(let n=i;n;n=n.next){let r=nm(n.node);if(r)return r(sl.create(e,t,n))}return 0}function tm(i){return i.pos==i.options.simulateBreak&&i.options.simulateDoubleBreak}function nm(i){let e=i.type.prop(zc);if(e)return e;let t=i.firstChild,n;if(t&&(n=t.type.prop(L.closedBy))){let r=i.lastChild,s=r&&n.indexOf(r.name)>-1;return o=>om(o,!0,1,void 0,s&&!tm(o)?r.from:void 0)}return i.parent==null?im:null}function im(){return 0}var sl=class i extends qt{constructor(e,t,n){super(e.state,e.options),this.base=e,this.pos=t,this.context=n}get node(){return this.context.node}static create(e,t,n){return new i(e,t,n)}get textAfter(){return this.textAfterPos(this.pos)}get baseIndent(){return this.baseIndentFor(this.node)}baseIndentFor(e){let t=this.state.doc.lineAt(e.from);for(;;){let n=e.resolve(t.from);for(;n.parent&&n.parent.from==n.from;)n=n.parent;if(rm(n,e))break;t=this.state.doc.lineAt(n.from)}return this.lineIndent(t.from)}continue(){return Kc(this.context.next,this.base,this.pos)}};function rm(i,e){for(let t=e;t;t=t.parent)if(i==t)return!0;return!1}function sm(i){let e=i.node,t=e.childAfter(e.from),n=e.lastChild;if(!t)return null;let r=i.options.simulateBreak,s=i.state.doc.lineAt(t.from),o=r==null||r<=s.from?s.to:Math.min(s.to,r);for(let l=t.to;;){let a=e.childAfter(l);if(!a||a==n)return null;if(!a.type.isSkipped){if(a.from>=o)return null;let h=/^ */.exec(s.text.slice(t.to-s.from))[0].length;return{from:t.from,to:t.to+h}}l=a.to}}function om(i,e,t,n,r){let s=i.textAfter,o=s.match(/^\s*/)[0].length,l=n&&s.slice(o,o+n.length)==n||r==i.pos+o,a=e?sm(i):null;return a?l?i.column(a.from):i.column(a.to):i.baseIndent+(l?0:i.unit*t)}var lm=200;function $c(){return j.transactionFilter.of(i=>{if(!i.docChanged||!i.isUserEvent("input.type")&&!i.isUserEvent("input.complete"))return i;let e=i.startState.languageDataAt("indentOnInput",i.startState.selection.main.head);if(!e.length)return i;let t=i.newDoc,{head:n}=i.newSelection.main,r=t.lineAt(n);if(n>r.from+lm)return i;let s=t.sliceString(r.from,n);if(!e.some(h=>h.test(s)))return i;let{state:o}=i,l=-1,a=[];for(let{head:h}of o.selection.ranges){let c=o.doc.lineAt(h);if(c.from==l)continue;l=c.from;let f=Ir(o,c.from);if(f==null)continue;let u=/^\s*/.exec(c.text)[0],d=Mn(o,f);u!=d&&a.push({from:c.from,to:c.from+u.length,insert:d})}return a.length?[i,{changes:a,sequential:!0}]:i})}var An=class i{constructor(e,t){this.specs=e;let n;function r(l){let a=Ee.newName();return(n||(n=Object.create(null)))["."+a]=l,a}let s=typeof t.all=="string"?t.all:t.all?r(t.all):void 0,o=t.scope;this.scope=o instanceof Te?l=>l.prop(Sn)==o.data:o?l=>l==o:void 0,this.style=Zo(e.map(l=>({tag:l.tag,class:l.class||r(Object.assign({},l,{tag:null}))})),{all:s}).style,this.module=n?new Ee(n):null,this.themeType=t.themeType}static define(e,t){return new i(e,t||{})}},ol=O.define(),Uc=O.define({combine(i){return i.length?[i[0]]:null}});function nl(i){let e=i.facet(ol);return e.length?e:i.facet(Uc)}function Gc(i,e){let t=[am],n;return i instanceof An&&(i.module&&t.push(T.styleModule.of(i.module)),n=i.themeType),e?.fallback?t.push(Uc.of(i)):n?t.push(ol.computeN([T.darkTheme],r=>r.facet(T.darkTheme)==(n=="dark")?[i]:[])):t.push(ol.of(i)),t}var ll=class{constructor(e){this.markCache=Object.create(null),this.tree=ae(e.state),this.decorations=this.buildDeco(e,nl(e.state)),this.decoratedTo=e.viewport.to}update(e){let t=ae(e.state),n=nl(e.state),r=n!=nl(e.startState),{viewport:s}=e.view,o=e.changes.mapPos(this.decoratedTo,1);t.length<s.to&&!r&&t.type==this.tree.type&&o>=s.to?(this.decorations=this.decorations.map(e.changes),this.decoratedTo=o):(t!=this.tree||e.viewportChanged||r)&&(this.tree=t,this.decorations=this.buildDeco(e.view,n),this.decoratedTo=s.to)}buildDeco(e,t){if(!t||!this.tree.length)return P.none;let n=new Ge;for(let{from:r,to:s}of e.visibleRanges)Pc(this.tree,t,(o,l,a)=>{n.add(o,l,this.markCache[a]||(this.markCache[a]=P.mark({class:a})))},r,s);return n.finish()}},am=_e.high(oe.fromClass(ll,{decorations:i=>i.decorations})),N1=An.define([{tag:k.meta,color:"#404740"},{tag:k.link,textDecoration:"underline"},{tag:k.heading,textDecoration:"underline",fontWeight:"bold"},{tag:k.emphasis,fontStyle:"italic"},{tag:k.strong,fontWeight:"bold"},{tag:k.strikethrough,textDecoration:"line-through"},{tag:k.keyword,color:"#708"},{tag:[k.atom,k.bool,k.url,k.contentSeparator,k.labelName],color:"#219"},{tag:[k.literal,k.inserted],color:"#164"},{tag:[k.string,k.deleted],color:"#a11"},{tag:[k.regexp,k.escape,k.special(k.string)],color:"#e40"},{tag:k.definition(k.variableName),color:"#00f"},{tag:k.local(k.variableName),color:"#30a"},{tag:[k.typeName,k.namespace],color:"#085"},{tag:k.className,color:"#167"},{tag:[k.special(k.variableName),k.macroName],color:"#256"},{tag:k.definition(k.propertyName),color:"#00c"},{tag:k.comment,color:"#940"},{tag:k.invalid,color:"#f00"}]),hm=T.baseTheme({"&.cm-focused .cm-matchingBracket":{backgroundColor:"#328c8252"},"&.cm-focused .cm-nonmatchingBracket":{backgroundColor:"#bb555544"}}),Jc=1e4,Yc="()[]{}",Xc=O.define({combine(i){return Je(i,{afterCursor:!0,brackets:Yc,maxScanDistance:Jc,renderMatch:um})}}),cm=P.mark({class:"cm-matchingBracket"}),fm=P.mark({class:"cm-nonmatchingBracket"});function um(i){let e=[],t=i.matched?cm:fm;return e.push(t.range(i.start.from,i.start.to)),i.end&&e.push(t.range(i.end.from,i.end.to)),e}function Wc(i){let e=[],t=i.facet(Xc);for(let n of i.selection.ranges){if(!n.empty)continue;let r=qe(i,n.head,-1,t)||n.head>0&&qe(i,n.head-1,1,t)||t.afterCursor&&(qe(i,n.head,1,t)||n.head<i.doc.length&&qe(i,n.head+1,-1,t));r&&(e=e.concat(t.renderMatch(r,i)))}return P.set(e,!0)}var dm=oe.fromClass(class{constructor(i){this.paused=!1,this.decorations=Wc(i.state)}update(i){(i.docChanged||i.selectionSet||this.paused)&&(i.view.composing?(this.decorations=this.decorations.map(i.changes),this.paused=!0):(this.decorations=Wc(i.state),this.paused=!1))}},{decorations:i=>i.decorations}),pm=[dm,hm];function Qc(i={}){return[Xc.of(i),pm]}var mm=new L;function al(i,e,t){let n=i.prop(e<0?L.openedBy:L.closedBy);if(n)return n;if(i.name.length==1){let r=t.indexOf(i.name);if(r>-1&&r%2==(e<0?1:0))return[t[r+e]]}return null}function hl(i){let e=i.type.prop(mm);return e?e(i.node):i}function qe(i,e,t,n={}){let r=n.maxScanDistance||Jc,s=n.brackets||Yc,o=ae(i),l=o.resolveInner(e,t);for(let a=l;a;a=a.parent){let h=al(a.type,t,s);if(h&&a.from<a.to){let c=hl(a);if(c&&(t>0?e>=c.from&&e<c.to:e>c.from&&e<=c.to))return gm(i,e,t,a,c,h,s)}}return ym(i,e,t,o,l.type,r,s)}function gm(i,e,t,n,r,s,o){let l=n.parent,a={from:r.from,to:r.to},h=0,c=l?.cursor();if(c&&(t<0?c.childBefore(n.from):c.childAfter(n.to)))do if(t<0?c.to<=n.from:c.from>=n.to){if(h==0&&s.indexOf(c.type.name)>-1&&c.from<c.to){let f=hl(c);return{start:a,end:f?{from:f.from,to:f.to}:void 0,matched:!0}}else if(al(c.type,t,o))h++;else if(al(c.type,-t,o)){if(h==0){let f=hl(c);return{start:a,end:f&&f.from<f.to?{from:f.from,to:f.to}:void 0,matched:!1}}h--}}while(t<0?c.prevSibling():c.nextSibling());return{start:a,matched:!1}}function ym(i,e,t,n,r,s,o){if(t<0?!e:e==i.doc.length)return null;let l=t<0?i.sliceDoc(e-1,e):i.sliceDoc(e,e+1),a=o.indexOf(l);if(a<0||a%2==0!=t>0)return null;let h={from:t<0?e-1:e,to:t>0?e+1:e},c=i.doc.iterRange(e,t>0?i.doc.length:0),f=0;for(let u=0;!c.next().done&&u<=s;){let d=c.value;t<0&&(u+=d.length);let p=e+u*t;for(let m=t>0?0:d.length-1,g=t>0?d.length:-1;m!=g;m+=t){let y=o.indexOf(d[m]);if(!(y<0||n.resolveInner(p+m,1).type!=r))if(y%2==0==t>0)f++;else{if(f==1)return{start:h,end:{from:p+m,to:p+m+1},matched:y>>1==a>>1};f--}}t>0&&(u+=d.length)}return c.done?{start:h,matched:!1}:null}function bm(i){return{name:i.name||"",token:i.token,blankLine:i.blankLine||(()=>{}),startState:i.startState||(()=>!0),copyState:i.copyState||xm,indent:i.indent||(()=>null),languageData:i.languageData||{},tokenTable:i.tokenTable||ul,mergeTokens:i.mergeTokens!==!1}}function xm(i){if(typeof i!="object")return i;let e={};for(let t in i){let n=i[t];e[t]=n instanceof Array?n.slice():n}return e}var jc=new WeakMap,Er=class i extends Te{constructor(e){let t=Yp(e.languageData),n=bm(e),r,s=new class extends fi{createParse(o,l,a){return new cl(r,o,l,a)}};super(t,s,[],e.name),this.topNode=Sm(t,this),r=this,this.streamParser=n,this.stateAfter=new L({perNode:!0}),this.tokenTable=e.tokenTable?new Br(n.tokenTable):wm}static define(e){return new i(e)}getIndent(e){let t,{overrideIndentation:n}=e.options;n&&(t=jc.get(e.state),t!=null&&t<e.pos-1e4&&(t=void 0));let r=fl(this,e.node.tree,e.node.from,e.node.from,t??e.pos),s,o;if(r?(o=r.state,s=r.pos+1):(o=this.streamParser.startState(e.unit),s=e.node.from),e.pos-s>1e4)return null;for(;s<e.pos;){let a=e.state.doc.lineAt(s),h=Math.min(e.pos,a.to);if(a.length){let c=n?n(a.from):-1,f=new di(a.text,e.state.tabSize,e.unit,c<0?void 0:c);for(;f.pos<h-a.from;)ef(this.streamParser.token,f,o)}else this.streamParser.blankLine(o,e.unit);if(h==e.pos)break;s=a.to+1}let l=e.lineAt(e.pos);return n&&t==null&&jc.set(e.state,l.from),this.streamParser.indent(o,/^\s*(.*)/.exec(l.text)[1],e)}get allowsNesting(){return!1}};function fl(i,e,t,n,r){let s=t>=n&&t+e.length<=r&&e.prop(i.stateAfter);if(s)return{state:i.streamParser.copyState(s),pos:t+e.length};for(let o=e.children.length-1;o>=0;o--){let l=e.children[o],a=t+e.positions[o],h=l instanceof K&&a<r&&fl(i,l,a,n,r);if(h)return h}return null}function Zc(i,e,t,n,r){if(r&&t<=0&&n>=e.length)return e;!r&&t==0&&e.type==i.topNode&&(r=!0);for(let s=e.children.length-1;s>=0;s--){let o=e.positions[s],l=e.children[s],a;if(o<n&&l instanceof K){if(!(a=Zc(i,l,t-o,n-o,r)))break;return r?new K(e.type,e.children.slice(0,s).concat(a),e.positions.slice(0,s+1),o+a.length):a}}return null}function km(i,e,t,n,r){for(let s of e){let o=s.from+(s.openStart?25:0),l=s.to-(s.openEnd?25:0),a=o<=t&&l>t&&fl(i,s.tree,0-s.offset,t,l),h;if(a&&a.pos<=n&&(h=Zc(i,s.tree,t+s.offset,a.pos+s.offset,!1)))return{state:a.state,tree:h}}return{state:i.streamParser.startState(r?St(r):4),tree:K.empty}}var cl=class{constructor(e,t,n,r){this.lang=e,this.input=t,this.fragments=n,this.ranges=r,this.stoppedAt=null,this.chunks=[],this.chunkPos=[],this.chunk=[],this.chunkReused=void 0,this.rangeIndex=0,this.to=r[r.length-1].to;let s=mi.get(),o=r[0].from,{state:l,tree:a}=km(e,n,o,this.to,s?.state);this.state=l,this.parsedPos=this.chunkStart=o+a.length;for(let h=0;h<a.children.length;h++)this.chunks.push(a.children[h]),this.chunkPos.push(a.positions[h]);s&&this.parsedPos<s.viewport.from-1e5&&r.some(h=>h.from<=s.viewport.from&&h.to>=s.viewport.from)&&(this.state=this.lang.streamParser.startState(St(s.state)),s.skipUntilInView(this.parsedPos,s.viewport.from),this.parsedPos=s.viewport.from),this.moveRangeIndex()}advance(){let e=mi.get(),t=this.stoppedAt==null?this.to:Math.min(this.to,this.stoppedAt),n=Math.min(t,this.chunkStart+512);for(e&&(n=Math.min(n,e.viewport.to));this.parsedPos<n;)this.parseLine(e);return this.chunkStart<this.parsedPos&&this.finishChunk(),this.parsedPos>=t?this.finish():e&&this.parsedPos>=e.viewport.to?(e.skipUntilInView(this.parsedPos,t),this.finish()):null}stopAt(e){this.stoppedAt=e}lineAfter(e){let t=this.input.chunk(e);if(this.input.lineChunks)t==`
`&&(t="");else{let n=t.indexOf(`
`);n>-1&&(t=t.slice(0,n))}return e+t.length<=this.to?t:t.slice(0,this.to-e)}nextLine(){let e=this.parsedPos,t=this.lineAfter(e),n=e+t.length;for(let r=this.rangeIndex;;){let s=this.ranges[r].to;if(s>=n||(t=t.slice(0,s-(n-t.length)),r++,r==this.ranges.length))break;let o=this.ranges[r].from,l=this.lineAfter(o);t+=l,n=o+l.length}return{line:t,end:n}}skipGapsTo(e,t,n){for(;;){let r=this.ranges[this.rangeIndex].to,s=e+t;if(n>0?r>s:r>=s)break;let o=this.ranges[++this.rangeIndex].from;t+=o-r}return t}moveRangeIndex(){for(;this.ranges[this.rangeIndex].to<this.parsedPos;)this.rangeIndex++}emitToken(e,t,n,r){let s=4;if(this.ranges.length>1){r=this.skipGapsTo(t,r,1),t+=r;let l=this.chunk.length;r=this.skipGapsTo(n,r,-1),n+=r,s+=this.chunk.length-l}let o=this.chunk.length-4;return this.lang.streamParser.mergeTokens&&s==4&&o>=0&&this.chunk[o]==e&&this.chunk[o+2]==t?this.chunk[o+2]=n:this.chunk.push(e,t,n,s),r}parseLine(e){let{line:t,end:n}=this.nextLine(),r=0,{streamParser:s}=this.lang,o=new di(t,e?e.state.tabSize:4,e?St(e.state):2);if(o.eol())s.blankLine(this.state,o.indentUnit);else for(;!o.eol();){let l=ef(s.token,o,this.state);if(l&&(r=this.emitToken(this.lang.tokenTable.resolve(l),this.parsedPos+o.start,this.parsedPos+o.pos,r)),o.start>1e4)break}this.parsedPos=n,this.moveRangeIndex(),this.parsedPos<this.to&&this.parsedPos++}finishChunk(){let e=K.build({buffer:this.chunk,start:this.chunkStart,length:this.parsedPos-this.chunkStart,nodeSet:vm,topID:0,maxBufferLength:512,reused:this.chunkReused});e=new K(e.type,e.children,e.positions,e.length,[[this.lang.stateAfter,this.lang.streamParser.copyState(this.state)]]),this.chunks.push(e),this.chunkPos.push(this.chunkStart-this.ranges[0].from),this.chunk=[],this.chunkReused=void 0,this.chunkStart=this.parsedPos}finish(){return new K(this.lang.topNode,this.chunks,this.chunkPos,this.parsedPos-this.ranges[0].from).balance()}};function ef(i,e,t){e.start=e.pos;for(let n=0;n<10;n++){let r=i(e,t);if(e.pos>e.start)return r}throw new Error("Stream parser failed to advance stream.")}var ul=Object.create(null),yi=[be.none],vm=new Cr(yi),Hc=[],Vc=Object.create(null),tf=Object.create(null);for(let[i,e]of[["variable","variableName"],["variable-2","variableName.special"],["string-2","string.special"],["def","variableName.definition"],["tag","tagName"],["attribute","attributeName"],["type","typeName"],["builtin","variableName.standard"],["qualifier","modifier"],["error","invalid"],["header","heading"],["property","propertyName"]])tf[i]=nf(ul,e);var Br=class{constructor(e){this.extra=e,this.table=Object.assign(Object.create(null),tf)}resolve(e){return e?this.table[e]||(this.table[e]=nf(this.extra,e)):0}},wm=new Br(ul);function il(i,e){Hc.indexOf(i)>-1||(Hc.push(i),console.warn(e))}function nf(i,e){let t=[];for(let l of e.split(" ")){let a=[];for(let h of l.split(".")){let c=i[h]||k[h];c?typeof c=="function"?a.length?a=a.map(c):il(h,`Modifier ${h} used at start of tag`):a.length?il(h,`Tag ${h} used as modifier`):a=Array.isArray(c)?c:[c]:il(h,`Unknown highlighting tag ${h}`)}for(let h of a)t.push(h)}if(!t.length)return 0;let n=e.replace(/ /g,"_"),r=n+" "+t.map(l=>l.id),s=Vc[r];if(s)return s.id;let o=Vc[r]=be.define({id:yi.length,name:n,props:[Lc({[n]:t})]});return yi.push(o),o.id}function Sm(i,e){let t=be.define({id:yi.length,name:"Document",props:[Sn.add(()=>i),zc.add(()=>n=>e.getIndent(n))],top:!0});return yi.push(t),t}var _1={rtl:P.mark({class:"cm-iso",inclusive:!0,attributes:{dir:"rtl"},bidiIsolate:V.RTL}),ltr:P.mark({class:"cm-iso",inclusive:!0,attributes:{dir:"ltr"},bidiIsolate:V.LTR}),auto:P.mark({class:"cm-iso",inclusive:!0,attributes:{dir:"auto"},bidiIsolate:null})};var Cm=i=>{let{state:e}=i,t=e.doc.lineAt(e.selection.main.from),n=xl(i.state,t.from);return n.line?Am(i):n.block?Tm(i):!1};function bl(i,e){return({state:t,dispatch:n})=>{if(t.readOnly)return!1;let r=i(e,t);return r?(n(t.update(r)),!0):!1}}var Am=bl(Em,0);var Mm=bl(uf,0);var Tm=bl((i,e)=>uf(i,e,Dm(e)),0);function xl(i,e){let t=i.languageDataAt("commentTokens",e,1);return t.length?t[0]:{}}var bi=50;function Om(i,{open:e,close:t},n,r){let s=i.sliceDoc(n-bi,n),o=i.sliceDoc(r,r+bi),l=/\s*$/.exec(s)[0].length,a=/^\s*/.exec(o)[0].length,h=s.length-l;if(s.slice(h-e.length,h)==e&&o.slice(a,a+t.length)==t)return{open:{pos:n-l,margin:l&&1},close:{pos:r+a,margin:a&&1}};let c,f;r-n<=2*bi?c=f=i.sliceDoc(n,r):(c=i.sliceDoc(n,n+bi),f=i.sliceDoc(r-bi,r));let u=/^\s*/.exec(c)[0].length,d=/\s*$/.exec(f)[0].length,p=f.length-d-t.length;return c.slice(u,u+e.length)==e&&f.slice(p,p+t.length)==t?{open:{pos:n+u+e.length,margin:/\s/.test(c.charAt(u+e.length))?1:0},close:{pos:r-d-t.length,margin:/\s/.test(f.charAt(p-1))?1:0}}:null}function Dm(i){let e=[];for(let t of i.selection.ranges){let n=i.doc.lineAt(t.from),r=t.to<=n.to?n:i.doc.lineAt(t.to);r.from>n.from&&r.from==t.to&&(r=t.to==n.to+1?n:i.doc.lineAt(t.to-1));let s=e.length-1;s>=0&&e[s].to>n.from?e[s].to=r.to:e.push({from:n.from+/^\s*/.exec(n.text)[0].length,to:r.to})}return e}function uf(i,e,t=e.selection.ranges){let n=t.map(s=>xl(e,s.from).block);if(!n.every(s=>s))return null;let r=t.map((s,o)=>Om(e,n[o],s.from,s.to));if(i!=2&&!r.every(s=>s))return{changes:e.changes(t.map((s,o)=>r[o]?[]:[{from:s.from,insert:n[o].open+" "},{from:s.to,insert:" "+n[o].close}]))};if(i!=1&&r.some(s=>s)){let s=[];for(let o=0,l;o<r.length;o++)if(l=r[o]){let a=n[o],{open:h,close:c}=l;s.push({from:h.pos-a.open.length,to:h.pos+h.margin},{from:c.pos-c.margin,to:c.pos+a.close.length})}return{changes:s}}return null}function Em(i,e,t=e.selection.ranges){let n=[],r=-1;e:for(let{from:s,to:o}of t){let l=n.length,a=1e9,h;for(let c=s;c<=o;){let f=e.doc.lineAt(c);if(h==null&&(h=xl(e,f.from).line,!h))continue e;if(f.from>r&&(s==o||o>f.from)){r=f.from;let u=/^\s*/.exec(f.text)[0].length,d=u==f.length,p=f.text.slice(u,u+h.length)==h?u:-1;u<f.text.length&&u<a&&(a=u),n.push({line:f,comment:p,token:h,indent:u,empty:d,single:!1})}c=f.to+1}if(a<1e9)for(let c=l;c<n.length;c++)n[c].indent<n[c].line.text.length&&(n[c].indent=a);n.length==l+1&&(n[l].single=!0)}if(i!=2&&n.some(s=>s.comment<0&&(!s.empty||s.single))){let s=[];for(let{line:l,token:a,indent:h,empty:c,single:f}of n)(f||!c)&&s.push({from:l.from+h,insert:a+" "});let o=e.changes(s);return{changes:o,selection:e.selection.map(o,1)}}else if(i!=1&&n.some(s=>s.comment>=0)){let s=[];for(let{line:o,comment:l,token:a}of n)if(l>=0){let h=o.from+l,c=h+a.length;o.text[c-o.from]==" "&&c++,s.push({from:h,to:c})}return{changes:s}}return null}var pl=xe.define(),xi=xe.define(),Bm=O.define(),df=O.define({combine(i){return Je(i,{minDepth:100,newGroupDelay:500,joinToEvent:(e,t)=>t},{minDepth:Math.max,newGroupDelay:Math.min,joinToEvent:(e,t)=>(n,r)=>e(n,r)||t(n,r)})}}),pf=te.define({create(){return Kt.empty},update(i,e){let t=e.state.facet(df),n=e.annotation(pl);if(n){let a=ze.fromTransaction(e,n.selection),h=n.side,c=h==0?i.undone:i.done;return a?c=Rr(c,c.length,t.minDepth,a):c=bf(c,e.startState.selection),new Kt(h==0?n.rest:c,h==0?c:n.rest)}let r=e.annotation(xi);if((r=="full"||r=="before")&&(i=i.isolate()),e.annotation(ie.addToHistory)===!1)return e.changes.empty?i:i.addMapping(e.changes.desc);let s=ze.fromTransaction(e),o=e.annotation(ie.time),l=e.annotation(ie.userEvent);return s?i=i.addChanges(s,o,l,t,e):e.selection&&(i=i.addSelection(e.startState.selection,o,l,t.newGroupDelay)),(r=="full"||r=="after")&&(i=i.isolate()),i},toJSON(i){return{done:i.done.map(e=>e.toJSON()),undone:i.undone.map(e=>e.toJSON())}},fromJSON(i){return new Kt(i.done.map(ze.fromJSON),i.undone.map(ze.fromJSON))}});function mf(i={}){return[pf,df.of(i),T.domEventHandlers({beforeinput(e,t){let n=e.inputType=="historyUndo"?gf:e.inputType=="historyRedo"?ml:null;return n?(e.preventDefault(),n(t)):!1}})]}function Pr(i,e){return function({state:t,dispatch:n}){if(!e&&t.readOnly)return!1;let r=t.field(pf,!1);if(!r)return!1;let s=r.pop(i,t,e);return s?(n(s),!0):!1}}var gf=Pr(0,!1),ml=Pr(1,!1),Im=Pr(0,!0),Lm=Pr(1,!0);var ze=class i{constructor(e,t,n,r,s){this.changes=e,this.effects=t,this.mapped=n,this.startSelection=r,this.selectionsAfter=s}setSelAfter(e){return new i(this.changes,this.effects,this.mapped,this.startSelection,e)}toJSON(){var e,t,n;return{changes:(e=this.changes)===null||e===void 0?void 0:e.toJSON(),mapped:(t=this.mapped)===null||t===void 0?void 0:t.toJSON(),startSelection:(n=this.startSelection)===null||n===void 0?void 0:n.toJSON(),selectionsAfter:this.selectionsAfter.map(r=>r.toJSON())}}static fromJSON(e){return new i(e.changes&&me.fromJSON(e.changes),[],e.mapped&&rt.fromJSON(e.mapped),e.startSelection&&b.fromJSON(e.startSelection),e.selectionsAfter.map(b.fromJSON))}static fromTransaction(e,t){let n=Re;for(let r of e.startState.facet(Bm)){let s=r(e);s.length&&(n=n.concat(s))}return!n.length&&e.changes.empty?null:new i(e.changes.invert(e.startState.doc),n,void 0,t||e.startState.selection,Re)}static selection(e){return new i(void 0,Re,void 0,void 0,e)}};function Rr(i,e,t,n){let r=e+1>t+20?e-t-1:0,s=i.slice(r,e);return s.push(n),s}function Rm(i,e){let t=[],n=!1;return i.iterChangedRanges((r,s)=>t.push(r,s)),e.iterChangedRanges((r,s,o,l)=>{for(let a=0;a<t.length;){let h=t[a++],c=t[a++];l>=h&&o<=c&&(n=!0)}}),n}function Pm(i,e){return i.ranges.length==e.ranges.length&&i.ranges.filter((t,n)=>t.empty!=e.ranges[n].empty).length===0}function yf(i,e){return i.length?e.length?i.concat(e):i:e}var Re=[],Nm=200;function bf(i,e){if(i.length){let t=i[i.length-1],n=t.selectionsAfter.slice(Math.max(0,t.selectionsAfter.length-Nm));return n.length&&n[n.length-1].eq(e)?i:(n.push(e),Rr(i,i.length-1,1e9,t.setSelAfter(n)))}else return[ze.selection([e])]}function _m(i){let e=i[i.length-1],t=i.slice();return t[i.length-1]=e.setSelAfter(e.selectionsAfter.slice(0,e.selectionsAfter.length-1)),t}function dl(i,e){if(!i.length)return i;let t=i.length,n=Re;for(;t;){let r=Fm(i[t-1],e,n);if(r.changes&&!r.changes.empty||r.effects.length){let s=i.slice(0,t);return s[t-1]=r,s}else e=r.mapped,t--,n=r.selectionsAfter}return n.length?[ze.selection(n)]:Re}function Fm(i,e,t){let n=yf(i.selectionsAfter.length?i.selectionsAfter.map(l=>l.map(e)):Re,t);if(!i.changes)return ze.selection(n);let r=i.changes.map(e),s=e.mapDesc(i.changes,!0),o=i.mapped?i.mapped.composeDesc(s):s;return new ze(r,R.mapEffects(i.effects,e),o,i.startSelection.map(s),n)}var Wm=/^(input\.type|delete)($|\.)/,Kt=class i{constructor(e,t,n=0,r=void 0){this.done=e,this.undone=t,this.prevTime=n,this.prevUserEvent=r}isolate(){return this.prevTime?new i(this.done,this.undone):this}addChanges(e,t,n,r,s){let o=this.done,l=o[o.length-1];return l&&l.changes&&!l.changes.empty&&e.changes&&(!n||Wm.test(n))&&(!l.selectionsAfter.length&&t-this.prevTime<r.newGroupDelay&&r.joinToEvent(s,Rm(l.changes,e.changes))||n=="input.type.compose")?o=Rr(o,o.length-1,r.minDepth,new ze(e.changes.compose(l.changes),yf(R.mapEffects(e.effects,l.changes),l.effects),l.mapped,l.startSelection,Re)):o=Rr(o,o.length,r.minDepth,e),new i(o,Re,t,n)}addSelection(e,t,n,r){let s=this.done.length?this.done[this.done.length-1].selectionsAfter:Re;return s.length>0&&t-this.prevTime<r&&n==this.prevUserEvent&&n&&/^select($|\.)/.test(n)&&Pm(s[s.length-1],e)?this:new i(bf(this.done,e),this.undone,t,n)}addMapping(e){return new i(dl(this.done,e),dl(this.undone,e),this.prevTime,this.prevUserEvent)}pop(e,t,n){let r=e==0?this.done:this.undone;if(r.length==0)return null;let s=r[r.length-1],o=s.selectionsAfter[0]||(s.startSelection?s.startSelection.map(s.changes.invertedDesc,1):t.selection);if(n&&s.selectionsAfter.length)return t.update({selection:s.selectionsAfter[s.selectionsAfter.length-1],annotations:pl.of({side:e,rest:_m(r),selection:o}),userEvent:e==0?"select.undo":"select.redo",scrollIntoView:!0});if(s.changes){let l=r.length==1?Re:r.slice(0,r.length-1);return s.mapped&&(l=dl(l,s.mapped)),t.update({changes:s.changes,selection:s.startSelection,effects:s.effects,annotations:pl.of({side:e,rest:l,selection:o}),filter:!1,userEvent:e==0?"undo":"redo",scrollIntoView:!0})}else return null}};Kt.empty=new Kt(Re,Re);var xf=[{key:"Mod-z",run:gf,preventDefault:!0},{key:"Mod-y",mac:"Mod-Shift-z",run:ml,preventDefault:!0},{linux:"Ctrl-Shift-z",run:ml,preventDefault:!0},{key:"Mod-u",run:Im,preventDefault:!0},{key:"Alt-u",mac:"Mod-Shift-u",run:Lm,preventDefault:!0}];function Tn(i,e){return b.create(i.ranges.map(e),i.mainIndex)}function Ke(i,e){return i.update({selection:e,scrollIntoView:!0,userEvent:"select"})}function $e({state:i,dispatch:e},t){let n=Tn(i.selection,t);return n.eq(i.selection,!0)?!1:(e(Ke(i,n)),!0)}function Nr(i,e){return b.cursor(e?i.to:i.from)}function kf(i,e){return $e(i,t=>t.empty?i.moveByChar(t,e):Nr(t,e))}function pe(i){return i.textDirectionAt(i.state.selection.main.head)==V.LTR}var vf=i=>kf(i,!pe(i)),wf=i=>kf(i,pe(i));function Sf(i,e){return $e(i,t=>t.empty?i.moveByGroup(t,e):Nr(t,e))}var jm=i=>Sf(i,!pe(i)),Hm=i=>Sf(i,pe(i));var U1=typeof Intl<"u"&&Intl.Segmenter?new Intl.Segmenter(void 0,{granularity:"word"}):null;function Vm(i,e,t){if(e.type.prop(t))return!0;let n=e.to-e.from;return n&&(n>2||/[^\s,.;:]/.test(i.sliceDoc(e.from,e.to)))||e.firstChild}function _r(i,e,t){let n=ae(i).resolveInner(e.head),r=t?L.closedBy:L.openedBy;for(let a=e.head;;){let h=t?n.childAfter(a):n.childBefore(a);if(!h)break;Vm(i,h,r)?n=h:a=t?h.to:h.from}let s=n.type.prop(r),o,l;return s&&(o=t?qe(i,n.from,1):qe(i,n.to,-1))&&o.matched?l=t?o.end.to:o.end.from:l=t?n.to:n.from,b.cursor(l,t?-1:1)}var qm=i=>$e(i,e=>_r(i.state,e,!pe(i))),zm=i=>$e(i,e=>_r(i.state,e,pe(i)));function Cf(i,e){return $e(i,t=>{if(!t.empty)return Nr(t,e);let n=i.moveVertically(t,e);return n.head!=t.head?n:i.moveToLineBoundary(t,e)})}var Af=i=>Cf(i,!1),Mf=i=>Cf(i,!0);function Tf(i){let e=i.scrollDOM.clientHeight<i.scrollDOM.scrollHeight-2,t=0,n=0,r;if(e){for(let s of i.state.facet(T.scrollMargins)){let o=s(i);o?.top&&(t=Math.max(o?.top,t)),o?.bottom&&(n=Math.max(o?.bottom,n))}r=i.scrollDOM.clientHeight-t-n}else r=(i.dom.ownerDocument.defaultView||window).innerHeight;return{marginTop:t,marginBottom:n,selfScroll:e,height:Math.max(i.defaultLineHeight,r-5)}}function Of(i,e){let t=Tf(i),{state:n}=i,r=Tn(n.selection,o=>o.empty?i.moveVertically(o,e,t.height):Nr(o,e));if(r.eq(n.selection))return!1;let s;if(t.selfScroll){let o=i.coordsAtPos(n.selection.main.head),l=i.scrollDOM.getBoundingClientRect(),a=l.top+t.marginTop,h=l.bottom-t.marginBottom;o&&o.top>a&&o.bottom<h&&(s=T.scrollIntoView(r.main.head,{y:"start",yMargin:o.top-a}))}return i.dispatch(Ke(n,r),{effects:s}),!0}var rf=i=>Of(i,!1),gl=i=>Of(i,!0);function Ct(i,e,t){let n=i.lineBlockAt(e.head),r=i.moveToLineBoundary(e,t);if(r.head==e.head&&r.head!=(t?n.to:n.from)&&(r=i.moveToLineBoundary(e,t,!1)),!t&&r.head==n.from&&n.length){let s=/^\s*/.exec(i.state.sliceDoc(n.from,Math.min(n.from+100,n.to)))[0].length;s&&e.head!=n.from+s&&(r=b.cursor(n.from+s))}return r}var Km=i=>$e(i,e=>Ct(i,e,!0)),$m=i=>$e(i,e=>Ct(i,e,!1)),Um=i=>$e(i,e=>Ct(i,e,!pe(i))),Gm=i=>$e(i,e=>Ct(i,e,pe(i))),Jm=i=>$e(i,e=>i.moveToLineBoundary(e,!1,!1)),Ym=i=>$e(i,e=>i.moveToLineBoundary(e,!0,!1));function Xm(i,e,t){let n=!1,r=Tn(i.selection,s=>{let o=qe(i,s.head,-1)||qe(i,s.head,1)||s.head>0&&qe(i,s.head-1,1)||s.head<i.doc.length&&qe(i,s.head+1,-1);if(!o||!o.end)return s;n=!0;let l=o.start.from==s.head?o.end.to:o.end.from;return t?b.range(s.anchor,l):b.cursor(l)});return n?(e(Ke(i,r)),!0):!1}var Qm=({state:i,dispatch:e})=>Xm(i,e,!1);function Pe(i,e,t){let n=Tn(i.state.selection,r=>{r.undirectional&&r.head>=r.anchor!=e&&(r=b.range(r.head,r.anchor));let s=t(r);return b.range(r.anchor,s.head,s.goalColumn,s.bidiLevel||void 0,s.assoc)});return n.eq(i.state.selection)?!1:(i.dispatch(Ke(i.state,n)),!0)}function Df(i,e){return Pe(i,e,t=>i.moveByChar(t,e))}var Ef=i=>Df(i,!pe(i)),Bf=i=>Df(i,pe(i));function If(i,e){return Pe(i,e,t=>i.moveByGroup(t,e))}var Zm=i=>If(i,!pe(i)),eg=i=>If(i,pe(i));var tg=i=>{let e=!pe(i);return Pe(i,e,t=>_r(i.state,t,e))},ng=i=>{let e=pe(i);return Pe(i,e,t=>_r(i.state,t,e))};function Lf(i,e){return Pe(i,e,t=>i.moveVertically(t,e))}var Rf=i=>Lf(i,!1),Pf=i=>Lf(i,!0);function Nf(i,e){return Pe(i,e,t=>i.moveVertically(t,e,Tf(i).height))}var sf=i=>Nf(i,!1),of=i=>Nf(i,!0),ig=i=>Pe(i,!0,e=>Ct(i,e,!0)),rg=i=>Pe(i,!1,e=>Ct(i,e,!1)),sg=i=>{let e=!pe(i);return Pe(i,e,t=>Ct(i,t,e))},og=i=>{let e=pe(i);return Pe(i,e,t=>Ct(i,t,e))},lg=i=>Pe(i,!1,e=>b.cursor(i.lineBlockAt(e.head).from)),ag=i=>Pe(i,!0,e=>b.cursor(i.lineBlockAt(e.head).to)),lf=({state:i,dispatch:e})=>(e(Ke(i,{anchor:0})),!0),af=({state:i,dispatch:e})=>(e(Ke(i,{anchor:i.doc.length})),!0),hf=({state:i,dispatch:e})=>(e(Ke(i,{anchor:i.selection.main.anchor,head:0})),!0),cf=({state:i,dispatch:e})=>(e(Ke(i,{anchor:i.selection.main.anchor,head:i.doc.length})),!0),hg=({state:i,dispatch:e})=>(e(i.update({selection:{anchor:0,head:i.doc.length},userEvent:"select"})),!0),cg=({state:i,dispatch:e})=>{let t=Fr(i).map(({from:n,to:r})=>b.undirectionalRange(n,Math.min(r+1,i.doc.length)));return e(i.update({selection:b.create(t),userEvent:"select"})),!0},fg=({state:i,dispatch:e})=>{let t=Tn(i.selection,n=>{let r=ae(i),s=r.resolveStack(n.from,1);if(n.empty){let o=r.resolveStack(n.from,-1);o.node.from>=s.node.from&&o.node.to<=s.node.to&&(s=o)}for(let o=s;o;o=o.next){let{node:l}=o;if((l.from<n.from&&l.to>=n.to||l.to>n.to&&l.from<=n.from)&&o.next)return b.undirectionalRange(l.from,l.to)}return n});return t.eq(i.selection)?!1:(e(Ke(i,t)),!0)};function _f(i,e){let{state:t}=i,n=t.selection,r=t.selection.ranges.slice();for(let s of t.selection.ranges){let o=t.doc.lineAt(s.head);if(e?o.to<i.state.doc.length:o.from>0)for(let l=s;;){let a=i.moveVertically(l,e);if(a.head<o.from||a.head>o.to){r.some(h=>h.head==a.head)||r.push(a);break}else{if(a.head==l.head)break;l=a}}}return r.length==n.ranges.length?!1:(i.dispatch(Ke(t,b.create(r,r.length-1))),!0)}var ug=i=>_f(i,!1),dg=i=>_f(i,!0),pg=({state:i,dispatch:e})=>{let t=i.selection,n=null;return t.ranges.length>1?n=b.create([t.main]):t.main.empty||(n=b.create([b.cursor(t.main.head)])),n?(e(Ke(i,n)),!0):!1};function ki(i,e){if(i.state.readOnly)return!1;let t="delete.selection",{state:n}=i,r=n.changeByRange(s=>{let{from:o,to:l}=s;if(o==l){let a=e(s);a<o?(t="delete.backward",a=Lr(i,a,!1)):a>o&&(t="delete.forward",a=Lr(i,a,!0)),o=Math.min(o,a),l=Math.max(l,a)}else o=Lr(i,o,!1),l=Lr(i,l,!0);return o==l?{range:s}:{changes:{from:o,to:l},range:b.cursor(o,o<s.head?-1:1)}});return r.changes.empty?!1:(i.dispatch(n.update(r,{scrollIntoView:!0,userEvent:t,effects:t=="delete.selection"?T.announce.of(n.phrase("Selection deleted")):void 0})),!0)}function Lr(i,e,t){if(i instanceof T)for(let n of i.state.facet(T.atomicRanges).map(r=>r(i)))n.between(e,e,(r,s)=>{r<e&&s>e&&(e=t?s:r)});return e}var Ff=(i,e,t)=>ki(i,n=>{let r=n.from,{state:s}=i,o=s.doc.lineAt(r),l,a;if(t&&!e&&r>o.from&&r<o.from+200&&!/[^ \t]/.test(l=o.text.slice(0,r-o.from))){if(l[l.length-1]=="	")return r-1;let h=Rt(l,s.tabSize),c=h%St(s)||St(s);for(let f=0;f<c&&l[l.length-1-f]==" ";f++)r--;a=r}else a=Z(o.text,r-o.from,e,e)+o.from,a==r&&o.number!=(e?s.doc.lines:1)?a+=e?1:-1:!e&&/[\ufe00-\ufe0f]/.test(o.text.slice(a-o.from,r-o.from))&&(a=Z(o.text,a-o.from,!1,!1)+o.from);return a}),yl=i=>Ff(i,!1,!0);var Wf=i=>Ff(i,!0,!1),jf=(i,e)=>ki(i,t=>{let n=t.head,{state:r}=i,s=r.doc.lineAt(n),o=r.charCategorizer(n);for(let l=null;;){if(n==(e?s.to:s.from)){n==t.head&&s.number!=(e?r.doc.lines:1)&&(n+=e?1:-1);break}let a=Z(s.text,n-s.from,e)+s.from,h=s.text.slice(Math.min(n,a)-s.from,Math.max(n,a)-s.from),c=o(h);if(l!=null&&c!=l)break;(h!=" "||n!=t.head)&&(l=c),n=a}return n}),Hf=i=>jf(i,!1),mg=i=>jf(i,!0);var gg=i=>ki(i,e=>{let t=i.lineBlockAt(e.head).to;return e.head<t?t:Math.min(i.state.doc.length,e.head+1)});var yg=i=>ki(i,e=>{let t=i.moveToLineBoundary(e,!1).head;return e.head>t?t:Math.max(0,e.head-1)}),bg=i=>ki(i,e=>{let t=i.moveToLineBoundary(e,!0).head;return e.head<t?t:Math.min(i.state.doc.length,e.head+1)});var xg=({state:i,dispatch:e})=>{if(i.readOnly)return!1;let t=i.changeByRange(n=>({changes:{from:n.from,to:n.to,insert:N.of(["",""])},range:b.cursor(n.from)}));return e(i.update(t,{scrollIntoView:!0,userEvent:"input"})),!0},kg=({state:i,dispatch:e})=>{if(i.readOnly)return!1;let t=i.changeByRange(n=>{if(!n.empty||n.from==0||n.from==i.doc.length)return{range:n};let r=n.from,s=i.doc.lineAt(r),o=r==s.from?r-1:Z(s.text,r-s.from,!1)+s.from,l=r==s.to?r+1:Z(s.text,r-s.from,!0)+s.from;return{changes:{from:o,to:l,insert:i.doc.slice(r,l).append(i.doc.slice(o,r))},range:b.cursor(l)}});return t.changes.empty?!1:(e(i.update(t,{scrollIntoView:!0,userEvent:"move.character"})),!0)};function Fr(i){let e=[],t=-1;for(let n of i.selection.ranges){let r=i.doc.lineAt(n.from),s=i.doc.lineAt(n.to);if(!n.empty&&n.to==s.from&&(s=i.doc.lineAt(n.to-1)),t>=r.number){let o=e[e.length-1];o.to=s.to,o.ranges.push(n)}else e.push({from:r.from,to:s.to,ranges:[n]});t=s.number+1}return e}function Vf(i,e,t){if(i.readOnly)return!1;let n=[],r=[];for(let s of Fr(i)){if(t?s.to==i.doc.length:s.from==0)continue;let o=i.doc.lineAt(t?s.to+1:s.from-1),l=o.length+1;if(t){n.push({from:s.to,to:o.to},{from:s.from,insert:o.text+i.lineBreak});for(let a of s.ranges)r.push(b.range(Math.min(i.doc.length,a.anchor+l),Math.min(i.doc.length,a.head+l)))}else{n.push({from:o.from,to:s.from},{from:s.to,insert:i.lineBreak+o.text});for(let a of s.ranges)r.push(b.range(a.anchor-l,a.head-l))}}return n.length?(e(i.update({changes:n,scrollIntoView:!0,selection:b.create(r,i.selection.mainIndex),userEvent:"move.line"})),!0):!1}var vg=({state:i,dispatch:e})=>Vf(i,e,!1),wg=({state:i,dispatch:e})=>Vf(i,e,!0);function qf(i,e,t){if(i.readOnly)return!1;let n=[];for(let s of Fr(i))t?n.push({from:s.from,insert:i.doc.slice(s.from,s.to)+i.lineBreak}):n.push({from:s.to,insert:i.lineBreak+i.doc.slice(s.from,s.to)});let r=i.changes(n);return e(i.update({changes:r,selection:i.selection.map(r,t?1:-1),scrollIntoView:!0,userEvent:"input.copyline"})),!0}var Sg=({state:i,dispatch:e})=>qf(i,e,!1),Cg=({state:i,dispatch:e})=>qf(i,e,!0),Ag=i=>{if(i.state.readOnly)return!1;let{state:e}=i,t=e.changes(Fr(e).map(({from:r,to:s})=>(r>0?r--:s<e.doc.length&&s++,{from:r,to:s}))),n=Tn(e.selection,r=>{let s;if(i.lineWrapping){let o=i.lineBlockAt(r.head),l=i.coordsAtPos(r.head,r.assoc||1);l&&(s=o.bottom+i.documentTop-l.bottom+i.defaultLineHeight/2)}return i.moveVertically(r,!0,s)}).map(t);return i.dispatch({changes:t,selection:n,scrollIntoView:!0,userEvent:"delete.line"}),!0};function Mg(i,e){if(/\(\)|\[\]|\{\}/.test(i.sliceDoc(e-1,e+1)))return{from:e,to:e};let t=ae(i).resolveInner(e),n=t.childBefore(e),r=t.childAfter(e),s;return n&&r&&n.to<=e&&r.from>=e&&(s=n.type.prop(L.closedBy))&&s.indexOf(r.name)>-1&&i.doc.lineAt(n.to).from==i.doc.lineAt(r.from).from&&!/\S/.test(i.sliceDoc(n.to,r.from))?{from:n.to,to:r.from}:null}var ff=zf(!1),Tg=zf(!0);function zf(i){return({state:e,dispatch:t})=>{if(e.readOnly)return!1;let n=e.changeByRange(r=>{let{from:s,to:o}=r,l=e.doc.lineAt(s),a=!i&&s==o&&Mg(e,s);i&&(s=o=(o<=l.to?l:e.doc.lineAt(o)).to);let h=new qt(e,{simulateBreak:s,simulateDoubleBreak:!!a}),c=Ir(h,s);for(c==null&&(c=Rt(/^\s*/.exec(e.doc.lineAt(s).text)[0],e.tabSize));o<l.to&&/\s/.test(l.text[o-l.from]);)o++;a?{from:s,to:o}=a:s>l.from&&s<l.from+100&&!/\S/.test(l.text.slice(0,s))&&(s=l.from);let f=["",Mn(e,c)];return a&&f.push(Mn(e,h.lineIndent(l.from,-1))),{changes:{from:s,to:o,insert:N.of(f)},range:b.cursor(s+1+f[1].length)}});return t(e.update(n,{scrollIntoView:!0,userEvent:"input"})),!0}}function kl(i,e){let t=-1;return i.changeByRange(n=>{let r=[];for(let o=n.from;o<=n.to;){let l=i.doc.lineAt(o);l.number>t&&(n.empty||n.to>l.from)&&(e(l,r,n),t=l.number),o=l.to+1}let s=i.changes(r);return{changes:r,range:b.range(s.mapPos(n.anchor,1),s.mapPos(n.head,1))}})}var Og=({state:i,dispatch:e})=>{if(i.readOnly)return!1;let t=Object.create(null),n=new qt(i,{overrideIndentation:s=>{let o=t[s];return o??-1}}),r=kl(i,(s,o,l)=>{let a=Ir(n,s.from);if(a==null)return;/\S/.test(s.text)||(a=0);let h=/^\s*/.exec(s.text)[0],c=Mn(i,a);(h!=c||l.from<s.from+h.length)&&(t[s.from]=a,o.push({from:s.from,to:s.from+h.length,insert:c}))});return r.changes.empty||e(i.update(r,{userEvent:"indent"})),!0},Dg=({state:i,dispatch:e})=>i.readOnly?!1:(e(i.update(kl(i,(t,n)=>{n.push({from:t.from,insert:i.facet(zt)})}),{userEvent:"input.indent"})),!0),Eg=({state:i,dispatch:e})=>i.readOnly?!1:(e(i.update(kl(i,(t,n)=>{let r=/^\s*/.exec(t.text)[0];if(!r)return;let s=Rt(r,i.tabSize),o=0,l=Mn(i,Math.max(0,s-St(i)));for(;o<r.length&&o<l.length&&r.charCodeAt(o)==l.charCodeAt(o);)o++;n.push({from:t.from+o,to:t.from+r.length,insert:l.slice(o)})}),{userEvent:"delete.dedent"})),!0),Bg=i=>(i.setTabFocusMode(),!0);var Ig=[{key:"Ctrl-b",run:vf,shift:Ef,preventDefault:!0},{key:"Ctrl-f",run:wf,shift:Bf},{key:"Ctrl-p",run:Af,shift:Rf},{key:"Ctrl-n",run:Mf,shift:Pf},{key:"Ctrl-a",run:Jm,shift:lg},{key:"Ctrl-e",run:Ym,shift:ag},{key:"Ctrl-d",run:Wf},{key:"Ctrl-h",run:yl},{key:"Ctrl-k",run:gg},{key:"Ctrl-Alt-h",run:Hf},{key:"Ctrl-o",run:xg},{key:"Ctrl-t",run:kg},{key:"Ctrl-v",run:gl}],Lg=[{key:"ArrowLeft",run:vf,shift:Ef,preventDefault:!0},{key:"Mod-ArrowLeft",mac:"Alt-ArrowLeft",run:jm,shift:Zm,preventDefault:!0},{mac:"Cmd-ArrowLeft",run:Um,shift:sg,preventDefault:!0},{key:"ArrowRight",run:wf,shift:Bf,preventDefault:!0},{key:"Mod-ArrowRight",mac:"Alt-ArrowRight",run:Hm,shift:eg,preventDefault:!0},{mac:"Cmd-ArrowRight",run:Gm,shift:og,preventDefault:!0},{key:"ArrowUp",run:Af,shift:Rf,preventDefault:!0},{mac:"Cmd-ArrowUp",run:lf,shift:hf},{mac:"Ctrl-ArrowUp",run:rf,shift:sf},{key:"ArrowDown",run:Mf,shift:Pf,preventDefault:!0},{mac:"Cmd-ArrowDown",run:af,shift:cf},{mac:"Ctrl-ArrowDown",run:gl,shift:of},{key:"PageUp",run:rf,shift:sf},{key:"PageDown",run:gl,shift:of},{key:"Home",run:$m,shift:rg,preventDefault:!0},{key:"Mod-Home",run:lf,shift:hf},{key:"End",run:Km,shift:ig,preventDefault:!0},{key:"Mod-End",run:af,shift:cf},{key:"Enter",run:ff,shift:ff},{key:"Mod-a",run:hg},{key:"Backspace",run:yl,shift:yl,preventDefault:!0},{key:"Delete",run:Wf,preventDefault:!0},{key:"Mod-Backspace",mac:"Alt-Backspace",run:Hf,preventDefault:!0},{key:"Mod-Delete",mac:"Alt-Delete",run:mg,preventDefault:!0},{mac:"Mod-Backspace",run:yg,preventDefault:!0},{mac:"Mod-Delete",run:bg,preventDefault:!0}].concat(Ig.map(i=>({mac:i.key,run:i.run,shift:i.shift}))),Kf=[{key:"Alt-ArrowLeft",mac:"Ctrl-ArrowLeft",run:qm,shift:tg},{key:"Alt-ArrowRight",mac:"Ctrl-ArrowRight",run:zm,shift:ng},{key:"Alt-ArrowUp",run:vg},{key:"Shift-Alt-ArrowUp",run:Sg},{key:"Alt-ArrowDown",run:wg},{key:"Shift-Alt-ArrowDown",run:Cg},{key:"Mod-Alt-ArrowUp",run:ug},{key:"Mod-Alt-ArrowDown",run:dg},{key:"Escape",run:pg},{key:"Mod-Enter",run:Tg},{key:"Alt-l",mac:"Ctrl-l",run:cg},{key:"Mod-i",run:fg,preventDefault:!0},{key:"Mod-[",run:Eg},{key:"Mod-]",run:Dg},{key:"Mod-Alt-\\",run:Og},{key:"Shift-Mod-k",run:Ag},{key:"Shift-Mod-\\",run:Qm},{key:"Mod-/",run:Cm},{key:"Alt-A",mac:"Ctrl-A",run:Mm},{key:"Ctrl-m",mac:"Shift-Alt-m",run:Bg}].concat(Lg);var jr=class{constructor(e,t,n,r){this.state=e,this.pos=t,this.explicit=n,this.view=r,this.abortListeners=[],this.abortOnDocChange=!1}tokenBefore(e){let t=ae(this.state).resolveInner(this.pos,-1);for(;t&&e.indexOf(t.name)<0;)t=t.parent;return t?{from:t.from,to:this.pos,text:this.state.sliceDoc(t.from,this.pos),type:t.type}:null}matchBefore(e){let t=this.state.doc.lineAt(this.pos),n=Math.max(t.from,this.pos-250),r=t.text.slice(n-t.from,this.pos-t.from),s=r.search(Zf(e,!1));return s<0?null:{from:n+s,to:this.pos,text:r.slice(s)}}get aborted(){return this.abortListeners==null}addEventListener(e,t,n){e=="abort"&&this.abortListeners&&(this.abortListeners.push(t),n&&n.onDocChange&&(this.abortOnDocChange=!0))}};function $f(i){let e=Object.keys(i).join(""),t=/\w/.test(e);return t&&(e=e.replace(/\w/g,"")),`[${t?"\\w":""}${e.replace(/[^\w\s]/g,"\\$&")}]`}function Rg(i){let e=Object.create(null),t=Object.create(null);for(let{label:r}of i){e[r[0]]=!0;for(let s=1;s<r.length;s++)t[r[s]]=!0}let n=$f(e)+$f(t)+"*$";return[new RegExp("^"+n),new RegExp(n)]}function Pg(i){let e=i.map(r=>typeof r=="string"?{label:r}:r),[t,n]=e.every(r=>/^\w+$/.test(r.label))?[/\w*$/,/\w+$/]:Rg(e);return r=>{let s=r.matchBefore(n);return s||r.explicit?{from:s?s.from:r.pos,options:e,validFor:t}:null}}var Hr=class{constructor(e,t,n,r){this.completion=e,this.source=t,this.match=n,this.score=r}};function Ut(i){return i.selection.main.from}function Zf(i,e){var t;let{source:n}=i,r=e&&n[0]!="^",s=n[n.length-1]!="$";return!r&&!s?i:new RegExp(`${r?"^":""}(?:${n})${s?"$":""}`,(t=i.flags)!==null&&t!==void 0?t:i.ignoreCase?"i":"")}var eu=xe.define();function Ng(i,e,t,n){let{main:r}=i.selection,s=t-r.from,o=n-r.from;return{...i.changeByRange(l=>{if(l!=r&&t!=n&&i.sliceDoc(l.from+s,l.from+o)!=i.sliceDoc(t,n))return{range:l};let a=i.toText(e);return{changes:{from:l.from+s,to:n==r.from?l.to:l.from+o,insert:a},range:b.cursor(l.from+s+a.length)}}),scrollIntoView:!0,userEvent:"input.complete"}}var Uf=new WeakMap;function _g(i){if(!Array.isArray(i))return i;let e=Uf.get(i);return e||Uf.set(i,e=Pg(i)),e}var Vr=R.define(),vi=R.define(),Cl=class{constructor(e){this.pattern=e,this.chars=[],this.folded=[],this.any=[],this.precise=[],this.byWord=[],this.score=0,this.matched=[];for(let t=0;t<e.length;){let n=ue(e,t),r=Ae(n);this.chars.push(n);let s=e.slice(t,t+r),o=s.toUpperCase();this.folded.push(ue(o==s?s.toLowerCase():o,0)),t+=r}this.astral=e.length!=this.chars.length}ret(e,t){return this.score=e,this.matched=t,this}match(e){if(this.pattern.length==0)return this.ret(-100,[]);if(e.length<this.pattern.length)return null;let{chars:t,folded:n,any:r,precise:s,byWord:o}=this;if(t.length==1){let w=ue(e,0),x=Ae(w),D=x==e.length?0:-100;if(w!=t[0])if(w==n[0])D+=-200;else return null;return this.ret(D,[0,x])}let l=e.indexOf(this.pattern);if(l==0)return this.ret(e.length==this.pattern.length?0:-100,[0,this.pattern.length]);let a=t.length,h=0;if(l<0){for(let w=0,x=Math.min(e.length,200);w<x&&h<a;){let D=ue(e,w);(D==t[h]||D==n[h])&&(r[h++]=w),w+=Ae(D)}if(h<a)return null}let c=0,f=0,u=!1,d=0,p=-1,m=-1,g=/[a-z]/.test(e),y=!0;for(let w=0,x=Math.min(e.length,200),D=0;w<x&&f<a;){let M=ue(e,w);l<0&&(c<a&&M==t[c]&&(s[c++]=w),d<a&&(M==t[d]||M==n[d]?(d==0&&(p=w),m=w+1,d++):d=0));let S,v=M<255?M>=48&&M<=57||M>=97&&M<=122?2:M>=65&&M<=90?1:0:(S=Hn(M))!=S.toLowerCase()?1:S!=S.toUpperCase()?2:0;(!w||v==1&&g||D==0&&v!=0)&&(t[f]==M||n[f]==M&&(u=!0)?o[f++]=w:o.length&&(y=!1)),D=v,w+=Ae(M)}return f==a&&o[0]==0&&y?this.result(-100+(u?-200:0),o,e):d==a&&p==0?this.ret(-200-e.length+(m==e.length?0:-100),[0,m]):l>-1?this.ret(-700-e.length,[l,l+this.pattern.length]):d==a?this.ret(-900-e.length,[p,m]):f==a?this.result(-100+(u?-200:0)+-700+(y?0:-1100),o,e):t.length==2?null:this.result((r[0]?-700:0)+-200+-1100,r,e)}result(e,t,n){let r=[],s=0;for(let o of t){let l=o+(this.astral?Ae(ue(n,o)):1);s&&r[s-1]==o?r[s-1]=l:(r[s++]=o,r[s++]=l)}return this.ret(e-n.length,r)}},Al=class{constructor(e){this.pattern=e,this.matched=[],this.score=0,this.folded=e.toLowerCase()}match(e){if(e.length<this.pattern.length)return null;let t=e.slice(0,this.pattern.length),n=t==this.pattern?0:t.toLowerCase()==this.folded?-200:null;return n==null?null:(this.matched=[0,t.length],this.score=n+(e.length==this.pattern.length?0:-100),this)}},le=O.define({combine(i){return Je(i,{activateOnTyping:!0,activateOnCompletion:()=>!1,activateOnTypingDelay:100,selectOnOpen:!0,override:null,closeOnBlur:!0,maxRenderedOptions:100,defaultKeymap:!0,tooltipClass:()=>"",optionClass:()=>"",aboveCursor:!1,icons:!0,addToOptions:[],positionInfo:Fg,filterStrict:!1,compareCompletions:(e,t)=>(e.sortText||e.label).localeCompare(t.sortText||t.label),interactionDelay:75,updateSyncTime:100},{defaultKeymap:(e,t)=>e&&t,closeOnBlur:(e,t)=>e&&t,icons:(e,t)=>e&&t,tooltipClass:(e,t)=>n=>Gf(e(n),t(n)),optionClass:(e,t)=>n=>Gf(e(n),t(n)),addToOptions:(e,t)=>e.concat(t),filterStrict:(e,t)=>e||t})}});function Gf(i,e){return i?e?i+" "+e:i:e}function Fg(i,e,t,n,r,s){let o=i.textDirection==V.RTL,l=o,a=!1,h="top",c,f,u=e.left-r.left,d=r.right-e.right,p=n.right-n.left,m=n.bottom-n.top;if(l&&u<Math.min(p,d)?l=!1:!l&&d<Math.min(p,u)&&(l=!0),p<=(l?u:d))c=Math.max(r.top,Math.min(t.top,r.bottom-m))-e.top,f=Math.min(400,l?u:d);else{a=!0,f=Math.min(400,(o?e.right:r.right-e.left)-30);let w=r.bottom-e.bottom;w>=m||w>e.top?c=t.bottom-e.top:(h="bottom",c=e.bottom-t.top)}let g=(e.bottom-e.top)/s.offsetHeight,y=(e.right-e.left)/s.offsetWidth;return{style:`${h}: ${c/g}px; max-width: ${f/y}px`,class:"cm-completionInfo-"+(a?o?"left-narrow":"right-narrow":l?"left":"right")}}var El=R.define();function Wg(i){let e=i.addToOptions.slice();return i.icons&&e.push({render(t){let n=document.createElement("div");return n.classList.add("cm-completionIcon"),t.type&&n.classList.add(...t.type.split(/\s+/g).map(r=>"cm-completionIcon-"+r)),n.setAttribute("aria-hidden","true"),n},position:20}),e.push({render(t,n,r,s){let o=document.createElement("span");o.className="cm-completionLabel";let l=t.displayLabel||t.label,a=0;for(let h=0;h<s.length;){let c=s[h++],f=s[h++];c>a&&o.appendChild(document.createTextNode(l.slice(a,c)));let u=o.appendChild(document.createElement("span"));u.appendChild(document.createTextNode(l.slice(c,f))),u.className="cm-completionMatchedText",a=f}return a<l.length&&o.appendChild(document.createTextNode(l.slice(a))),o},position:50},{render(t){if(!t.detail)return null;let n=document.createElement("span");return n.className="cm-completionDetail",n.textContent=t.detail,n},position:80}),e.sort((t,n)=>t.position-n.position).map(t=>t.render)}function vl(i,e,t){if(i<=t)return{from:0,to:i};if(e<0&&(e=0),e<=i>>1){let r=Math.floor(e/t);return{from:r*t,to:(r+1)*t}}let n=Math.ceil((i-e)/t);return{from:i-n*t,to:i-(n-1)*t}}var Ml=class{constructor(e,t,n){this.view=e,this.stateField=t,this.applyCompletion=n,this.info=null,this.infoDestroy=null,this.placeInfoReq={read:()=>this.measureInfo(),write:a=>this.placeInfo(a),key:this},this.space=null,this.currentClass="";let r=e.state.field(t),{options:s,selected:o}=r.open,l=e.state.facet(le);this.optionContent=Wg(l),this.optionClass=l.optionClass,this.tooltipClass=l.tooltipClass,this.range=vl(s.length,o,l.maxRenderedOptions),this.dom=document.createElement("div"),this.dom.className="cm-tooltip-autocomplete",this.updateTooltipClass(e.state),this.dom.addEventListener("mousedown",a=>{let{options:h}=e.state.field(t).open;for(let c=a.target,f;c&&c!=this.dom;c=c.parentNode)if(c.nodeName=="LI"&&(f=/-(\d+)$/.exec(c.id))&&+f[1]<h.length){this.applyCompletion(e,h[+f[1]]),a.preventDefault();return}if(a.target==this.list){let c=this.list.classList.contains("cm-completionListIncompleteTop")&&a.clientY<this.list.firstChild.getBoundingClientRect().top?this.range.from-1:this.list.classList.contains("cm-completionListIncompleteBottom")&&a.clientY>this.list.lastChild.getBoundingClientRect().bottom?this.range.to:null;c!=null&&(e.dispatch({effects:El.of(c)}),a.preventDefault())}}),this.dom.addEventListener("focusout",a=>{let h=e.state.field(this.stateField,!1);h&&h.tooltip&&e.state.facet(le).closeOnBlur&&a.relatedTarget!=e.contentDOM&&e.dispatch({effects:vi.of(null)})}),this.showOptions(s,r.id)}mount(){this.updateSel()}showOptions(e,t){this.list&&this.list.remove(),this.list=this.dom.appendChild(this.createListBox(e,t,this.range)),this.list.addEventListener("scroll",()=>{this.info&&this.view.requestMeasure(this.placeInfoReq)})}update(e){var t;let n=e.state.field(this.stateField),r=e.startState.field(this.stateField);if(this.updateTooltipClass(e.state),n!=r){let{options:s,selected:o,disabled:l}=n.open;(!r.open||r.open.options!=s)&&(this.range=vl(s.length,o,e.state.facet(le).maxRenderedOptions),this.showOptions(s,n.id)),this.updateSel(),l!=((t=r.open)===null||t===void 0?void 0:t.disabled)&&this.dom.classList.toggle("cm-tooltip-autocomplete-disabled",!!l)}}updateTooltipClass(e){let t=this.tooltipClass(e);if(t!=this.currentClass){for(let n of this.currentClass.split(" "))n&&this.dom.classList.remove(n);for(let n of t.split(" "))n&&this.dom.classList.add(n);this.currentClass=t}}positioned(e){this.space=e,this.info&&this.view.requestMeasure(this.placeInfoReq)}updateSel(){let e=this.view.state.field(this.stateField),t=e.open;(t.selected>-1&&t.selected<this.range.from||t.selected>=this.range.to)&&(this.range=vl(t.options.length,t.selected,this.view.state.facet(le).maxRenderedOptions),this.showOptions(t.options,e.id));let n=this.updateSelectedOption(t.selected);if(n){this.destroyInfo();let{completion:r}=t.options[t.selected],{info:s}=r;if(!s)return;let o=typeof s=="string"?document.createTextNode(s):s(r);if(!o)return;"then"in o?o.then(l=>{l&&this.view.state.field(this.stateField,!1)==e&&this.addInfoPane(l,r)}).catch(l=>ye(this.view.state,l,"completion info")):(this.addInfoPane(o,r),n.setAttribute("aria-describedby",this.info.id))}}addInfoPane(e,t){this.destroyInfo();let n=this.info=document.createElement("div");if(n.className="cm-tooltip cm-completionInfo",n.id="cm-completionInfo-"+Math.floor(Math.random()*65535).toString(16),e.nodeType!=null)n.appendChild(e),this.infoDestroy=null;else{let{dom:r,destroy:s}=e;n.appendChild(r),this.infoDestroy=s||null}this.dom.appendChild(n),this.view.requestMeasure(this.placeInfoReq)}updateSelectedOption(e){let t=null;for(let n=this.list.firstChild,r=this.range.from;n;n=n.nextSibling,r++)n.nodeName!="LI"||!n.id?r--:r==e?n.hasAttribute("aria-selected")||(n.setAttribute("aria-selected","true"),t=n):n.hasAttribute("aria-selected")&&(n.removeAttribute("aria-selected"),n.removeAttribute("aria-describedby"));return t&&Hg(this.list,t),t}measureInfo(){let e=this.dom.querySelector("[aria-selected]");if(!e||!this.info)return null;let t=this.dom.getBoundingClientRect(),n=this.info.getBoundingClientRect(),r=e.getBoundingClientRect(),s=this.space;if(!s){let o=this.dom.ownerDocument.documentElement;s={left:0,top:0,right:o.clientWidth,bottom:o.clientHeight}}return r.top>Math.min(s.bottom,t.bottom)-10||r.bottom<Math.max(s.top,t.top)+10?null:this.view.state.facet(le).positionInfo(this.view,t,r,n,s,this.dom)}placeInfo(e){this.info&&(e?(e.style&&(this.info.style.cssText=e.style),this.info.className="cm-tooltip cm-completionInfo "+(e.class||"")):this.info.style.cssText="top: -1e6px")}createListBox(e,t,n){let r=document.createElement("ul");r.id=t,r.setAttribute("role","listbox"),r.setAttribute("aria-expanded","true"),r.setAttribute("aria-label",this.view.state.phrase("Completions")),r.addEventListener("mousedown",o=>{o.target==r&&o.preventDefault()});let s=null;for(let o=n.from;o<n.to;o++){let{completion:l,match:a}=e[o],{section:h}=l;if(h){let u=typeof h=="string"?h:h.name;if(u!=s&&(o>n.from||n.from==0))if(s=u,typeof h!="string"&&h.header)r.appendChild(h.header(h));else{let d=r.appendChild(document.createElement("completion-section"));d.textContent=u}}let c=r.appendChild(document.createElement("li"));c.id=t+"-"+o,c.setAttribute("role","option");let f=this.optionClass(l);f&&(c.className=f);for(let u of this.optionContent){let d=u(l,this.view.state,this.view,a);d&&c.appendChild(d)}}return n.from&&r.classList.add("cm-completionListIncompleteTop"),n.to<e.length&&r.classList.add("cm-completionListIncompleteBottom"),r}destroyInfo(){this.info&&(this.infoDestroy&&this.infoDestroy(),this.info.remove(),this.info=null)}destroy(){this.destroyInfo()}};function jg(i,e){return t=>new Ml(t,i,e)}function Hg(i,e){let t=i.getBoundingClientRect(),n=e.getBoundingClientRect(),r=t.height/i.offsetHeight;n.top<t.top?i.scrollTop-=(t.top-n.top)/r:n.bottom>t.bottom&&(i.scrollTop+=(n.bottom-t.bottom)/r)}function Jf(i){return(i.boost||0)*100+(i.apply?10:0)+(i.info?5:0)+(i.type?1:0)}function Vg(i,e){let t=[],n=null,r=null,s=c=>{t.push(c);let{section:f}=c.completion;if(f){n||(n=[]);let u=typeof f=="string"?f:f.name;n.some(d=>d.name==u)||n.push(typeof f=="string"?{name:u}:f)}},o=e.facet(le);for(let c of i)if(c.hasResult()){let f=c.result.getMatch;if(c.result.filter===!1)for(let u of c.result.options)s(new Hr(u,c.source,f?f(u):[],1e9-t.length));else{let u=e.sliceDoc(c.from,c.to),d,p=o.filterStrict?new Al(u):new Cl(u);for(let m of c.result.options)if(d=p.match(m.label)){let g=m.displayLabel?f?f(m,d.matched):[]:d.matched,y=d.score+(m.boost||0);if(s(new Hr(m,c.source,g,y)),typeof m.section=="object"&&m.section.rank==="dynamic"){let{name:w}=m.section;r||(r=Object.create(null)),r[w]=Math.max(y,r[w]||-1e9)}}}}if(n){let c=Object.create(null),f=0,u=(d,p)=>(d.rank==="dynamic"&&p.rank==="dynamic"?r[p.name]-r[d.name]:0)||(typeof d.rank=="number"?d.rank:1e9)-(typeof p.rank=="number"?p.rank:1e9)||(d.name<p.name?-1:1);for(let d of n.sort(u))f-=1e5,c[d.name]=f;for(let d of t){let{section:p}=d.completion;p&&(d.score+=c[typeof p=="string"?p:p.name])}}let l=[],a=null,h=o.compareCompletions;for(let c of t.sort((f,u)=>u.score-f.score||h(f.completion,u.completion))){let f=c.completion;!a||a.label!=f.label||a.detail!=f.detail||a.type!=null&&f.type!=null&&a.type!=f.type||a.apply!=f.apply||a.boost!=f.boost?l.push(c):Jf(c.completion)>Jf(a)&&(l[l.length-1]=c),a=c.completion}return l}var Tl=class i{constructor(e,t,n,r,s,o){this.options=e,this.attrs=t,this.tooltip=n,this.timestamp=r,this.selected=s,this.disabled=o}setSelected(e,t){return e==this.selected||e>=this.options.length?this:new i(this.options,Yf(t,e),this.tooltip,this.timestamp,e,this.disabled)}static build(e,t,n,r,s,o){if(r&&!o&&e.some(h=>h.isPending))return r.setDisabled();let l=Vg(e,t);if(!l.length)return r&&e.some(h=>h.isPending)?r.setDisabled():null;let a=t.facet(le).selectOnOpen?0:-1;if(r&&r.selected!=a&&r.selected!=-1){let h=r.options[r.selected].completion;for(let c=0;c<l.length;c++)if(l[c].completion==h){a=c;break}}return new i(l,Yf(n,a),{pos:e.reduce((h,c)=>c.hasResult()?Math.min(h,c.from):h,1e8),create:Gg,above:s.aboveCursor},r?r.timestamp:Date.now(),a,!1)}map(e){return new i(this.options,this.attrs,{...this.tooltip,pos:e.mapPos(this.tooltip.pos)},this.timestamp,this.selected,this.disabled)}setDisabled(){return new i(this.options,this.attrs,this.tooltip,this.timestamp,this.selected,!0)}},Ol=class i{constructor(e,t,n){this.active=e,this.id=t,this.open=n}static start(){return new i($g,"cm-ac-"+Math.floor(Math.random()*2e6).toString(36),null)}update(e){let{state:t}=e,n=t.facet(le),s=(n.override||t.languageDataAt("autocomplete",Ut(t)).map(_g)).map(a=>(this.active.find(c=>c.source==a)||new at(a,this.active.some(c=>c.state!=0)?1:0)).update(e,n));s.length==this.active.length&&s.every((a,h)=>a==this.active[h])&&(s=this.active);let o=this.open,l=e.effects.some(a=>a.is(Bl));o&&e.docChanged&&(o=o.map(e.changes)),e.selection||s.some(a=>a.hasResult()&&e.changes.touchesRange(a.from,a.to))||!qg(s,this.active)||l?o=Tl.build(s,t,this.id,o,n,l):o&&o.disabled&&!s.some(a=>a.isPending)&&(o=null),!o&&s.every(a=>!a.isPending)&&s.some(a=>a.hasResult())&&(s=s.map(a=>a.hasResult()?new at(a.source,0):a));for(let a of e.effects)a.is(El)&&(o=o&&o.setSelected(a.value,this.id));return s==this.active&&o==this.open?this:new i(s,this.id,o)}get tooltip(){return this.open?this.open.tooltip:null}get attrs(){return this.open?this.open.attrs:this.active.length?zg:Kg}};function qg(i,e){if(i==e)return!0;for(let t=0,n=0;;){for(;t<i.length&&!i[t].hasResult();)t++;for(;n<e.length&&!e[n].hasResult();)n++;let r=t==i.length,s=n==e.length;if(r||s)return r==s;if(i[t++].result!=e[n++].result)return!1}}var zg={"aria-autocomplete":"list"},Kg={};function Yf(i,e){let t={"aria-autocomplete":"list","aria-haspopup":"listbox","aria-controls":i};return e>-1&&(t["aria-activedescendant"]=i+"-"+e),t}var $g=[];function tu(i,e){if(i.isUserEvent("input.complete")){let n=i.annotation(eu);if(n&&e.activateOnCompletion(n))return 12}let t=i.isUserEvent("input.type");return t&&e.activateOnTyping?5:t?1:i.isUserEvent("delete.backward")?2:i.selection?8:i.docChanged?16:0}var at=class i{constructor(e,t,n=!1){this.source=e,this.state=t,this.explicit=n}hasResult(){return!1}get isPending(){return this.state==1}update(e,t){let n=tu(e,t),r=this;(n&8||n&16&&this.touches(e))&&(r=new i(r.source,0)),n&4&&r.state==0&&(r=new i(this.source,1)),r=r.updateFor(e,n);for(let s of e.effects)if(s.is(Vr))r=new i(r.source,1,s.value);else if(s.is(vi))r=new i(r.source,0);else if(s.is(Bl))for(let o of s.value)o.source==r.source&&(r=o);return r}updateFor(e,t){return this.map(e.changes)}map(e){return this}touches(e){return e.changes.touchesRange(Ut(e.state))}},qr=class i extends at{constructor(e,t,n,r,s,o){super(e,3,t),this.limit=n,this.result=r,this.from=s,this.to=o}hasResult(){return!0}updateFor(e,t){var n;if(!(t&3))return this.map(e.changes);let r=this.result;r.map&&!e.changes.empty&&(r=r.map(r,e.changes));let s=e.changes.mapPos(this.from),o=e.changes.mapPos(this.to,1),l=Ut(e.state);if(l>o||!r||t&2&&(Ut(e.startState)==this.from||l<this.limit))return new at(this.source,t&4?1:0);let a=e.changes.mapPos(this.limit);return Ug(r.validFor,e.state,s,o)?new i(this.source,this.explicit,a,r,s,o):r.update&&(r=r.update(r,s,o,new jr(e.state,l,!1)))?new i(this.source,this.explicit,a,r,r.from,(n=r.to)!==null&&n!==void 0?n:Ut(e.state)):new at(this.source,1,this.explicit)}map(e){if(e.empty)return this;let t=this.result.map?this.result.map(this.result,e):this.result;return t?new i(this.source,this.explicit,e.mapPos(this.limit),t,e.mapPos(this.from),e.mapPos(this.to,1)):new at(this.source,0)}touches(e){return e.changes.touchesRange(this.from,this.to)}};function Ug(i,e,t,n){if(!i)return!1;let r=e.sliceDoc(t,n);return typeof i=="function"?i(r,t,n,e):Zf(i,!0).test(r)}var Bl=R.define({map(i,e){return i.map(t=>t.map(e))}}),we=te.define({create(){return Ol.start()},update(i,e){return i.update(e)},provide:i=>[oi.from(i,e=>e.tooltip),T.contentAttributes.from(i,e=>e.attrs)]});function Il(i,e){let t=e.completion.apply||e.completion.label,n=i.state.field(we).active.find(r=>r.source==e.source);return n instanceof qr?(typeof t=="string"?i.dispatch({...Ng(i.state,t,n.from,n.to),annotations:eu.of(e.completion)}):t(i,e.completion,n.from,n.to),!0):!1}var Gg=jg(we,Il);function Wr(i,e="option"){return t=>{let n=t.state.field(we,!1);if(!n||!n.open||n.open.disabled||Date.now()-n.open.timestamp<t.state.facet(le).interactionDelay)return!1;let r=1,s;e=="page"&&(s=Vo(t,n.open.tooltip))&&(r=Math.max(2,Math.floor(s.dom.offsetHeight/s.dom.querySelector("li").offsetHeight)-1));let{length:o}=n.open.options,l=n.open.selected>-1?n.open.selected+r*(i?1:-1):i?0:o-1;return l<0?l=e=="page"?0:o-1:l>=o&&(l=e=="page"?o-1:0),t.dispatch({effects:El.of(l)}),!0}}var Jg=i=>{let e=i.state.field(we,!1);return i.state.readOnly||!e||!e.open||e.open.selected<0||e.open.disabled||Date.now()-e.open.timestamp<i.state.facet(le).interactionDelay?!1:Il(i,e.open.options[e.open.selected])},wl=i=>i.state.field(we,!1)?(i.dispatch({effects:Vr.of(!0)}),!0):!1,Yg=i=>{let e=i.state.field(we,!1);return!e||!e.active.some(t=>t.state!=0)?!1:(i.dispatch({effects:vi.of(null)}),!0)},Dl=class{constructor(e,t){this.active=e,this.context=t,this.time=Date.now(),this.updates=[],this.done=void 0}},Xg=50,Qg=1e3,Zg=oe.fromClass(class{constructor(i){this.view=i,this.debounceUpdate=-1,this.running=[],this.debounceAccept=-1,this.pendingStart=!1,this.composing=0;for(let e of i.state.field(we).active)e.isPending&&this.startQuery(e)}update(i){let e=i.state.field(we),t=i.state.facet(le);if(!i.selectionSet&&!i.docChanged&&i.startState.field(we)==e)return;let n=i.transactions.some(s=>{let o=tu(s,t);return o&8||(s.selection||s.docChanged)&&!(o&3)});for(let s=0;s<this.running.length;s++){let o=this.running[s];if(n||o.context.abortOnDocChange&&i.docChanged||o.updates.length+i.transactions.length>Xg&&Date.now()-o.time>Qg){for(let l of o.context.abortListeners)try{l()}catch(a){ye(this.view.state,a)}o.context.abortListeners=null,this.running.splice(s--,1)}else o.updates.push(...i.transactions)}this.debounceUpdate>-1&&clearTimeout(this.debounceUpdate),i.transactions.some(s=>s.effects.some(o=>o.is(Vr)))&&(this.pendingStart=!0);let r=this.pendingStart?50:t.activateOnTypingDelay;if(this.debounceUpdate=e.active.some(s=>s.isPending&&!this.running.some(o=>o.active.source==s.source))?setTimeout(()=>this.startUpdate(),r):-1,this.composing!=0)for(let s of i.transactions)s.isUserEvent("input.type")?this.composing=2:this.composing==2&&s.selection&&(this.composing=3)}startUpdate(){this.debounceUpdate=-1,this.pendingStart=!1;let{state:i}=this.view,e=i.field(we);for(let t of e.active)t.isPending&&!this.running.some(n=>n.active.source==t.source)&&this.startQuery(t);this.running.length&&e.open&&e.open.disabled&&(this.debounceAccept=setTimeout(()=>this.accept(),this.view.state.facet(le).updateSyncTime))}startQuery(i){let{state:e}=this.view,t=Ut(e),n=new jr(e,t,i.explicit,this.view),r=new Dl(i,n);this.running.push(r),Promise.resolve(i.source(n)).then(s=>{r.context.aborted||(r.done=s||null,this.scheduleAccept())},s=>{this.view.dispatch({effects:vi.of(null)}),ye(this.view.state,s)})}scheduleAccept(){this.running.every(i=>i.done!==void 0)?this.accept():this.debounceAccept<0&&(this.debounceAccept=setTimeout(()=>this.accept(),this.view.state.facet(le).updateSyncTime))}accept(){var i;this.debounceAccept>-1&&clearTimeout(this.debounceAccept),this.debounceAccept=-1;let e=[],t=this.view.state.facet(le),n=this.view.state.field(we);for(let r=0;r<this.running.length;r++){let s=this.running[r];if(s.done===void 0)continue;if(this.running.splice(r--,1),s.done){let l=Ut(s.updates.length?s.updates[0].startState:this.view.state),a=Math.min(l,s.done.from+(s.active.explicit?0:1)),h=new qr(s.active.source,s.active.explicit,a,s.done,s.done.from,(i=s.done.to)!==null&&i!==void 0?i:l);for(let c of s.updates)h=h.update(c,t);if(h.hasResult()){e.push(h);continue}}let o=n.active.find(l=>l.source==s.active.source);if(o&&o.isPending)if(s.done==null){let l=new at(s.active.source,0);for(let a of s.updates)l=l.update(a,t);l.isPending||e.push(l)}else this.startQuery(o)}(e.length||n.open&&n.open.disabled)&&this.view.dispatch({effects:Bl.of(e)})}},{eventHandlers:{blur(i){let e=this.view.state.field(we,!1);if(e&&e.tooltip&&this.view.state.facet(le).closeOnBlur){let t=e.open&&Vo(this.view,e.open.tooltip);(!t||!t.dom.contains(i.relatedTarget))&&setTimeout(()=>this.view.dispatch({effects:vi.of(null)}),10)}},compositionstart(){this.composing=1},compositionend(){this.composing==3&&setTimeout(()=>this.view.dispatch({effects:Vr.of(!1)}),20),this.composing=0}}}),e0=typeof navigator=="object"&&/Win/.test(navigator.platform),t0=_e.highest(T.domEventHandlers({keydown(i,e){let t=e.state.field(we,!1);if(!t||!t.open||t.open.disabled||t.open.selected<0||!i.key||i.key.length>1||i.ctrlKey&&!(e0&&i.altKey)||i.metaKey)return!1;let n=t.open.options[t.open.selected],r=t.active.find(o=>o.source==n.source),s=n.completion.commitCharacters||r.result.commitCharacters;return s&&s.indexOf(i.key)>-1&&Il(e,n),!1}})),n0=T.baseTheme({".cm-tooltip.cm-tooltip-autocomplete":{"& > ul":{fontFamily:"monospace",whiteSpace:"nowrap",overflow:"hidden auto",maxWidth_fallback:"700px",maxWidth:"min(700px, 95vw)",minWidth:"250px",maxHeight:"10em",height:"100%",listStyle:"none",margin:0,padding:0,"& > li, & > completion-section":{padding:"1px 3px",lineHeight:1.2},"& > li":{overflowX:"hidden",textOverflow:"ellipsis",cursor:"pointer"},"& > completion-section":{display:"list-item",borderBottom:"1px solid silver",paddingLeft:"0.5em",opacity:.7}}},"&light .cm-tooltip-autocomplete ul li[aria-selected]":{background:"#17c",color:"white"},"&light .cm-tooltip-autocomplete-disabled ul li[aria-selected]":{background:"#777"},"&dark .cm-tooltip-autocomplete ul li[aria-selected]":{background:"#347",color:"white"},"&dark .cm-tooltip-autocomplete-disabled ul li[aria-selected]":{background:"#444"},".cm-completionListIncompleteTop:before, .cm-completionListIncompleteBottom:after":{content:'"···"',opacity:.5,display:"block",textAlign:"center",cursor:"pointer"},".cm-tooltip.cm-completionInfo":{position:"absolute",padding:"3px 9px",width:"max-content",maxWidth:"400px",boxSizing:"border-box",whiteSpace:"pre-line"},".cm-completionInfo.cm-completionInfo-left":{right:"100%"},".cm-completionInfo.cm-completionInfo-right":{left:"100%"},".cm-completionInfo.cm-completionInfo-left-narrow":{right:"30px"},".cm-completionInfo.cm-completionInfo-right-narrow":{left:"30px"},"&light .cm-snippetField":{backgroundColor:"#00000022"},"&dark .cm-snippetField":{backgroundColor:"#ffffff22"},".cm-snippetFieldPosition":{verticalAlign:"text-top",width:0,height:"1.15em",display:"inline-block",margin:"0 -0.7px -.7em",borderLeft:"1.4px dotted #888"},".cm-completionMatchedText":{textDecoration:"underline"},".cm-completionDetail":{marginLeft:"0.5em",fontStyle:"italic"},".cm-completionIcon":{fontSize:"90%",width:".8em",display:"inline-block",textAlign:"center",paddingRight:".6em",opacity:"0.6",boxSizing:"content-box"},".cm-completionIcon-function, .cm-completionIcon-method":{"&:after":{content:"'ƒ'"}},".cm-completionIcon-class":{"&:after":{content:"'○'"}},".cm-completionIcon-interface":{"&:after":{content:"'◌'"}},".cm-completionIcon-variable":{"&:after":{content:"'𝑥'"}},".cm-completionIcon-constant":{"&:after":{content:"'𝐶'"}},".cm-completionIcon-type":{"&:after":{content:"'𝑡'"}},".cm-completionIcon-enum":{"&:after":{content:"'∪'"}},".cm-completionIcon-property":{"&:after":{content:"'□'"}},".cm-completionIcon-keyword":{"&:after":{content:"'🔑︎'"}},".cm-completionIcon-namespace":{"&:after":{content:"'▢'"}},".cm-completionIcon-text":{"&:after":{content:"'abc'",fontSize:"50%",verticalAlign:"middle"}}});var wi={brackets:["(","[","{","'",'"'],before:")]}:;>",stringPrefixes:[]},$t=R.define({map(i,e){let t=e.mapPos(i,-1,fe.TrackAfter);return t??void 0}}),Ll=new class extends De{};Ll.startSide=1;Ll.endSide=-1;var nu=te.define({create(){return F.empty},update(i,e){if(i=i.map(e.changes),e.selection){let t=e.state.doc.lineAt(e.selection.main.head);i=i.update({filter:n=>n>=t.from&&n<=t.to})}for(let t of e.effects)t.is($t)&&(i=i.update({add:[Ll.range(t.value,t.value+1)]}));return i}});function iu(){return[r0,nu]}var Sl="()[]{}<>«»»«［］｛｝";function ru(i){for(let e=0;e<Sl.length;e+=2)if(Sl.charCodeAt(e)==i)return Sl.charAt(e+1);return Hn(i<128?i:i+1)}function su(i,e){return i.languageDataAt("closeBrackets",e)[0]||wi}var i0=typeof navigator=="object"&&/Android\b/.test(navigator.userAgent),r0=T.inputHandler.of((i,e,t,n)=>{if((i0?i.composing:i.compositionStarted)||i.state.readOnly)return!1;let r=i.state.selection.main;if(n.length>2||n.length==2&&Ae(ue(n,0))==1||e!=r.from||t!=r.to)return!1;let s=o0(i.state,n);return s?(i.dispatch(s),!0):!1}),s0=({state:i,dispatch:e})=>{if(i.readOnly)return!1;let n=su(i,i.selection.main.head).brackets||wi.brackets,r=null,s=i.changeByRange(o=>{if(o.empty){let l=l0(i.doc,o.head);for(let a of n)if(a==l&&zr(i.doc,o.head)==ru(ue(a,0)))return{changes:{from:o.head-a.length,to:o.head+a.length},range:b.cursor(o.head-a.length)}}return{range:r=o}});return r||e(i.update(s,{scrollIntoView:!0,userEvent:"delete.backward"})),!r},ou=[{key:"Backspace",run:s0}];function o0(i,e){let t=su(i,i.selection.main.head),n=t.brackets||wi.brackets;for(let r of n){let s=ru(ue(r,0));if(e==r)return s==r?c0(i,r,n.indexOf(r+r+r)>-1,t):a0(i,r,s,t.before||wi.before);if(e==s&&lu(i,i.selection.main.from))return h0(i,r,s)}return null}function lu(i,e){let t=!1;return i.field(nu).between(0,i.doc.length,n=>{n==e&&(t=!0)}),t}function zr(i,e){let t=i.sliceString(e,e+2);return t.slice(0,Ae(ue(t,0)))}function l0(i,e){let t=i.sliceString(e-2,e);return Ae(ue(t,0))==t.length?t:t.slice(1)}function a0(i,e,t,n){let r=null,s=i.changeByRange(o=>{if(!o.empty)return{changes:[{insert:e,from:o.from},{insert:t,from:o.to}],effects:$t.of(o.to+e.length),range:b.range(o.anchor+e.length,o.head+e.length)};let l=zr(i.doc,o.head);return!l||/\s/.test(l)||n.indexOf(l)>-1?{changes:{insert:e+t,from:o.head},effects:$t.of(o.head+e.length),range:b.cursor(o.head+e.length)}:{range:r=o}});return r?null:i.update(s,{scrollIntoView:!0,userEvent:"input.type"})}function h0(i,e,t){let n=null,r=i.changeByRange(s=>s.empty&&zr(i.doc,s.head)==t?{changes:{from:s.head,to:s.head+t.length,insert:t},range:b.cursor(s.head+t.length)}:n={range:s});return n?null:i.update(r,{scrollIntoView:!0,userEvent:"input.type"})}function c0(i,e,t,n){let r=n.stringPrefixes||wi.stringPrefixes,s=null,o=i.changeByRange(l=>{if(!l.empty)return{changes:[{insert:e,from:l.from},{insert:e,from:l.to}],effects:$t.of(l.to+e.length),range:b.range(l.anchor+e.length,l.head+e.length)};let a=l.head,h=zr(i.doc,a),c;if(h==e){if(Xf(i,a))return{changes:{insert:e+e,from:a},effects:$t.of(a+e.length),range:b.cursor(a+e.length)};if(lu(i,a)){let u=t&&i.sliceDoc(a,a+e.length*3)==e+e+e?e+e+e:e;return{changes:{from:a,to:a+u.length,insert:u},range:b.cursor(a+u.length)}}}else{if(t&&i.sliceDoc(a-2*e.length,a)==e+e&&(c=Qf(i,a-2*e.length,r))>-1&&Xf(i,c))return{changes:{insert:e+e+e+e,from:a},effects:$t.of(a+e.length),range:b.cursor(a+e.length)};if(i.charCategorizer(a)(h)!=U.Word&&Qf(i,a,r)>-1&&!f0(i,a,e,r))return{changes:{insert:e+e,from:a},effects:$t.of(a+e.length),range:b.cursor(a+e.length)}}return{range:s=l}});return s?null:i.update(o,{scrollIntoView:!0,userEvent:"input.type"})}function Xf(i,e){let t=ae(i).resolveInner(e+1);return t.parent&&t.from==e}function f0(i,e,t,n){let r=ae(i).resolveInner(e,-1),s=n.reduce((o,l)=>Math.max(o,l.length),0);for(let o=0;o<5;o++){let l=i.sliceDoc(r.from,Math.min(r.to,r.from+t.length+s)),a=l.indexOf(t);if(!a||a>-1&&n.indexOf(l.slice(0,a))>-1){let c=r.firstChild;for(;c&&c.from==r.from&&c.to-c.from>t.length+a;){if(i.sliceDoc(c.to-t.length,c.to)==t)return!1;c=c.firstChild}return!0}let h=r.to==e&&r.parent;if(!h)break;r=h}return!1}function Qf(i,e,t){let n=i.charCategorizer(e);if(n(i.sliceDoc(e-1,e))!=U.Word)return e;for(let r of t){let s=e-r.length;if(i.sliceDoc(s,e)==r&&n(i.sliceDoc(s-1,s))!=U.Word)return s}return-1}function au(i={}){return[t0,we,le.of(i),Zg,u0,n0]}var Rl=[{key:"Ctrl-Space",run:wl},{mac:"Alt-`",run:wl},{mac:"Alt-i",run:wl},{key:"Escape",run:Yg},{key:"ArrowDown",run:Wr(!0)},{key:"ArrowUp",run:Wr(!1)},{key:"PageDown",run:Wr(!0,"page")},{key:"PageUp",run:Wr(!1,"page")},{key:"Enter",run:Jg}],u0=_e.highest(si.computeN([le],i=>i.facet(le).defaultKeymap?[Rl]:[]));var hu=typeof String.prototype.normalize=="function"?i=>i.normalize("NFKD"):i=>i,Gt=class{constructor(e,t,n=0,r=e.length,s,o){this.test=o,this.value={from:0,to:0,precise:!1},this.done=!1,this.matches=[],this.buffer="",this.bufferPos=0,this.iter=e.iterRange(n,r),this.bufferStart=n,this.normalize=s?l=>s(hu(l)):hu,this.query=this.normalize(t)}peek(){if(this.bufferPos==this.buffer.length){if(this.bufferStart+=this.buffer.length,this.iter.next(),this.iter.done)return-1;this.bufferPos=0,this.buffer=this.iter.value}return ue(this.buffer,this.bufferPos)}next(){for(;this.matches.length;)this.matches.pop();return this.nextOverlapping()}nextOverlapping(){for(;;){let e=this.peek();if(e<0)return this.done=!0,this;let t=Hn(e),n=this.bufferStart+this.bufferPos;this.bufferPos+=Ae(e);let r=this.normalize(t);if(r.length)for(let s=0,o=n,l=!0;;s++){let a=r.charCodeAt(s),h=this.match(a,o,l,this.bufferPos+this.bufferStart,s==r.length-1);if(h)return this.value=h,this;if(s==r.length-1)break;l&&s<t.length&&t.charCodeAt(s)==a?o++:l=!1}}}match(e,t,n,r,s){let o=null;for(let l=0;l<this.matches.length;){let a=this.matches[l],h=!1;this.query.charCodeAt(a.index)==e&&(a.index==this.query.length-1?o={from:a.from,to:r,precise:s&&a.precise}:(a.index++,h=!0)),h?l++:this.matches.splice(l,1)}return this.query.charCodeAt(0)==e&&(this.query.length==1?o={from:t,to:r,precise:n&&s}:this.matches.push({from:t,index:1,precise:n})),o&&this.test&&!this.test(o.from,o.to,this.buffer,this.bufferStart)&&(o=null),o}};typeof Symbol<"u"&&(Gt.prototype[Symbol.iterator]=function(){return this});var fu={from:-1,to:-1,match:/.*/.exec(""),precise:!0},Hl="gm"+(/x/.unicode==null?"":"u"),Ur=class{constructor(e,t,n,r=0,s=e.length){if(this.text=e,this.to=s,this.curLine="",this.done=!1,this.value=fu,/\\[sWDnr]|\n|\r|\[\^/.test(t))return new Jr(e,t,n,r,s);this.re=new RegExp(t,Hl+(n?.ignoreCase?"i":"")),this.test=n?.test,this.iter=e.iter();let o=e.lineAt(r);this.curLineStart=o.from,this.matchPos=Yr(e,r),this.getLine(this.curLineStart)}getLine(e){this.iter.next(e),this.iter.lineBreak?this.curLine="":(this.curLine=this.iter.value,this.curLineStart+this.curLine.length>this.to&&(this.curLine=this.curLine.slice(0,this.to-this.curLineStart)),this.iter.next())}nextLine(){this.curLineStart=this.curLineStart+this.curLine.length+1,this.curLineStart>this.to?this.curLine="":this.getLine(0)}next(){for(let e=this.matchPos-this.curLineStart;;){this.re.lastIndex=e;let t=this.matchPos<=this.to&&this.re.exec(this.curLine);if(t){let n=this.curLineStart+t.index,r=n+t[0].length;if(this.matchPos=Yr(this.text,r+(n==r?1:0)),n==this.curLineStart+this.curLine.length&&this.nextLine(),(n<r||n>this.value.to)&&(!this.test||this.test(n,r,t)))return this.value={from:n,to:r,precise:!0,match:t},this;e=this.matchPos-this.curLineStart}else if(this.curLineStart+this.curLine.length<this.to)this.nextLine(),e=0;else return this.done=!0,this}}},Pl=new WeakMap,Gr=class i{constructor(e,t){this.from=e,this.text=t}get to(){return this.from+this.text.length}static get(e,t,n){let r=Pl.get(e);if(!r||r.from>=n||r.to<=t){let l=new i(t,e.sliceString(t,n));return Pl.set(e,l),l}if(r.from==t&&r.to==n)return r;let{text:s,from:o}=r;return o>t&&(s=e.sliceString(t,o)+s,o=t),r.to<n&&(s+=e.sliceString(r.to,n)),Pl.set(e,new i(o,s)),new i(t,s.slice(t-o,n-o))}},Jr=class{constructor(e,t,n,r,s){this.text=e,this.to=s,this.done=!1,this.value=fu,this.matchPos=Yr(e,r),this.re=new RegExp(t,Hl+(n?.ignoreCase?"i":"")),this.test=n?.test,this.flat=Gr.get(e,r,this.chunkEnd(r+5e3))}chunkEnd(e){return e>=this.to?this.to:this.text.lineAt(e).to}next(){for(;;){let e=this.re.lastIndex=this.matchPos-this.flat.from,t=this.re.exec(this.flat.text);if(t&&!t[0]&&t.index==e&&(this.re.lastIndex=e+1,t=this.re.exec(this.flat.text)),t){let n=this.flat.from+t.index,r=n+t[0].length;if(this.flat.to>=this.to||t.index+t[0].length<=this.flat.text.length-10){if(this.matchPos=Yr(this.text,r+(n==r?1:0)),this.test&&!this.test(n,r,t))continue;return this.value={from:n,to:r,precise:!0,match:t},this}}if(this.flat.to==this.to)return this.done=!0,this;this.flat=Gr.get(this.text,this.flat.from,this.chunkEnd(this.flat.from+this.flat.text.length*2))}}};typeof Symbol<"u"&&(Ur.prototype[Symbol.iterator]=Jr.prototype[Symbol.iterator]=function(){return this});function d0(i){try{return new RegExp(i,Hl),!0}catch{return!1}}function Yr(i,e){if(e>=i.length)return e;let t=i.lineAt(e),n;for(;e<t.to&&(n=t.text.charCodeAt(e-t.from))>=56320&&n<57344;)e++;return e}var p0=i=>{let e=vc(i,"cm-goto-line");if(e){let o=e.dom.querySelector("input[type=text]");return o&&o.select(),!0}let{state:t}=i,n=String(t.doc.lineAt(i.state.selection.main.head).number),{close:r,result:s}=kc(i,{class:"cm-goto-line",label:t.phrase("Go to line"),input:{type:"text",name:"line",value:n},focus:!0,submitLabel:t.phrase("go")});return s.then(o=>{let l=o&&/^([+-])?(\d+)?(:\d+)?(%)?$/.exec(o.elements.line.value);if(!l){i.dispatch({effects:r});return}let a=t.doc.lineAt(t.selection.main.head),[,h,c,f,u]=l,d=f?+f.slice(1):0,p=c?+c:a.number;if(c&&u){let y=p/100;h&&(y=y*(h=="-"?-1:1)+a.number/t.doc.lines),p=Math.round(t.doc.lines*y)}else c&&h&&(p=p*(h=="-"?-1:1)+a.number);let m=t.doc.line(Math.max(1,Math.min(t.doc.lines,p))),g=b.cursor(m.from+Math.max(0,Math.min(d,m.length)));i.dispatch({effects:[r,T.scrollIntoView(g.from,{y:"center"})],selection:g})}),!0};var m0=({state:i,dispatch:e})=>{let{selection:t}=i,n=b.create(t.ranges.map(r=>i.wordAt(r.head)||b.cursor(r.head)),t.mainIndex);return n.eq(t)?!1:(e(i.update({selection:n})),!0)};function g0(i,e){let{main:t,ranges:n}=i.selection,r=i.wordAt(t.head),s=r&&r.from==t.from&&r.to==t.to;for(let o=!1,l=new Gt(i.doc,e,n[n.length-1].to);;)if(l.next(),l.done){if(o)return null;l=new Gt(i.doc,e,0,Math.max(0,n[n.length-1].from-1)),o=!0}else{if(o&&n.some(a=>a.from==l.value.from))continue;if(s){let a=i.wordAt(l.value.from);if(!a||a.from!=l.value.from||a.to!=l.value.to)continue}return l.value}}var y0=({state:i,dispatch:e})=>{let{ranges:t}=i.selection;if(t.some(s=>s.from===s.to))return m0({state:i,dispatch:e});let n=i.sliceDoc(t[0].from,t[0].to);if(i.selection.ranges.some(s=>i.sliceDoc(s.from,s.to)!=n))return!1;let r=g0(i,n);return r?(e(i.update({selection:i.selection.addRange(b.range(r.from,r.to),!1),effects:T.scrollIntoView(r.to)})),!0):!1},Jt=O.define({combine(i){return Je(i,{top:!1,caseSensitive:!1,literal:!1,regexp:!1,wholeWord:!1,createPanel:e=>new Wl(e),scrollToMatch:e=>T.scrollIntoView(e)})}});function uu(i){return i?[Jt.of(i),jl]:jl}var Xr=class{constructor(e){this.search=e.search,this.caseSensitive=!!e.caseSensitive,this.literal=!!e.literal,this.regexp=!!e.regexp,this.replace=e.replace||"",this.valid=!!this.search&&(!this.regexp||d0(this.search)),this.unquoted=this.unquote(this.search),this.wholeWord=!!e.wholeWord,this.test=e.test}unquote(e){return this.literal?e:e.replace(/\\([nrt\\])/g,(t,n)=>n=="n"?`
`:n=="r"?"\r":n=="t"?"	":"\\")}eq(e){return this.search==e.search&&this.replace==e.replace&&this.caseSensitive==e.caseSensitive&&this.regexp==e.regexp&&this.wholeWord==e.wholeWord&&this.test==e.test}create(){return this.regexp?new _l(this):new Nl(this)}getCursor(e,t=0,n){let r=e.doc?e:j.create({doc:e});return n==null&&(n=r.doc.length),this.regexp?Dn(this,r,t,n):On(this,r,t,n)}},Qr=class{constructor(e){this.spec=e}};function b0(i,e,t){return(n,r,s,o)=>{if(t&&!t(n,r,s,o))return!1;let l=n>=o&&r<=o+s.length?s.slice(n-o,r-o):e.doc.sliceString(n,r);return i(l,e,n,r)}}function On(i,e,t,n){let r;return i.wholeWord&&(r=x0(e.doc,e.charCategorizer(e.selection.main.head))),i.test&&(r=b0(i.test,e,r)),new Gt(e.doc,i.unquoted,t,n,i.caseSensitive?void 0:s=>s.toLowerCase(),r)}function x0(i,e){return(t,n,r,s)=>((s>=t||s+r.length<=n)&&(s=Math.max(0,t-2),r=i.sliceString(s,Math.min(i.length,n+2))),(e(Zr(r,t-s))!=U.Word||e(es(r,t-s))!=U.Word)&&(e(es(r,n-s))!=U.Word||e(Zr(r,n-s))!=U.Word))}var Nl=class extends Qr{constructor(e){super(e)}nextMatch(e,t,n){let r=On(this.spec,e,n,e.doc.length).nextOverlapping();if(r.done){let s=Math.min(e.doc.length,t+this.spec.unquoted.length);r=On(this.spec,e,0,s).nextOverlapping()}return r.done||r.value.from==t&&r.value.to==n?null:r.value}prevMatchInRange(e,t,n){for(let r=n;;){let s=Math.max(t,r-1e4-this.spec.unquoted.length),o=On(this.spec,e,s,r),l=null;for(;!o.nextOverlapping().done;)l=o.value;if(l)return l;if(s==t)return null;r-=1e4}}prevMatch(e,t,n){let r=this.prevMatchInRange(e,0,t);return r||(r=this.prevMatchInRange(e,Math.max(0,n-this.spec.unquoted.length),e.doc.length)),r&&(r.from!=t||r.to!=n)?r:null}getReplacement(e){return this.spec.unquote(this.spec.replace)}matchAll(e,t){let n=On(this.spec,e,0,e.doc.length),r=[];for(;!n.next().done;){if(r.length>=t)return null;r.push(n.value)}return r}highlight(e,t,n,r){let s=On(this.spec,e,Math.max(0,t-this.spec.unquoted.length),Math.min(n+this.spec.unquoted.length,e.doc.length));for(;!s.next().done;)r(s.value.from,s.value.to)}};function k0(i,e,t){return(n,r,s)=>(!t||t(n,r,s))&&i(s[0],e,n,r)}function Dn(i,e,t,n){let r;return i.wholeWord&&(r=v0(e.charCategorizer(e.selection.main.head))),i.test&&(r=k0(i.test,e,r)),new Ur(e.doc,i.search,{ignoreCase:!i.caseSensitive,test:r},t,n)}function Zr(i,e){return i.slice(Z(i,e,!1),e)}function es(i,e){return i.slice(e,Z(i,e))}function v0(i){return(e,t,n)=>!n[0].length||(i(Zr(n.input,n.index))!=U.Word||i(es(n.input,n.index))!=U.Word)&&(i(es(n.input,n.index+n[0].length))!=U.Word||i(Zr(n.input,n.index+n[0].length))!=U.Word)}var _l=class extends Qr{nextMatch(e,t,n){let r=Dn(this.spec,e,n,e.doc.length).next();return r.done&&(r=Dn(this.spec,e,0,t).next()),r.done?null:r.value}prevMatchInRange(e,t,n){for(let r=1;;r++){let s=Math.max(t,n-r*1e4),o=Dn(this.spec,e,s,n),l=null;for(;!o.next().done;)l=o.value;if(l&&(s==t||l.from>s+10))return l;if(s==t)return null}}prevMatch(e,t,n){return this.prevMatchInRange(e,0,t)||this.prevMatchInRange(e,n,e.doc.length)}getReplacement(e){return this.spec.unquote(this.spec.replace).replace(/\$([$&]|\d+)/g,(t,n)=>{if(n=="&")return e.match[0];if(n=="$")return"$";for(let r=n.length;r>0;r--){let s=+n.slice(0,r);if(s>0&&s<e.match.length)return e.match[s]+n.slice(r)}return t})}matchAll(e,t){let n=Dn(this.spec,e,0,e.doc.length),r=[];for(;!n.next().done;){if(r.length>=t)return null;r.push(n.value)}return r}highlight(e,t,n,r){let s=Dn(this.spec,e,Math.max(0,t-250),Math.min(n+250,e.doc.length));for(;!s.next().done;)r(s.value.from,s.value.to)}},Ci=R.define(),Vl=R.define(),At=te.define({create(i){return new Si(Fl(i).create(),null)},update(i,e){for(let t of e.effects)t.is(Ci)?i=new Si(t.value.create(),i.panel):t.is(Vl)&&(i=new Si(i.query,t.value?ql:null));return i},provide:i=>ii.from(i,e=>e.panel)});var Si=class{constructor(e,t){this.query=e,this.panel=t}},w0=P.mark({class:"cm-searchMatch"}),S0=P.mark({class:"cm-searchMatch cm-searchMatch-selected"}),C0=oe.fromClass(class{constructor(i){this.view=i,this.decorations=this.highlight(i.state.field(At))}update(i){let e=i.state.field(At);(e!=i.startState.field(At)||i.docChanged||i.selectionSet||i.viewportChanged)&&(this.decorations=this.highlight(e))}highlight({query:i,panel:e}){if(!e||!i.spec.valid)return P.none;let{view:t}=this,n=new Ge;for(let r=0,s=t.visibleRanges,o=s.length;r<o;r++){let{from:l,to:a}=s[r];for(;r<o-1&&a>s[r+1].from-500;)a=s[++r].to;i.highlight(t.state,l,a,(h,c)=>{let f=t.state.selection.ranges.some(u=>u.from==h&&u.to==c);n.add(h,c,f?S0:w0)})}return n.finish()}},{decorations:i=>i.decorations});function Ai(i){return e=>{let t=e.state.field(At,!1);return t&&t.query.spec.valid?i(e,t):mu(e)}}var ts=Ai((i,{query:e})=>{let{to:t}=i.state.selection.main,n=e.nextMatch(i.state,t,t);if(!n)return!1;let r=b.single(n.from,n.to),s=i.state.facet(Jt);return i.dispatch({selection:r,effects:[zl(i,n),s.scrollToMatch(r.main,i)],userEvent:"select.search"}),pu(i),!0}),ns=Ai((i,{query:e})=>{let{state:t}=i,{from:n}=t.selection.main,r=e.prevMatch(t,n,n);if(!r)return!1;let s=b.single(r.from,r.to),o=i.state.facet(Jt);return i.dispatch({selection:s,effects:[zl(i,r),o.scrollToMatch(s.main,i)],userEvent:"select.search"}),pu(i),!0}),A0=Ai((i,{query:e})=>{let t=e.matchAll(i.state,1e3);return!t||!t.length?!1:(i.dispatch({selection:b.create(t.map(n=>b.range(n.from,n.to))),userEvent:"select.search.matches"}),!0)}),M0=({state:i,dispatch:e})=>{let t=i.selection;if(t.ranges.length>1||t.main.empty)return!1;let{from:n,to:r}=t.main,s=[],o=0;for(let l=new Gt(i.doc,i.sliceDoc(n,r));!l.next().done;){if(s.length>1e3)return!1;l.value.from==n&&(o=s.length),s.push(b.range(l.value.from,l.value.to))}return e(i.update({selection:b.create(s,o),userEvent:"select.search.matches"})),!0},cu=Ai((i,{query:e})=>{let{state:t}=i,{from:n,to:r}=t.selection.main;if(t.readOnly)return!1;let s=e.nextMatch(t,n,n);if(!s)return!1;let o=s,l=[],a,h,c=[];o.precise?o.from==n&&o.to==r&&(h=t.toText(e.getReplacement(o)),l.push({from:o.from,to:o.to,insert:h}),o=e.nextMatch(t,o.from,o.to),c.push(T.announce.of(t.phrase("replaced match on line $",t.doc.lineAt(n).number)+"."))):o=e.nextMatch(t,o.from,o.to);let f=i.state.changes(l);return o&&(a=b.single(o.from,o.to).map(f),c.push(zl(i,o)),c.push(t.facet(Jt).scrollToMatch(a.main,i))),i.dispatch({changes:f,selection:a,effects:c,userEvent:"input.replace"}),!0}),T0=Ai((i,{query:e})=>{if(i.state.readOnly)return!1;let t=[];for(let r of e.matchAll(i.state,1e9)){let{from:s,to:o,precise:l}=r;l&&t.push({from:s,to:o,insert:e.getReplacement(r)})}if(!t.length)return!1;let n=i.state.phrase("replaced $ matches",t.length)+".";return i.dispatch({changes:t,effects:T.announce.of(n),userEvent:"input.replace.all"}),!0});function ql(i){return i.state.facet(Jt).createPanel(i)}function Fl(i,e){var t,n,r,s,o;let l=i.selection.main,a=l.empty||l.to>l.from+100?"":i.sliceDoc(l.from,l.to);if(e&&!a)return e;let h=i.facet(Jt);return new Xr({search:((t=e?.literal)!==null&&t!==void 0?t:h.literal)?a:a.replace(/\n/g,"\\n"),caseSensitive:(n=e?.caseSensitive)!==null&&n!==void 0?n:h.caseSensitive,literal:(r=e?.literal)!==null&&r!==void 0?r:h.literal,regexp:(s=e?.regexp)!==null&&s!==void 0?s:h.regexp,wholeWord:(o=e?.wholeWord)!==null&&o!==void 0?o:h.wholeWord})}function du(i){let e=vr(i,ql);return e&&e.dom.querySelector("[main-field]")}function pu(i){let e=du(i);e&&e==i.root.activeElement&&e.select()}var mu=i=>{let e=i.state.field(At,!1);if(e&&e.panel){let t=du(i);if(t&&t!=i.root.activeElement){let n=Fl(i.state,e.query.spec);n.valid&&i.dispatch({effects:Ci.of(n)}),t.focus(),t.select()}}else i.dispatch({effects:[Vl.of(!0),e?Ci.of(Fl(i.state,e.query.spec)):R.appendConfig.of(jl)]});return!0},gu=i=>{let e=i.state.field(At,!1);if(!e||!e.panel)return!1;let t=vr(i,ql);return t&&t.dom.contains(i.root.activeElement)&&i.focus(),i.dispatch({effects:Vl.of(!1)}),!0},yu=[{key:"Mod-f",run:mu,scope:"editor search-panel"},{key:"F3",run:ts,shift:ns,scope:"editor search-panel",preventDefault:!0},{key:"Mod-g",run:ts,shift:ns,scope:"editor search-panel",preventDefault:!0},{key:"Escape",run:gu,scope:"editor search-panel"},{key:"Mod-Shift-l",run:M0},{key:"Mod-Alt-g",run:p0},{key:"Mod-d",run:y0,preventDefault:!0}],Wl=class{constructor(e){this.view=e;let t=this.query=e.state.field(At).query.spec;this.commit=this.commit.bind(this),this.searchField=ee("input",{value:t.search,placeholder:Oe(e,"Find"),"aria-label":Oe(e,"Find"),class:"cm-textfield",name:"search",form:"","main-field":"true",onchange:this.commit,onkeyup:this.commit}),this.replaceField=ee("input",{value:t.replace,placeholder:Oe(e,"Replace"),"aria-label":Oe(e,"Replace"),class:"cm-textfield",name:"replace",form:"",onchange:this.commit,onkeyup:this.commit}),this.caseField=ee("input",{type:"checkbox",name:"case",form:"",checked:t.caseSensitive,onchange:this.commit}),this.reField=ee("input",{type:"checkbox",name:"re",form:"",checked:t.regexp,onchange:this.commit}),this.wordField=ee("input",{type:"checkbox",name:"word",form:"",checked:t.wholeWord,onchange:this.commit});function n(r,s,o){return ee("button",{class:"cm-button",name:r,onclick:s,type:"button"},o)}this.dom=ee("div",{onkeydown:r=>this.keydown(r),class:"cm-search"},[this.searchField,n("next",()=>ts(e),[Oe(e,"next")]),n("prev",()=>ns(e),[Oe(e,"previous")]),n("select",()=>A0(e),[Oe(e,"all")]),ee("label",null,[this.caseField,Oe(e,"match case")]),ee("label",null,[this.reField,Oe(e,"regexp")]),ee("label",null,[this.wordField,Oe(e,"by word")]),...e.state.readOnly?[]:[ee("br"),this.replaceField,n("replace",()=>cu(e),[Oe(e,"replace")]),n("replaceAll",()=>T0(e),[Oe(e,"replace all")])],ee("button",{name:"close",onclick:()=>gu(e),"aria-label":Oe(e,"close"),type:"button"},["×"])])}commit(){let e=new Xr({search:this.searchField.value,caseSensitive:this.caseField.checked,regexp:this.reField.checked,wholeWord:this.wordField.checked,replace:this.replaceField.value});e.eq(this.query)||(this.query=e,this.view.dispatch({effects:Ci.of(e)}))}keydown(e){pc(this.view,e,"search-panel")?e.preventDefault():e.keyCode==13&&e.target==this.searchField?(e.preventDefault(),(e.shiftKey?ns:ts)(this.view)):e.keyCode==13&&e.target==this.replaceField&&(e.preventDefault(),cu(this.view))}update(e){for(let t of e.transactions)for(let n of t.effects)n.is(Ci)&&!n.value.eq(this.query)&&this.setQuery(n.value)}setQuery(e){this.query=e,this.searchField.value=e.search,this.replaceField.value=e.replace,this.caseField.checked=e.caseSensitive,this.reField.checked=e.regexp,this.wordField.checked=e.wholeWord}mount(){this.searchField.select()}get pos(){return 80}get top(){return this.view.state.facet(Jt).top}};function Oe(i,e){return i.state.phrase(e)}var Kr=30,$r=/[\s\.,:;?!]/;function zl(i,{from:e,to:t}){let n=i.state.doc.lineAt(e),r=i.state.doc.lineAt(t).to,s=Math.max(n.from,e-Kr),o=Math.min(r,t+Kr),l=i.state.sliceDoc(s,o);if(s!=n.from){for(let a=0;a<Kr;a++)if(!$r.test(l[a+1])&&$r.test(l[a])){l=l.slice(a);break}}if(o!=r){for(let a=l.length-1;a>l.length-Kr;a--)if(!$r.test(l[a-1])&&$r.test(l[a])){l=l.slice(0,a);break}}return T.announce.of(`${i.state.phrase("current match")}. ${l} ${i.state.phrase("on line")} ${n.number}.`)}var O0=T.baseTheme({".cm-panel.cm-search":{padding:"2px 6px 4px",position:"relative","& [name=close]":{position:"absolute",top:"0",right:"4px",backgroundColor:"inherit",border:"none",font:"inherit",padding:0,margin:0},"& input, & button, & label":{margin:".2em .6em .2em 0"},"& input[type=checkbox]":{marginRight:".2em"},"& label":{fontSize:"80%",whiteSpace:"pre"}},"&light .cm-searchMatch":{backgroundColor:"#ffff0054"},"&dark .cm-searchMatch":{backgroundColor:"#00ffff8a"},"&light .cm-searchMatch-selected":{backgroundColor:"#ff6a0054"},"&dark .cm-searchMatch-selected":{backgroundColor:"#ff00ff8a"}}),jl=[At,_e.low(C0),O0];var is=new Map,bu=6e4,D0=15e3,E0=3e3;function B0(i){if(is.has(i))return is.get(i);let e=document.createElement("script");e.src="play/"+i;let t=new Promise((n,r)=>{let s=l=>{clearTimeout(o),e.onload=e.onerror=null,e.remove(),l?(is.delete(i),r(new Error(`Не удалось загрузить play/${i}. Проверь, что архив распакован целиком, и повтори попытку.`))):n()},o=setTimeout(()=>s(!0),bu);e.onerror=()=>s(!0),e.onload=()=>s(!1),document.head.append(e)});return is.set(i,t),t}var ss=class{constructor(e,t){this.file=e,this.create=t,this.serial=0,this.tasks=new Map}reset(e=new DOMException("Остановлено","AbortError")){this.worker?.terminate(),this.worker?.releaseURL?.(),this.worker=null,this.ready=!1;for(let t of this.tasks.values())t.finish(null,e)}async request(e,t){if(t?.throwIfAborted(),await B0(this.file),t?.throwIfAborted(),!this.worker){let r=this.worker=this.create();r.onmessage=({data:s})=>{if(r!==this.worker)return;let o=this.tasks.get(s.id);o&&(o.finish(s),["compiler","init","wasm"].includes(s.error)?this.reset():this.ready=!0)},r.onmessageerror=r.onerror=()=>{r===this.worker&&this.reset(new Error("Ошибка запуска компилятора. Повтори попытку в актуальном браузере."))}}let n=++this.serial;return new Promise((r,s)=>{let o=()=>this.reset(),l=setTimeout(()=>this.reset(new Error("Сборка заняла больше минуты. Сократи программу и повтори попытку.")),bu),a=(h,c)=>{clearTimeout(l),t?.removeEventListener("abort",o),this.tasks.delete(n),c?s(c):r(h)};this.tasks.set(n,{finish:a}),t?.addEventListener("abort",o,{once:!0});try{this.worker.postMessage({...e,id:n})}catch(h){this.reset(h)}})}},Mt=new ss("frontend.js",()=>globalThis.makeSakustFrontendWorker()),Kl=new ss("clang.js",()=>globalThis.makeSakustClangWorker()),rs;async function xu(i,e,t,n){if(e==="compile"&&rs?.text===i)return{...rs.result,cached:!0};n(Mt.ready?"Проверяю программу…":"Загружаю компилятор Sakust…");let r=await Mt.request({text:i,mode:e},t);if(t.throwIfAborted(),r.error||e!=="compile")return r;n(Kl.ready?"Собираю WebAssembly…":"Загружаю Clang для сборки WebAssembly…");let s=await Kl.request({c:r.c},t);return t.throwIfAborted(),s.error==="source"?{error:"c-length"}:(s.error||(rs={text:i,result:s}),s)}function $l(i,e,t,n){n.throwIfAborted();let r=URL.createObjectURL(new Blob([`// The lab and the editor run Sakust commands with this subset of WASI Preview 1.
// There are no preopened directories, environment variables, network or clock.
'use strict';
self.onmessage = async ({data}) => {
    const {binary, input, maxOutput, args = []} = data;
    const encoder = new TextEncoder();
    const argv = ['lab', ...args].map(value => encoder.encode(value + '\\0'));
    const argBytes = argv.reduce((n, arg) => n + arg.length, 0);
    const streams = [input, new Uint8Array(maxOutput), new Uint8Array(maxOutput)];
    const positions = [0, 0, 0];
    const exit = {}, overflow = {};
    const BADF = 8, SPIPE = 70;
    let memory, code = 0;
    // libc can grow linear memory between calls. Never cache a view across calls.
    const view = () => new DataView(memory.buffer);
    function transfer(fd, iovs, count, result) {
        const mem = view();
        const stream = streams[fd];
        const start = positions[fd];
        for (let i = 0; i < count; i++) {
            const ptr = mem.getUint32(iovs + 8 * i, true);
            const length = mem.getUint32(iovs + 8 * i + 4, true);
            if (fd === 0) {
                const chunk = stream.subarray(positions[0], positions[0] + length);
                new Uint8Array(memory.buffer, ptr, chunk.length).set(chunk);
                positions[0] += chunk.length;
                if (chunk.length < length) break;
            } else {
                if (positions[1] + positions[2] + length > maxOutput) throw overflow;
                stream.set(new Uint8Array(memory.buffer, ptr, length), positions[fd]);
                positions[fd] += length;
            }
        }
        mem.setUint32(result, positions[fd] - start, true);
        return 0;
    }
    const wasi = {
        args_sizes_get(argc, size) {
            view().setUint32(argc, argv.length, true);
            view().setUint32(size, argBytes, true);
            return 0;
        },
        args_get(ptr, buf) {
            const mem = view();
            for (const arg of argv) {
                mem.setUint32(ptr, buf, true);
                new Uint8Array(memory.buffer, buf, arg.length).set(arg);
                ptr += 4;
                buf += arg.length;
            }
            return 0;
        },
        fd_fdstat_get(fd, ptr) {
            if (!streams[fd]) return BADF;
            new Uint8Array(memory.buffer, ptr, 24).fill(0);
            view().setUint8(ptr, 2); // character device
            view().setUint32(ptr + 8, fd === 0 ? 2 : 64, true); // READ or WRITE
            return 0;
        },
        fd_read(fd, ...args) { return fd === 0 && streams[fd] ? transfer(fd, ...args) : BADF; },
        fd_write(fd, ...args) { return (fd === 1 || fd === 2) && streams[fd] ? transfer(fd, ...args) : BADF; },
        fd_seek(fd) { return streams[fd] ? SPIPE : BADF; },
        fd_close(fd) {
            if (!streams[fd]) return BADF;
            streams[fd] = null;
            return 0;
        },
        proc_exit(status) { code = status; throw exit; },
    };
    const [, stdout, stderr] = streams;
    try {
        const wasm = Uint8Array.from(atob(binary), ch => ch.charCodeAt(0));
        const {instance} = await WebAssembly.instantiate(wasm, {wasi_snapshot_preview1: wasi});
        memory = instance.exports.memory;
        // The host budgets guest execution separately from Worker startup and WASM compilation.
        if (data.notifyStart) self.postMessage({started: true});
        instance.exports._start();
    } catch (error) {
        if (error !== exit) {
            self.postMessage({error: error === overflow ? 'output' : 'wasm'});
            return;
        }
    }
    const utf8 = new TextDecoder('utf-8', {ignoreBOM: true});
    self.postMessage({code, stdout: utf8.decode(stdout.subarray(0, positions[1])),
        stderr: utf8.decode(stderr.subarray(0, positions[2]))});
};
`],{type:"text/javascript"})),s;try{s=new Worker(r,{name:"main.sak"})}catch(o){throw URL.revokeObjectURL(r),o}return new Promise((o,l)=>{function a(f,u){s.onmessage=s.onmessageerror=s.onerror=null,s.terminate(),URL.revokeObjectURL(r),clearTimeout(c),n.removeEventListener("abort",h),u?l(u):o(f)}let h=()=>a(null,n.reason),c=setTimeout(()=>a({error:"startup"}),D0);s.onmessage=({data:f})=>{if(!f.started)return a(f);clearTimeout(c),c=setTimeout(()=>a({error:"timeout"}),E0)},s.onmessageerror=s.onerror=()=>a({error:"wasm"}),n.addEventListener("abort",h,{once:!0});try{s.postMessage({binary:i,input:e,args:t,maxOutput:32768,notifyStart:!0})}catch(f){a(null,f)}})}function ku(){Mt.reset(),Kl.reset(),rs=null}var I0=new Set("func pub import let var return if else while for in break continue struct enum match extern defer".split(" ")),L0=Er.define({name:"sakust",startState:()=>({comment:!1,raw:!1,depth:0,frames:[]}),copyState:i=>({...i,frames:i.frames.slice()}),token(i,e){if(e.raw)return e.raw=!i.match(/^.*?"""/),e.raw&&i.skipToEnd(),"string";let t=e.frames;i.sol()&&t.length&&(t.length=0,e.comment=!1);let n=t.length-1;if(!e.comment&&t[n]===-1){if(i.match(/^(?:[^{}"\\]|\\.|\{\{|\}\})+/))return"string";let s=i.next();return s==="{"?(t[n]=0,"specialBrace"):(s==='"'&&t.pop(),"string")}if(e.comment||i.match("/*"))return e.comment=!i.match(/^.*?\*\//),e.comment&&i.skipToEnd(),"comment";if(i.eatSpace())return null;if(i.match("//"))return i.skipToEnd(),"comment";if(i.match('"""'))return e.raw=!0,"string";if(i.match('f"'))return t.push(-1),"string";if(i.match(/^"(?:[^"\\]|\\.)*"?/))return"string";if(i.match(/^\d+(?:\.\d+)?(?:[Ee][+-]?\d+)?/))return"number";if(i.match(/^[A-Za-z_]\w*/)){let s=i.current();return I0.has(s)?"keyword":/^(true|false)$/.test(s)?"bool":/^[A-Z]/.test(s)?"typeName":i.match(/^\s*\(/,!1)?"callName":"variableName"}let r=i.next();if(t.length){if(r==="{"&&t[n]++,r==="}"&&t[n]--===0)return"specialBrace"}else"{[(".includes(r)?e.depth++:"}])".includes(r)&&(e.depth=Math.max(0,e.depth-1));return null},indent(i,e,t){return i.comment||i.raw?null:Math.max(0,i.depth-Number(/^\s*[}\])]/.test(e)))*t.unit},tokenTable:{callName:k.function(k.variableName),specialBrace:k.special(k.brace)},languageData:{commentTokens:{line:"//",block:{open:"/*",close:"*/"}},closeBrackets:{brackets:["(","[","{",'"']},indentOnInput:/^\s*[}\])]$/}}),R0=An.define([{tag:[k.keyword,k.special(k.brace)],class:"tok-keyword"},{tag:k.function(k.variableName),class:"tok-call"},{tag:k.typeName,class:"tok-type"},{tag:k.string,class:"tok-string"},{tag:[k.number,k.bool],class:"tok-number"},{tag:k.comment,class:"tok-comment"}]),P0={3:"function",5:"property",6:"variable",13:"enum",14:"keyword",20:"constant",22:"class"};function vu(i,e,t){let n=e.toString(),r=n.replace(/^\uFEFF/,""),s=Array.from(n.slice(n.length-r.length,t)).length;return Mt.request({mode:i,text:r,offset:s})}async function N0(i){let e=i.matchBefore(/[a-zA-Z_]\w*/),t=e?.from??i.pos,{doc:n}=i.state;if(!i.explicit&&(!Mt.ready||!e&&!/[.:]/.test(n.sliceString(Math.max(0,t-1),t)))||/comment|string/i.test(ae(i.state).resolveInner(i.pos,-1).name)||n.length>65536)return null;try{let r=await vu("complete",n,i.pos);return i.aborted||!r.items?.length?null:{from:t,options:r.items.map(({label:s,detail:o,kind:l})=>({label:s,detail:o,type:P0[l]})),validFor:/^\w*$/}}catch{return null}}var os=R.define(),wu=te.define({create:()=>null,update(i,e){(e.docChanged||e.selection)&&(i=null);for(let t of e.effects)t.is(os)&&(i=t.value);return i},provide:i=>oi.from(i)});function _0({label:i,parameters:e},t){let n=document.createElement("div");n.className="cm-sak-signature",n.setAttribute("role","status");let r=e[t]?.label,s=r?i.indexOf(r,i.indexOf("(")+1):-1;if(s<0)n.textContent=i;else{let o=document.createElement("strong");o.textContent=r,n.append(i.slice(0,s),o,i.slice(s+r.length))}return{dom:n}}var Ul=oe.fromClass(class{constructor(i){this.view=i,this.serial=0}cancel(){clearTimeout(this.timer),this.serial++,this.tracking=!1}destroy(){this.cancel()}update(i){if(!i.view.hasFocus){this.cancel();return}if(!i.docChanged&&!i.selectionSet)return;let{doc:e,selection:t}=i.state,{head:n,empty:r}=t.main,s=i.docChanged&&n&&"(,".includes(e.sliceString(n-1,n));r&&(this.tracking||s)?this.request(!1):this.cancel()}request(i){this.cancel();let{view:e,serial:t}=this,{doc:n,selection:r}=e.state,{head:s,empty:o}=r.main;return!o||n.length>65536?!1:(this.tracking=!0,this.timer=setTimeout(async()=>{let l;try{({help:l}=await vu("signature",n,s))}catch{}if(t!==this.serial||!e.hasFocus||e.state.doc!==n||e.state.selection.main.head!==s)return;let a=l?.signatures[l.activeSignature];this.tracking=!!a,e.dispatch({effects:os.of(a?{pos:s,above:!0,create:()=>_0(a,l.activeParameter)}:null)})},i?0:120),!0)}dismiss(){return!this.tracking&&!this.view.state.field(wu)?!1:(this.cancel(),this.view.dispatch({effects:os.of(null)}),!0)}}),Gl=R.define(),Su=te.define({create:()=>P.none,update(i,e){e.docChanged&&(i=P.none);for(let t of e.effects)t.is(Gl)&&(i=t.value);return i},provide:i=>T.decorations.from(i)});function Cu(i,e){let{doc:t}=i.state,n=([c,f])=>{let u=t.line(c),d=Number(c===1&&u.text.startsWith("\uFEFF"));return u.from+Array.from(u.text).slice(0,f-1+d).join("").length};if(!e.start||!/(^|\/)main\.sak$/.test(e.path))return null;let r=n(e.start),s=Math.max(r,n(e.end)),o=[P.line({class:"cm-sak-error-line"}).range(t.lineAt(r).from)];r<s&&o.push(P.mark({class:"cm-sak-error",attributes:{title:e.message}}).range(r,s)),i.dispatch({effects:Gl.of(P.set(o,!0))});let l=/^[A-Za-z_]\w*$/,a=e.replacement,h=typeof a=="string"&&l.test(a)&&l.test(t.sliceString(r,s));return{jump(){i.state.doc===t&&(i.dispatch({selection:{anchor:r,head:s},effects:T.scrollIntoView(r,{y:"center"})}),i.focus())},fix:h?()=>i.state.doc!==t?!1:(i.dispatch({changes:{from:r,to:s,insert:a},selection:{anchor:r+a.length},annotations:xi.of("full"),scrollIntoView:!0}),i.focus(),!0):null}}function Jl(i){i.state.field(Su).size&&i.dispatch({effects:Gl.of(P.none)})}var F0=j.phrases.of({Find:"Искать",Replace:"Заменить на",next:"Далее",previous:"Назад",all:"Все","match case":"С учётом регистра",regexp:"Рег. выражение","by word":"Слово целиком",replace:"Заменить","replace all":"Заменить всё",close:"Закрыть","Go to line":"К строке",go:"Перейти","current match":"Совпадение","on line":"в строке","No matching completions":"Нет подсказок",Completions:"Подсказки","replaced $ matches":"Заменено совпадений — $","replaced match on line $":"Заменено в строке $"});function Au(i,e){return j.create({doc:i,extensions:[F0,L0,Gc(R0),Cc(),Ac(),gc(),mf(),zt.of("    "),j.tabSize.of(4),Qc(),$c(),iu(),au({override:[N0],activateOnTypingDelay:220,defaultKeymap:!1}),uu({top:!0}),Su,wu,Ul,T.focusChangeEffect.of((t,n)=>n?null:os.of(null)),si.of([{key:"Mod-Shift-Space",run:t=>t.plugin(Ul).request(!0)},{key:"Escape",run:t=>t.plugin(Ul).dismiss()},...Rl,...ou,...yu,...xf,...Kf]),T.contentAttributes.of({"aria-label":"Код программы на Sakust",spellcheck:"false",autocapitalize:"off",autocorrect:"off",translate:"no"}),T.updateListener.of(e),T.lineWrapping]})}var Tu="sakust:play:1:",Yl=new Map,Xl=new Set;function Mu(i){i.preventDefault(),i.returnValue=!0}function Ql(i,e){e?Xl.add(i):Xl.delete(i),Xl.size?window.addEventListener("beforeunload",Mu):window.removeEventListener("beforeunload",Mu)}var Yt=new Map(re.map(i=>[i.id,i]));function Mi(i){return{source:i.source,input:i.input.replace(/\r\n?/g,`
`),args:(i.args??[]).join(`
`)}}function W0(i){return i&&["source","input","args"].every(e=>typeof i[e]=="string")}function Zl(i){if(Yl.has(i))return Yl.get(i);let e={saved:null,value:null,state:""};try{e.saved=localStorage.getItem(Tu+i);let t=JSON.parse(e.saved);W0(t)&&(e.value=t,e.state="Черновик сохранён")}catch{e.state="Хранилище недоступно"}return Yl.set(i,e),e}function Ou(i){let e=Zl(i.id);return{...e.value||Mi(i),state:e.state}}function as(i,e){let t=Zl(i.id),n=Mi(i),r=i.id==="local",s=Object.keys(n).some(a=>e[a]!==n[a]);t.value=r?{...e,file:i.label,original:i.original}:s?e:null;let o=Tu+i.id,l=t.value?JSON.stringify(t.value):null;try{let a=localStorage.getItem(o);return a!==t.saved?(Ql(i.id,s&&a!==l),t.state="Другая вкладка изменила копию. Скачай код."):(l===null?localStorage.removeItem(o):localStorage.setItem(o,l),t.saved=l,Ql(i.id,!1),t.state=l?"Черновик сохранён":"")}catch{let a=s&&t.saved!==l;return Ql(i.id,a),t.state=a?"Не сохранено. Скачай код.":"Хранилище недоступно"}}function ea(i,e){let t=e.replace(/^\uFEFF/,"").replace(/\r\n?/g,`
`),n={id:"local",label:i,original:e,source:t,input:""};return Yt.set(n.id,n),n}function Du(i,e){if(i.id!=="local")return e;let{original:t}=i;if(e===i.source)return t;let n=t.startsWith("\uFEFF")?"\uFEFF":"",r=t.includes(`\r
`)&&!/[\r\n]/.test(t.replaceAll(`\r
`,""));return n+(r?e.replaceAll(`
`,`\r
`):e)}var ls=Zl("local").value;typeof ls?.file=="string"&&typeof ls.original=="string"&&ea(ls.file,ls.original);var E=i=>document.getElementById("play-"+i),In=E("example"),Xt=E("input"),Ot=E("args"),En=E("run"),ta=E("status"),Ln=E("stdout"),ra=E("stderr"),Ti=E("jump"),Oi=E("fix"),Bi=E("stats"),j0=Bi.textContent,na=E("origin"),Ii=E("feedback"),Tt=E("selection"),sa=E("tests"),oa=new TextEncoder,Rn=i=>oa.encode(i).byteLength,H0="Нажми «Запустить», чтобы увидеть вывод программы.",V0=na.querySelector("svg"),G,Ne,ht,Bn,ia,Eu;function Di(i){let e=document.getElementById("notice");clearTimeout(Eu),e.textContent=i,Eu=setTimeout(()=>{e.textContent=""},4e3)}function he(i,e="idle"){ta.dataset.state=e,ta.textContent=i}function la(){Bn=null,Bi.textContent=j0,Ln.textContent=ra.textContent=Ii.textContent=Tt.value="",Ii.hidden=Tt.hidden=!0,E("errbox").hidden=Ln.hidden=E("copy").hidden=E("wasm").hidden=Ti.hidden=Oi.hidden=!0,Ti.onclick=Oi.onclick=null,ta.parentElement.scrollTop=0,he(H0)}function Bu(i,e,t="stderr"){Ln.textContent=i,Ln.hidden=!i,ra.textContent=e,E("errlabel").textContent=t,E("errbox").hidden=!e,E("copy").hidden=!i&&!e}function hs(i){E("check").disabled=E("format").disabled=sa.disabled=i,En.classList.toggle("running",i),En.querySelector("span").textContent=i?"Остановить":"Запустить",En.title=i?"Остановить проверку, сборку или выполнение":"Собрать и выполнить программу"}function cs(){ht&&(ht.abort(),ht=null,hs(!1),he("Остановлено. Можно запустить снова.","stopped"))}function aa(){return{source:Ne.state.doc.toString(),input:Xt.value,args:Ot.value}}function Iu(){let i=Rn(Xt.value);E("count").textContent=i+" / 8192 байт",Xt.setAttribute("aria-invalid",String(i>8192)),Ot.setAttribute("aria-invalid",String(!!Li()))}function Li(){if(Ot.value.includes("\0"))return"Аргументы не могут содержать нулевой байт.";if(Rn(Ot.value)>8192)return"Сократи аргументы до 8192 байт в UTF-8.";if(Ot.value.split(`
`).length>128)return"Допускается до 128 аргументов."}function Lu(i){let e=i.selection.main.head,t=i.doc.lineAt(e),n=Array.from(t.text.slice(0,e-t.from)).length+1;E("position").textContent="Стр. "+t.number+" · Столб. "+n}function Ru(i){let e=i||(G.id==="main"?"Новый файл":"Исходный пример");E("draft").textContent!==e&&(E("draft").textContent=e),E("draft").classList.toggle("warning",!!i&&i!=="Черновик сохранён")}function Pu(){cs(),la(),Iu();let i=aa();Ru(as(G,i)),Rn(i.source)>65536?he("Сократи программу до 64 КиБ в UTF-8.","error"):Rn(Xt.value)>8192?he("Сократи ввод до 8192 байт в UTF-8.","error"):Li()&&he(Li(),"error")}function q0(i){(i.docChanged||i.selectionSet)&&Lu(i.state),i.docChanged&&Pu()}function Ri(i,e=!0){cs(),ia=null,G=i;let t=Ou(G),n=Au(t.source,q0);Ne?Ne.setState(n):Ne=new T({state:n,parent:E("editor")}),Ne.scrollDOM.scrollTop=0;let r=G.id==="local"?G.label:G.id.replace(/\.sak$/,"")+".sak";if(E("name").textContent=E("name").title=r,In.value=G.id,In.title=G.label,E("task").hidden=!G.exercise,E("instructions").open=!1,G.exercise){let{title:s,rule:o,inputs:l}=G.exercise;E("task-title").textContent=s,E("rule").textContent=o,sa.querySelector("span").textContent="Запустить тесты · "+l.length}Xt.value=t.input,Ot.value=t.args,E("args-box").open=!!t.args,na.href=G.href||"01-start.html",na.replaceChildren(G.href?G.href.startsWith("lab.")?"К заданию ":"К разбору программы ":"К первому уроку ",V0),e&&history.replaceState(null,"","#sample-"+G.id),Lu(n),Iu(),Ru(t.state),la()}function Nu(){let i=location.hash.startsWith("#sample-")&&location.hash.slice(8),e=Yt.get(i);e&&e!==G?Ri(e,!1):G||Ri(Yt.get("books"),!1)}function _u(){let i=Yt.get("local");i&&(In.querySelector('[value="local"]')?.remove(),In.add(new Option(i.label,"local"),2))}_u();Nu();window.addEventListener("hashchange",Nu);In.onchange=()=>Ri(Yt.get(In.value));for(let i of[Xt,Ot])i.oninput=()=>{Jl(Ne),Pu()};E("reset").onclick=()=>{let i=Mi(G),e=aa();Object.keys(i).some(t=>e[t]!==i[t])&&!confirm("Вернуть исходный код, ввод и аргументы? Текущий черновик будет заменён.")||(as(G,i),Ri(G))};function Ei(i){let e={source:"Ошибка в программе",length:"Сократи программу до 64 КиБ в UTF-8.","c-length":"После преобразования программа слишком велика. Сократи код.",depth:"Слишком много вложенных выражений. Раздели вычисление на несколько шагов.",module:"Для модуля "+i.name+" запусти программу на компьютере.",parallel:"Для многопоточной программы нужен компилятор на компьютере.",extern:"Внешние функции доступны при запуске на компьютере.",unsupported:"В браузере недоступны системные функции "+(i.imports??[]).join(", ")+".",init:"Не удалось загрузить Clang. Проверь распаковку архива и доступную память.",compiler:"Не удалось выполнить компилятор Sakust. Повтори попытку в актуальном браузере.",compile:"Clang не смог собрать WebAssembly.",busy:"Компилятор занят. Повтори попытку.",wasm:"Программа прервана. Проверь операции и расход памяти.",startup:"Браузер не успел подготовить WebAssembly за 15 секунд. Повтори запуск.",timeout:"Программа работала дольше 3 секунд. Проверь условия циклов.",output:"Вывод превысил 32 КиБ. Сократи число напечатанных строк."};he(e[i.error]||"Не удалось выполнить программу.","error"),Bu("",i.diagnostics||"","Сообщение компилятора");let t=Cu(Ne,i);t&&(Ti.hidden=!1,Ti.textContent="Строка "+i.start[0]+", столбец "+i.start[1]+" →",Ti.onclick=t.jump,t.fix&&(Oi.hidden=!1,Oi.textContent="Заменить на "+i.replacement,Oi.onclick=()=>{t.fix()&&he("Имя исправлено. Ctrl+Z отменит правку. Проверь программу ещё раз.")}))}function z0(i){let{doc:e,selection:t}=Ne.state;if(e.toString()===i)return he("Код уже отформатирован.","ok");let n=t.main.head,r=e.lineAt(n),s=i.split(`
`),o=Math.min(r.number,s.length),l=s.slice(0,o-1).reduce((a,h)=>a+h.length+1,0)+Math.min(n-r.from,s[o-1].length);Ne.dispatch({changes:{from:0,to:e.length,insert:i},selection:{anchor:l},annotations:xi.of("full")}),he("Код отформатирован. Ctrl+Z отменит правку.","ok")}async function K0(i,{id:e,exercise:t},n,r){let{inputs:s}=t;for(let[o,l]of s.entries()){let a=`Тест ${o+1} из ${s.length}`;r(a+"…");let h=await $l(i,oa.encode(l),[],n);if(n.throwIfAborted(),h.error){Ei(h),Bi.textContent=a;return}let c=JSON.stringify({exercise:e,index:o,result:h}),f=await Mt.request({mode:"judge",text:c},n);if(n.throwIfAborted(),f.error)return Ei(f);if(!f.passed)return Ii.textContent=f.details,Ii.hidden=E("copy").hidden=!1,Bi.textContent="Пройдено "+o+" из "+s.length,he(a+" · "+f.label,"error")}he(`Пройдено ${s.length} из ${s.length} тестов.`,"ok")}async function fs(i){if(ht)return;Jl(Ne),la();let{source:e,input:t,args:n}=aa();if(Rn(e)>65536)return Ei({error:"length"});if(i==="compile"){if(Rn(t)>8192)return Xt.focus(),he("Сократи ввод до 8192 байт в UTF-8.","error");if(Li())return E("args-box").open=!0,Ot.focus(),he(Li(),"error")}let r=ht=new AbortController,s=r.signal;hs(!0);let o=a=>{s.aborted||he(a,"busy")},l=performance.now();try{let a=await xu(e,i==="tests"?"compile":i,s,o);if(s.throwIfAborted(),a.error)return Ei(a);if(i==="check")return he("Синтаксис и типы проверены. Ошибок нет.","ok");if(i==="format")return ht=null,hs(!1),z0(a.formatted);if(Bn=a.binary,E("wasm").hidden=!1,i==="tests")return await K0(Bn,G,s,o);o("Выполняю программу…");let h=await $l(Bn,oa.encode(t),n?n.split(`
`):[],s);s.throwIfAborted();let c=Math.round(performance.now()-l);if(Bi.textContent=(a.cached?"Повторный запуск":"Сборка и запуск")+" · "+c+" мс",h.error)return Ei(h);let{code:f,stdout:u,stderr:d}=h;Bu(u,d),he((u||d?"Код выхода ":"Нет вывода · код выхода ")+f,f?"error":"ok")}catch(a){s.aborted||he(a.message||"Не удалось выполнить команду.","error")}finally{ht===r&&(ht=null,hs(!1)),!s.aborted&&matchMedia("(max-width: 52rem)").matches&&!Ne.hasFocus&&E("heading").closest("section").scrollIntoView({block:"nearest"})}}En.onclick=()=>ht?cs():fs("compile");E("check").onclick=()=>fs("check");sa.onclick=()=>{G.exercise&&fs("tests")};E("format").onclick=()=>fs("format");/Mac|iPhone|iPad/.test(navigator.platform)&&(En.querySelector("kbd").textContent="⌘ ↵");document.addEventListener("keydown",i=>{!(i.ctrlKey||i.metaKey)||i.shiftKey||i.altKey||i.isComposing||document.querySelector("dialog[open]")||(i.key==="Enter"||i.code==="KeyS")&&(i.preventDefault(),i.stopPropagation(),i.repeat||(i.key==="Enter"?En:E("save")).click())},!0);window.addEventListener("pagehide",()=>{cs(),ku()});function Fu(i,e,t){let n=URL.createObjectURL(new Blob([i],{type:e})),r=document.createElement("a");r.download=t,r.href=n,r.click(),setTimeout(()=>URL.revokeObjectURL(n),3e4)}E("save").onclick=()=>Fu(Du(G,Ne.state.doc.toString()),"text/plain;charset=utf-8",E("name").textContent);E("wasm").onclick=()=>{Bn&&Fu(Uint8Array.from(atob(Bn),i=>i.charCodeAt(0)),"application/wasm",E("name").textContent.replace(/\.sak$/i,"")+".wasm")};E("open").onclick=()=>E("upload").click();E("upload").onchange=async i=>{let[e]=i.target.files;if(i.target.value="",!e)return;if(!/\.sak$/i.test(e.name))return Di("Выбери файл с расширением .sak.");if(e.size>65536)return Di("Файл больше 64 КиБ. Открой меньший файл.");let t=ia={};try{let n=new TextDecoder("utf-8",{fatal:!0,ignoreBOM:!0}).decode(await e.arrayBuffer());if(ia!==t||Yt.has("local")&&!confirm("Заменить ранее открытую копию файла? Сохрани её на диск, если она нужна."))return;let r=ea(e.name,n);as(r,Mi(r)),_u(),Ri(r)}catch{Di("Не удалось открыть файл. Проверь, что он сохранён в UTF-8.")}};Tt.onblur=()=>{Tt.hidden=!0};E("copy").onclick=async()=>{let i=Ii.textContent||[Ln.textContent,ra.textContent].filter(Boolean).join(Ln.textContent.endsWith(`
`)?"":`
`);try{await navigator.clipboard.writeText(i),Di("Результат скопирован")}catch{Tt.value=i,Tt.hidden=!1,Tt.focus(),Tt.select(),Di("Скопируй выделенный текст через меню или сочетанием клавиш.")}};E("controls").disabled=!1;})();
