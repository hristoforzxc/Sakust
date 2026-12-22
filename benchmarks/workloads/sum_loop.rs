const LIMIT: i64 = 100_000_000;

fn main() {
    let mut index: i64 = 0;
    let mut total: i64 = 0;
    while index < LIMIT {
        total += index;
        index += 1;
    }
    println!("{total}");
}
