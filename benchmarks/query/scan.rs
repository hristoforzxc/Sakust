//! A single pass with an ASCII classification table shared by rustc and Rattle.
use std::env;
use std::fs::File;
use std::io::Read;
use std::process::exit;

fn inspect(data: &[u8], op: u8, table: &[u8; 256]) -> u64 {
    if op == 2 {
        return data.contains(&0) as u64;
    }
    if op == 3 {
        for &x in data {
            if table[x as usize] == 0 {
                return 0;
            }
        }
        return 1;
    }
    let mut count = 0_u64;
    for &x in data {
        count += table[x as usize] as u64;
    }
    count
}

fn main() {
    let mut args = env::args().skip(1);
    let path = match args.next() {
        Some(value) => value,
        None => exit(2),
    };
    let mode = match args.next() {
        Some(value) => value,
        None => exit(2),
    };
    if args.next().is_some() {
        exit(2);
    }
    let op = match mode.as_str() {
        "separators" => 0,
        "unreserved" => 1,
        "any" => 2,
        "all" => 3,
        _ => exit(2),
    };
    let mut file = match File::open(path) {
        Ok(file) => file,
        Err(_) => exit(1),
    };
    let mut table = [0_u8; 256];
    for x in 0..128_usize {
        let space = x == 9 || x == 10 || x == 13;
        let lower = x | 32;
        table[x] = match op {
            0 => space || x == 44 || x == 58 || x == 59 || x == 124,
            1 => (lower >= 97 && lower <= 122) || (x >= 48 && x <= 57)
                || x == 45 || x == 46 || x == 95 || x == 126,
            2 => x == 0,
            _ => space || (x >= 32 && x <= 126),
        } as u8;
    }
    let mut data = [0_u8; 65536];
    let (mut blocks, mut total, mut weighted) = (0_u64, 0_u64, 0_u64);
    loop {
        let n = file.read(&mut data).unwrap();
        if n == 0 {
            break;
        }
        let value = inspect(&data[..n], op, &table);
        blocks += 1;
        total += value;
        weighted += blocks * value;
    }
    println!("{blocks}\t{total}\t{weighted}");
}
