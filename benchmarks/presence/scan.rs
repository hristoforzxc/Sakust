//! Same event stream as presence.sak. Keep the arrival index in the map
//! and sort only the remaining sessions when a snapshot is requested.
use std::collections::HashMap;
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
    if args.next().is_some() { exit(2); }
    let mut file = match File::open(path) {
        Ok(file) => file,
        Err(_) => exit(1),
    };
    let mut sessions: HashMap<u32, (u32, u64)> = HashMap::with_capacity(16384);
    let (mut seen, mut removed, mut resets) = (0_u32, 0_u32, 0_u32);
    let mut buf = [0_u8; 65536];
    loop {
        let n = match file.read(&mut buf) {
            Ok(n) => n,
            Err(_) => exit(1),
        };
        if n == 0 { break; }
        if n % 8 != 0 || n / 8 > (u32::MAX - seen) as usize { exit(1); }
        for row in buf[..n].chunks_exact(8) {
            let id = u32::from_le_bytes([row[0], row[1], row[2], row[3]]);
            let amount = u32::from_le_bytes([row[4], row[5], row[6], row[7]]);
            if amount == 0 {
                if sessions.remove(&id).is_some() { removed += 1; }
            } else if amount <= 1048576 {
                let entry = sessions.entry(id).or_insert((seen, 0));
                entry.1 += amount as u64;
                if sessions.len() > 16384 { exit(1); }
            } else if id == 0 && amount == u32::MAX {
                sessions.clear();
                resets += 1;
            } else { exit(1); }
            seen += 1;
        }
    }
    let mut rows = Vec::with_capacity(sessions.len());
    for (id, (at, total)) in sessions { rows.push((at, id, total)); }
    rows.sort_unstable();
    let mut result = Vec::with_capacity(16 + rows.len() * 12);
    result.extend_from_slice(&seen.to_le_bytes());
    result.extend_from_slice(&removed.to_le_bytes());
    result.extend_from_slice(&resets.to_le_bytes());
    result.extend_from_slice(&(rows.len() as u32).to_le_bytes());
    for (_, id, total) in rows {
        result.extend_from_slice(&id.to_le_bytes());
        result.extend_from_slice(&total.to_le_bytes());
    }
    let mut out = io::stdout().lock();
    out.write_all(&result).unwrap();
    out.flush().unwrap();
}
