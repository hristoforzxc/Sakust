//! Shared source for rustc and the Rust dialect of Rattle.
use std::env;
use std::fs::File;
use std::io::Read;

fn main() {
    let mut args = env::args().skip(1);
    let mut file = File::open(args.next().unwrap()).unwrap();
    let low: u8 = args.next().unwrap().parse().unwrap();
    let high: u8 = args.next().unwrap().parse().unwrap();
    assert!(low <= high && args.next().is_none());
    let (mut count, mut sum) = (0_i64, 0_i64);
    let mut data = [0_u8; 65536];
    loop {
        let n = file.read(&mut data).unwrap();
        if n == 0 {
            break;
        }
        count += n as i64;
        let mut block = 0_i64;
        for &x in &data[..n] {
            if x >= low && x <= high {
                block += x as i64;
            }
        }
        sum += block;
    }
    println!("{count}\t{sum}");
}
