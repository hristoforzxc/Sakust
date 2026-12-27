//! x86-64 controls. Same I/O as scan.rs with explicit SIMD reductions.
use std::arch::x86_64::*;
use std::env;
use std::fs::File;
use std::io::Read;

#[cfg(not(band_avx2))]
#[inline]
fn band(data: &[u8], low: u8, high: u8) -> i64 {
    let mut chunks = data.chunks_exact(16);
    // SSE2 is part of x86-64. Every unaligned load is confined to a full
    // 16-byte chunk. Accumulating one 64 KiB block cannot overflow a lane.
    let subtotal = unsafe {
        let zero = _mm_setzero_si128();
        let base = _mm_set1_epi8((low ^ 128) as i8);
        let span = _mm_set1_epi8(((high - low) ^ 128) as i8);
        let mut sums = zero;
        for part in &mut chunks {
            let v = _mm_loadu_si128(part.as_ptr().cast());
            let drop = _mm_cmpgt_epi8(_mm_sub_epi8(v, base), span);
            sums = _mm_add_epi64(sums, _mm_sad_epu8(_mm_andnot_si128(drop, v), zero));
        }
        _mm_cvtsi128_si64(sums) + _mm_cvtsi128_si64(_mm_srli_si128::<8>(sums))
    };
    let mut result = subtotal;
    for &x in chunks.remainder() {
        if x >= low && x <= high {
            result += x as i64;
        }
    }
    result
}

#[cfg(band_avx2)]
#[inline]
fn band(data: &[u8], low: u8, high: u8) -> i64 {
    let mut chunks = data.chunks_exact(32);
    let mut lanes = [0_i64; 4];
    // Compiled with +avx2 only on a host that supports it. Every load
    // consumes one full chunk and every lane fits even for a 64 KiB read.
    unsafe {
        let zero = _mm256_setzero_si256();
        let base = _mm256_set1_epi8((low ^ 128) as i8);
        let width = _mm256_set1_epi8(((high - low) ^ 128) as i8);
        let mut sums = zero;
        if low == 0 && high == 255 {
            for part in &mut chunks {
                let v = _mm256_loadu_si256(part.as_ptr().cast());
                sums = _mm256_add_epi64(sums, _mm256_sad_epu8(v, zero));
            }
        } else {
            for part in &mut chunks {
                let v = _mm256_loadu_si256(part.as_ptr().cast());
                let drop = _mm256_cmpgt_epi8(_mm256_sub_epi8(v, base), width);
                sums = _mm256_add_epi64(sums, _mm256_sad_epu8(_mm256_andnot_si256(drop, v), zero));
            }
        }
        _mm256_storeu_si256(lanes.as_mut_ptr().cast(), sums);
    }
    let mut result = lanes.iter().sum::<i64>();
    for &x in chunks.remainder() {
        if x >= low && x <= high {
            result += x as i64;
        }
    }
    result
}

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
        sum += band(&data[..n], low, high);
    }
    println!("{count}\t{sum}");
}
