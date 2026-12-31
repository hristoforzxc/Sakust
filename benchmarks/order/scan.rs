//! Read and write the i64 allocation directly on the benchmark's x86-64 hosts.
use std::env;
use std::fs::File;
use std::io::{self, Read, Write};
use std::process::exit;
use std::slice;

#[cfg(not(target_endian = "little"))]
compile_error!("binary_order comparisons require a little-endian host");

fn main() {
    let mut args = env::args().skip(1);
    let path = args.next().unwrap_or_else(|| exit(2));
    let mode = args.next().unwrap_or_else(|| exit(2));
    let count = args.next().and_then(|s| s.parse::<usize>().ok())
        .filter(|&n| n <= 4194304).unwrap_or_else(|| exit(2));
    if args.next().is_some() || (mode != "sort" && mode != "indices") { exit(2); }
    let mut file = File::open(path).unwrap_or_else(|_| exit(1));
    let mut values = vec![0_i64; count];
    // SAFETY: The initialized allocation contains count * 8 bytes. Every bit
    // pattern is an i64. The exclusive byte borrow ends before using the keys.
    let input = unsafe { slice::from_raw_parts_mut(values.as_mut_ptr().cast::<u8>(), count * 8) };
    if file.read_exact(input).is_err() || !matches!(file.read(&mut [0]), Ok(0)) { exit(1); }
    drop(file);
    if mode == "indices" {
        let mut order: Vec<i64> = (0..count as i64).collect();
        if cfg!(stable_order) {
            order.sort_by_key(|i| values[*i as usize]);
        } else {
            order.sort_unstable_by_key(|i| (values[*i as usize], *i));
        }
        values = order;
    } else if cfg!(stable_order) {
        values.sort();
    } else {
        values.sort_unstable();
    }
    // SAFETY: Both branches produce count initialized i64s. The vector is
    // unchanged and remains live until the synchronous write has completed.
    let output = unsafe { slice::from_raw_parts(values.as_ptr().cast::<u8>(), count * 8) };
    let mut out = io::stdout().lock();
    out.write_all(output).unwrap();
    out.flush().unwrap();
}
