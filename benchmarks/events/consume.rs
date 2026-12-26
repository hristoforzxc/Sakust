//! Shared source for rustc and Rattle's Rust dialect. Records can straddle reads.
use std::env;
use std::fs::File;
use std::io::Read;

#[derive(Clone, Copy)]
struct Chat {
    sequence: i64,
    unread: i64,
    bytes: i64,
}

#[inline]
fn field(data: &[u8], start: usize) -> i64 {
    u32::from_le_bytes([data[start], data[start + 1], data[start + 2], data[start + 3]]) as i64
}

fn main() {
    let mut args = env::args().skip(1);
    let mut file = File::open(args.next().unwrap()).unwrap();
    let count: usize = args.next().unwrap().parse().unwrap();
    assert!(count > 0 && count <= 32768 && args.next().is_none());
    let empty = Chat { sequence: 0, unread: 0, bytes: 0 };
    let mut chats = vec![empty; count];
    let (mut received, mut skipped) = (0_i64, 0_i64);
    let mut block = vec![0_u8; 65536];
    let mut carry = 0;
    loop {
        let n = file.read(&mut block[carry..]).unwrap();
        if n == 0 {
            assert!(carry == 0);
            break;
        }
        let end = carry + n;
        let mut cursor = 0;
        while cursor + 16 <= end {
            let data = &block[cursor..cursor + 16];
            let chat = field(data, 0) as usize;
            let seq = field(data, 4);
            let kind = field(data, 8);
            let bytes = field(data, 12);
            cursor += 16;
            assert!(chat < count && seq != 0 && kind <= 2 && bytes <= 16777216 && (kind != 2 || bytes == 0));
            let row = &mut chats[chat];
            if seq <= row.sequence {
                skipped += 1;
                continue;
            }
            received += 1;
            row.sequence = seq;
            row.bytes += bytes;
            if kind == 0 {
                row.unread += 1;
            } else if kind == 2 {
                row.unread = 0;
            }
        }
        carry = end - cursor;
        for i in 0..carry {
            block[i] = block[cursor + i];
        }
    }
    let (mut active, mut unread, mut traffic, mut watermark) = (0_i64, 0_i64, 0_i64, 0_i64);
    for (i, row) in chats.iter().enumerate() {
        if row.sequence > 0 {
            active += 1;
        }
        unread += row.unread;
        traffic += row.bytes;
        watermark += row.sequence * (i as i64 + 1);
    }
    println!("{received}\t{skipped}\t{active}\t{unread}\t{traffic}\t{watermark}");
}
