use rayon::prelude::*;
use serde_json::Value;
use std::env;
use std::io::{self, BufRead, BufWriter, Write};

fn select(line: &str) -> String {
    let doc: Value = serde_json::from_str(line).unwrap();
    serde_json::to_string(doc.pointer("/payload/value").unwrap()).unwrap()
}

fn main() -> io::Result<()> {
    let count: usize = env::args().nth(1).unwrap().parse().unwrap();
    if count > 1 {
        rayon::ThreadPoolBuilder::new().num_threads(count).build_global().unwrap();
    }
    let input = io::stdin();
    let mut lines = input.lock().lines();
    let mut out = BufWriter::new(io::stdout().lock());
    loop {
        let batch: Vec<_> = lines.by_ref().take(512).collect::<io::Result<_>>()?;
        if batch.is_empty() { break; }
        if count == 1 {
            for line in batch { writeln!(out, "{}", select(&line))?; }
        } else {
            let results: Vec<_> = batch.par_iter().map(|line| select(line)).collect();
            for result in results { writeln!(out, "{result}")?; }
        }
    }
    out.flush()
}
