//! Explicit AVX2 control for the two counts and the ASCII validity test.
use std::arch::x86_64::*;

fn inspect(data: &[u8], op: u8, table: &[u8; 256]) -> u64 {
    if op == 2 {
        return data.contains(&0) as u64;
    }
    let mut columns = [0_u8; 16];
    for x in 0..128 {
        columns[x & 15] |= table[x] << (x >> 4);
    }
    let mut chunks = data.chunks_exact(32);
    let mut count;
    // The harness probes AVX2 before running this build. Both loads cover
    // complete arrays, and the last partial vector stays on the scalar path.
    unsafe {
        let cols = _mm256_broadcastsi128_si256(_mm_loadu_si128(columns.as_ptr().cast()));
        let bits = _mm256_broadcastsi128_si256(_mm_setr_epi8(1, 2, 4, 8, 16, 32, 64, -128, 0, 0, 0, 0, 0, 0, 0, 0));
        let zero = _mm256_setzero_si256();
        let mut total = zero;
        for chunk in &mut chunks {
            let v = _mm256_loadu_si256(chunk.as_ptr().cast());
            let indices = _mm256_and_si256(_mm256_srli_epi16::<4>(v), _mm256_set1_epi8(15));
            let hits = _mm256_and_si256(_mm256_shuffle_epi8(cols, v), _mm256_shuffle_epi8(bits, indices));
            let miss = _mm256_cmpeq_epi8(hits, zero);
            if op == 3 {
                if _mm256_movemask_epi8(miss) != 0 {
                    return 0;
                }
            } else {
                let flags = _mm256_andnot_si256(miss, _mm256_set1_epi8(1));
                total = _mm256_add_epi64(total, _mm256_sad_epu8(flags, zero));
            }
        }
        let lanes: [u64; 4] = std::mem::transmute(total);
        count = lanes.iter().sum::<u64>();
    }
    if op == 3 {
        return chunks.remainder().iter().all(|&x| table[x as usize] != 0) as u64;
    }
    for &x in chunks.remainder() {
        count += table[x as usize] as u64;
    }
    count
}

use std::env;
use std::fs::File;
use std::io::Read;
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
