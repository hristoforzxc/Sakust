const LIMIT: i64 = 50_000_000;

fn increment(value: i64) -> i64 {
    value + 1
}

fn main() {
    let mut index: i64 = 0;
    let mut total: i64 = 0;
    while index < LIMIT {
        total = increment(total);
        index += 1;
    }
    println!("{total}");
}
