const REPETITIONS: usize = 500_000;

fn main() {
    let text = "Sakust café".as_bytes();
    let mut total: u64 = 0;

    for _ in 0..REPETITIONS {
        for index in 0..text.len() {
            total += u64::from(text[index]);
        }
    }

    println!("{total}");
}
