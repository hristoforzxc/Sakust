//! Shared rustc and Rattle source. Pack retained bytes into one reserved vector.
use std::env;
use std::fs::File;
use std::io::{self, Read, Write};
use std::process::exit;

fn main() {
    let mut args = env::args().skip(1);
    let path = match args.next() {
        Some(x) => x,
        None => exit(2),
    };
    let mode = match args.next() {
        Some(x) => x,
        None => exit(2),
    };
    let take: usize = match mode.as_str() {
        "none" => 0,
        "sparse" => 24,
        "page" => 4096,
        "dense" => 61440,
        _ => exit(2),
    };
    let size = match args.next() {
        Some(x) => match x.parse::<usize>() {
            Ok(n) if n <= 67108864 => n,
            _ => exit(2),
        },
        None => exit(2),
    };
    if args.next().is_some() {
        exit(2);
    }
    let mut file = match File::open(path) {
        Ok(x) => x,
        Err(_) => exit(1),
    };
    let mut saved = Vec::with_capacity(((size + 65535) / 65536) * take);
    let mut data = [0_u8; 65536];
    let (mut total, mut check) = (0_usize, 0_usize);
    loop {
        let mut n = 0;
        while n < data.len() {
            let count = match file.read(&mut data[n..]) {
                Ok(count) => count,
                Err(_) => exit(1),
            };
            if count == 0 {
                break;
            }
            n += count;
        }
        if n == 0 {
            break;
        }
        total += n;
        if total > size {
            exit(1);
        }
        let first = data[0] as usize;
        check += first + data[n - 1] as usize;
        if take > 0 {
            let start = if n > 256 { first + 1 } else { 0 };
            let stop = if n < start + take { n } else { start + take };
            saved.extend_from_slice(&data[start..stop]);
        }
    }
    drop(file);
    if total != size {
        exit(1);
    }
    println!("{total} {check}");
    let mut out = io::stdout().lock();
    // Only the final block can produce fewer than take bytes.
    let mut end = saved.len();
    while end > 0 {
        let start = ((end - 1) / take) * take;
        out.write_all(&saved[start..end]).unwrap();
        end = start;
    }
    out.flush().unwrap();
}
