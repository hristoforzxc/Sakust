//! One in-place pass. Shared by rustc and Rattle's Rust dialect.
use std::env;
use std::fs::File;
use std::io::{self, Read, Write};
use std::process::exit;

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
        "printable" => 0,
        "nonzero" => 1,
        "digits" => 2,
        "letters" => 3,
        _ => exit(2),
    };
    let mut file = match File::open(path) {
        Ok(file) => file,
        Err(_) => exit(1),
    };
    let mut out = io::stdout().lock();
    let mut data = [0_u8; 65536];
    loop {
        let n = file.read(&mut data).unwrap();
        if n == 0 {
            break;
        }
        let mut used = 0_usize;
        match op {
            0 => {
                for i in 0..n {
                    let x = data[i];
                    data[used] = x;
                    used += (x.wrapping_sub(32) < 95) as usize;
                }
            }
            1 => {
                for i in 0..n {
                    let x = data[i];
                    data[used] = x;
                    used += (x != 0) as usize;
                }
            }
            2 => {
                for i in 0..n {
                    let x = data[i].wrapping_sub(48);
                    data[used] = x;
                    used += (x < 10) as usize;
                }
            }
            _ => {
                for i in 0..n {
                    let x = data[i] | 32;
                    data[used] = x;
                    used += (x.wrapping_sub(97) < 26) as usize;
                }
            }
        }
        out.write_all(&data[..used]).unwrap();
    }
    out.flush().unwrap();
}
