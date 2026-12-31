//! Safe Rust shared with the pinned Rattle compiler. Fixed-size I/O blocks.
use std::env;
use std::fs::File;
use std::io::{self, Read, Write};
use std::process::exit;

fn main() {
    let mut args = env::args().skip(1);
    let path = match args.next() { Some(x) => x, None => exit(2) };
    let mode = match args.next() { Some(x) => x, None => exit(2) };
    let count = match args.next() {
        Some(x) => match x.parse::<usize>() {
            Ok(n) if n <= 4194304 => n,
            _ => exit(2),
        },
        None => exit(2),
    };
    if args.next().is_some() || (mode != "sort" && mode != "indices") { exit(2); }
    let mut file = match File::open(path) { Ok(f) => f, Err(_) => exit(1) };
    let mut values = Vec::with_capacity(count);
    let mut block = [0_u8; 65536];
    let mut used = 0;
    loop {
        let n = match file.read(&mut block[used..]) { Ok(x) => x, Err(_) => exit(1) };
        if n == 0 { break; }
        let end = n + used;
        let mut pos = 0;
        if end / 8 > count - values.len() { exit(1); }
        while pos + 8 <= end {
            values.push(i64::from_le_bytes([
                block[pos], block[pos + 1], block[pos + 2], block[pos + 3],
                block[pos + 4], block[pos + 5], block[pos + 6], block[pos + 7],
            ]));
            pos += 8;
        }
        used = end - pos;
        for i in 0..used { block[i] = block[pos + i]; }
    }
    if used != 0 || values.len() != count { exit(1); }
    drop(file);
    if mode == "indices" {
        let mut order = Vec::with_capacity(count);
        for i in 0..count { order.push(i as i64); }
        order.sort_unstable_by_key(|i| (values[*i as usize], *i));
        values = order;
    } else {
        values.sort_unstable();
    }
    let mut out = io::stdout().lock();
    for value in values {
        block[used..used + 8].copy_from_slice(&value.to_le_bytes());
        used += 8;
        if used == block.len() {
            out.write_all(&block).unwrap();
            used = 0;
        }
    }
    out.write_all(&block[..used]).unwrap();
    out.flush().unwrap();
}
