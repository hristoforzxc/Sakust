//! Shared by rustc and Rattle's Rust dialect. Transform each input block in place.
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
        "lower" => 0,
        "square" => 1,
        "invert" => 2,
        "negative" => 3,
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
        let block = &mut data[..n];
        match op {
            0 => {
                for x in block.iter_mut() {
                    *x = x.to_ascii_lowercase();
                }
            }
            1 => {
                for x in block.iter_mut() {
                    let v = *x as u16;
                    *x = (v * v / 255) as u8;
                }
            }
            2 => {
                for x in block.iter_mut() {
                    *x = !*x;
                }
            }
            _ => {
                for x in block.iter_mut() {
                    let v = *x as u16;
                    *x = 255 - (v * v / 255) as u8;
                }
            }
        }
        out.write_all(block).unwrap();
    }
    out.flush().unwrap();
}
