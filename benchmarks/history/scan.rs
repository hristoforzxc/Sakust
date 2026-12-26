//! Same four TSV fields and UTF-8 substring query as examples/history_scan.sak.
use std::env;
use std::fs::File;
use std::io::{BufRead, BufReader, Read};

const MAX: usize = 1_048_576;

fn main() {
    let mut args = env::args().skip(1);
    let path = args.next().expect("missing history");
    let query = args.next().expect("missing query");
    assert!(args.next().is_none());
    let mut file = BufReader::with_capacity(65536, File::open(path).unwrap());
    let (mut rows, mut unread, mut hits, mut unread_hits) = (0_i64, 0_i64, 0_i64, 0_i64);
    let (mut last_chat, mut last_id, mut last_text) = (0_i64, 0_i64, String::new());
    let mut line = String::new();
    loop {
        line.clear();
        if file.by_ref().take((MAX + 2) as u64).read_line(&mut line).unwrap() == 0 {
            break;
        }
        if line.ends_with('\n') {
            line.pop();
            if line.ends_with('\r') {
                line.pop();
            }
        }
        assert!(line.len() <= MAX && !line.as_bytes().contains(&0));
        rows += 1;
        let mut columns = line.splitn(4, '\t');
        let chat: i64 = columns.next().unwrap().parse().unwrap();
        let id: i64 = columns.next().unwrap().parse().unwrap();
        assert!(chat > 0 && id > 0);
        let flag = match columns.next().unwrap() {
            "0" => 0_i64,
            "1" => 1_i64,
            _ => panic!("invalid unread flag"),
        };
        let body = columns.next().unwrap();
        unread += flag;
        if body.contains(query.as_str()) {
            hits += 1;
            unread_hits += flag;
            last_chat = chat;
            last_id = id;
            last_text.clear();
            last_text.push_str(body);
        }
    }
    println!("{rows}\t{unread}\t{hits}\t{unread_hits}");
    if hits > 0 {
        println!("{last_chat}\t{last_id}\t{last_text}");
    }
}
