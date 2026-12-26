//! Shared source for rustc and Rattle's Rust dialect. Records can straddle reads.
use std::env;
use std::fs::File;
use std::io::Read;

#[derive(Clone, Copy)]
struct Chat {
    sequence: u32,
    unread: u32,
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
    let empty = Chat { sequence: 0, unread: 0 };
    let mut chats = vec![empty; count];
    let (mut received, mut processed, mut traffic) = (0_i64, 0_i64, 0_i64);
    let mut replay = false;
    let mut block = vec![0_u8; 65536];
    let mut carry = 0;
    loop {
        let n = file.read(&mut block[carry..]).unwrap();
        if n == 0 {
            assert!(carry == 0);
            break;
        }
        let end = carry + n;
        let before = received;
        let mut cursor = 0;
        while cursor + 16 <= end {
            let data = &block[cursor..cursor + 16];
            let chat = field(data, 0) as usize;
            let seq = field(data, 4) as u32;
            let kind = field(data, 8);
            let bytes = field(data, 12);
            cursor += 16;
            let maximum = if kind == 2 { 0 } else { 16777216 };
            assert!(chat < count && seq != 0 && kind <= 2 && bytes <= maximum);
            let row = &mut chats[chat];
            if replay {
                let fresh = seq > row.sequence;
                // Only a fresh sequence can add one. Compute in i64 before
                // selection, so even a duplicate at u32::MAX is valid.
                let pending = (if kind == 2 { 0 } else { row.unread as i64 }) + (kind == 0) as i64;
                received += fresh as i64;
                traffic += if fresh { bytes } else { 0 };
                row.sequence = if fresh { seq } else { row.sequence };
                row.unread = if fresh { pending as u32 } else { row.unread };
            } else if seq > row.sequence {
                received += 1;
                traffic += bytes;
                row.sequence = seq;
                row.unread = (if kind == 2 { 0 } else { row.unread }) + (kind == 0) as u32;
            }
        }
        let records = (cursor / 16) as i64;
        replay = records - (received - before) > records / 16;
        processed += records;
        carry = end - cursor;
        for i in 0..carry {
            block[i] = block[cursor + i];
        }
    }
    let skipped = processed - received;
    let (mut active, mut unread, mut watermark) = (0_i64, 0_i64, 0_i64);
    for (i, row) in chats.iter().enumerate() {
        if row.sequence > 0 {
            active += 1;
        }
        unread += row.unread as i64;
        watermark += row.sequence as i64 * (i as i64 + 1);
    }
    println!("{received}\t{skipped}\t{active}\t{unread}\t{traffic}\t{watermark}");
}
