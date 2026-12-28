//! One source for release rustc and Rattle's Rust dialect.
use std::env;
use std::fs::File;
use std::io::{self, Read, Write};
use std::process::exit;
use std::str;

fn numbered(text: &str) -> String {
    let mut output = String::with_capacity(text.len() + text.len() / 4 + 32);
    let mut digits = [b'0'; 12];
    let mut pos = digits.len() - 1;
    let data = text.as_bytes();
    let mut start = 0;
    while start < data.len() {
        let mut end = start;
        while end < data.len() && data[end] != b'\r' && data[end] != b'\n' {
            end += 1;
        }
        output.push_str(str::from_utf8(&digits[pos..]).unwrap());
        output.push('\t');
        output.push_str(&text[start..end]);
        output.push('\n');
        let mut p = digits.len() - 1;
        while digits[p] == b'9' {
            digits[p] = b'0';
            p -= 1;
        }
        digits[p] += 1;
        if p < pos {
            pos = p;
        }
        start = end;
        if start < data.len() {
            start += 1;
            if data[end] == b'\r' && start < data.len() && data[start] == b'\n' {
                start += 1;
            }
        }
    }
    output
}

fn reversed(text: &str) -> String {
    let mut output = String::with_capacity(text.len() + text.len() / 8 + 16);
    let data = text.as_bytes();
    let mut pos = data.len();
    while pos > 0 {
        if data[pos - 1] == b'\n' {
            pos -= 1;
            if pos > 0 && data[pos - 1] == b'\r' {
                pos -= 1;
            }
        } else if data[pos - 1] == b'\r' {
            pos -= 1;
        }
        let end = pos;
        while pos > 0 && data[pos - 1] != b'\n' && data[pos - 1] != b'\r' {
            pos -= 1;
        }
        output.push_str("> ");
        output.push_str(&text[pos..end]);
        output.push('\n');
    }
    output
}

fn framed(data: &[u8]) -> Vec<u8> {
    let mut output = Vec::with_capacity(data.len() + 2 * ((data.len() + 31) / 32));
    for record in data.chunks(32) {
        output.push(record.len() as u8);
        output.push(0);
        output.extend_from_slice(record);
    }
    output
}

fn main() {
    let mut args = env::args().skip(1);
    let path = match args.next() {
        Some(x) => x,
        None => exit(2),
    };
    let mode = match args.next() {
        Some(x) => x,
        None => exit(2),
    };
    let size = match args.next() {
        Some(x) => match x.parse::<usize>() {
            Ok(n) if n <= 16777216 => n,
            _ => exit(2),
        },
        None => exit(2),
    };
    if args.next().is_some() || (mode != "numbered" && mode != "reverse" && mode != "frames") {
        exit(2);
    }
    let mut file = match File::open(path) {
        Ok(f) => f,
        Err(_) => exit(1),
    };
    let mut input = Vec::with_capacity(size + 1);
    if file.read_to_end(&mut input).is_err() || input.len() != size {
        exit(1);
    }
    drop(file);
    let mut stdout = io::stdout().lock();
    if mode == "frames" {
        let output = framed(&input);
        stdout.write_all(&output).unwrap();
    } else {
        let text = match str::from_utf8(&input) {
            Ok(s) if !input.contains(&0) => s,
            _ => exit(1),
        };
        let output = if mode == "numbered" { numbered(text) } else { reversed(text) };
        stdout.write_all(output.as_bytes()).unwrap();
    }
    stdout.flush().unwrap();
}
