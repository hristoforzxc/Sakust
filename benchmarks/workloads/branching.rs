const LIMIT: i64 = 50_000_000;

fn main() {
    let mut index: i64 = 0;
    let mut total: i64 = 0;
    while index < LIMIT {
        if index % 2 == 0 {
            total += index;
        } else {
            total -= index;
        }
        index += 1;
    }
    println!("{total}");
}
