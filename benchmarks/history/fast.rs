//! A reusable searcher and zero-copy records within a buffered read.
use memchr::{memchr, memmem::Finder};
use std::env;
use std::fs::File;
use std::io::{BufRead, BufReader};
use std::str;

const MAX: usize = 1_048_576;

#[derive(Default)]
struct Summary {
    rows: i64,
    unread: i64,
    hits: i64,
    unread_hits: i64,
    last_chat: i64,
    last_id: i64,
    last_text: String,
}

impl Summary {
    #[inline]
    fn record(&mut self, bytes: &[u8], finder: &Finder<'_>) {
        assert!(bytes.len() <= MAX && memchr(0, bytes).is_none());
        let text = str::from_utf8(bytes).unwrap();
        let a = memchr(b'\t', bytes).unwrap();
        let b = a + 1 + memchr(b'\t', &bytes[a + 1..]).unwrap();
        let chat: i64 = text[..a].parse().unwrap();
        let id: i64 = text[a + 1..b].parse().unwrap();
        let flag = i64::from(bytes[b + 1]) - i64::from(b'0');
        assert!(chat > 0 && id > 0 && (0..=1).contains(&flag) && bytes[b + 2] == b'\t');
        let body = &text[b + 3..];
        self.rows += 1;
        self.unread += flag;
        if finder.find(body.as_bytes()).is_some() {
            self.hits += 1;
            self.unread_hits += flag;
            self.last_chat = chat;
            self.last_id = id;
            self.last_text.clear();
            self.last_text.push_str(body);
        }
    }
}

fn main() {
    let mut args = env::args().skip(1);
    let path = args.next().expect("missing history");
    let query = args.next().expect("missing query");
    assert!(args.next().is_none());
    let finder = Finder::new(&query);
    let mut file = BufReader::with_capacity(65536, File::open(path).unwrap());
    let mut saved = Vec::new();
    let mut total = Summary::default();
    loop {
        let buf = file.fill_buf().unwrap();
        if buf.is_empty() {
            if !saved.is_empty() {
                total.record(&saved, &finder);
            }
            break;
        }
        let mut start = 0;
        for end in memchr::memchr_iter(b'\n', buf) {
            let part = &buf[start..end];
            let line = if saved.is_empty() {
                part
            } else {
                saved.extend_from_slice(part);
                &saved
            };
            total.record(line.strip_suffix(b"\r").unwrap_or(line), &finder);
            saved.clear();
            start = end + 1;
        }
        saved.extend_from_slice(&buf[start..]);
        assert!(saved.len() <= MAX + 1);
        let used = buf.len();
        file.consume(used);
    }
    println!("{}\t{}\t{}\t{}", total.rows, total.unread, total.hits, total.unread_hits);
    if total.hits > 0 {
        println!("{}\t{}\t{}", total.last_chat, total.last_id, total.last_text);
    }
}
