use std::collections::HashMap;
use std::io::{self, Write};

fn main() -> io::Result<()> {
    let text = std::fs::read_to_string(std::env::args_os().nth(1).unwrap())?;
    assert!(!text.contains('\0'));
    let mut counts = HashMap::new();
    let mut keys = Vec::new();
    // split_ascii_whitespace excludes vertical tab, which Sakust treats as space.
    for word in text.split(|c: char| c == ' ' || ('\t'..='\r').contains(&c)) {
        if word.is_empty() { continue; }
        *counts.entry(word).or_insert_with(|| {
            keys.push(word);
            0_i64
        }) += 1;
    }
    let mut out = io::BufWriter::new(io::stdout().lock());
    for word in keys { writeln!(out, "{}\t{}", word, counts[word])?; }
    out.flush()
}
