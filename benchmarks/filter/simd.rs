//! Hand-written AVX2 control. The driver checks AVX2 before launching it.
use std::arch::x86_64::*;

const fn orders() -> [[u8; 8]; 256] {
    let mut order = [[0; 8]; 256];
    let mut m = 0;
    while m < 256 {
        let mut pos = 0;
        let mut j = 0;
        while j < 8 {
            if m & (1 << j) != 0 {
                order[m][pos] = j;
                pos += 1;
            }
            j += 1;
        }
        m += 1;
    }
    order
}
static ORDER: [[u8; 8]; 256] = orders();

#[inline]
unsafe fn control(a: u8, b: u8) -> __m128i {
    let x = _mm_loadl_epi64(ORDER[a as usize].as_ptr().cast());
    let y = _mm_loadl_epi64(ORDER[b as usize].as_ptr().cast());
    _mm_unpacklo_epi64(x, _mm_add_epi8(y, _mm_set1_epi8(8)))
}

fn compact(data: &mut [u8], op: i32) -> usize {
    let (lo, span) = match op {
        0 => (32u8, 94u8),
        1 => (1, 254),
        2 => (48, 9),
        _ => (97, 25),
    };
    let lower = if op == 3 { 32 } else { 0 };
    let adjust = if op == 2 { 48 } else { 0 };
    let n = data.len() & !31;
    let mut used = 0;
    // One full vector precedes four overlapping eight-byte stores. Each
    // group advances by at most eight, so no store can change unread data.
    unsafe {
        let p = data.as_mut_ptr();
        let base = _mm256_set1_epi8((lo ^ 128) as i8);
        let width = _mm256_set1_epi8((span ^ 128) as i8);
        for i in (0..n).step_by(32) {
            let v = _mm256_loadu_si256(p.add(i).cast());
            let x = _mm256_or_si256(v, _mm256_set1_epi8(lower as i8));
            let drop = _mm256_cmpgt_epi8(_mm256_sub_epi8(x, base), width);
            let mask = !_mm256_movemask_epi8(drop);
            if mask == 0 { continue; }
            let y = _mm256_sub_epi8(x, _mm256_set1_epi8(adjust as i8));
            if mask == -1 {
                _mm256_storeu_si256(p.add(used).cast(), y);
                used += 32;
                continue;
            }
            let [a, b, c, d] = mask.to_le_bytes();
            let idx = _mm256_set_m128i(control(c, d), control(a, b));
            let pack = _mm256_shuffle_epi8(y, idx);
            let left = _mm256_castsi256_si128(pack);
            let right = _mm256_extracti128_si256::<1>(pack);
            _mm_storel_epi64(p.add(used).cast(), left);
            used += a.count_ones() as usize;
            _mm_storel_epi64(p.add(used).cast(), _mm_srli_si128::<8>(left));
            used += b.count_ones() as usize;
            _mm_storel_epi64(p.add(used).cast(), right);
            used += c.count_ones() as usize;
            _mm_storel_epi64(p.add(used).cast(), _mm_srli_si128::<8>(right));
            used += d.count_ones() as usize;
        }
    }
    for i in n..data.len() {
        let x = data[i] | lower;
        data[used] = x.wrapping_sub(adjust);
        used += (x.wrapping_sub(lo) <= span) as usize;
    }
    used
}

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
        let used = compact(&mut data[..n], op);
        out.write_all(&data[..used]).unwrap();
    }
    out.flush().unwrap();
}
