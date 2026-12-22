const LIMIT: i64 = 1_000_000;

fn main() {
    let values: Vec<i64> = (0..LIMIT).collect();
    let total: i64 = values.iter().copied().sum();
    println!("{total}");
}
