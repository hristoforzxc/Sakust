// Fixed schema for these datasets. Borrow an unescaped value from the input,
// let serde_json skip unrelated fields and reuse both input and output slots.
use rayon::prelude::*;
use serde::Deserialize;
use std::borrow::Cow;
use std::env;
use std::io::{self, BufRead, BufReader, BufWriter, Write};

#[derive(Deserialize)]
struct Record<'a> {
    #[serde(borrow)]
    payload: Payload<'a>,
}

#[derive(Deserialize)]
struct Payload<'a> {
    #[serde(borrow)]
    value: Cow<'a, str>,
}

fn select(line: &str, out: &mut Vec<u8>) -> io::Result<()> {
    let record: Record<'_> = serde_json::from_str(line)?;
    out.clear();
    serde_json::to_writer(&mut *out, &record.payload.value)?;
    out.push(b'\n');
    Ok(())
}

fn main() -> io::Result<()> {
    let workers: usize = env::args().nth(1).unwrap().parse().unwrap();
    let mut input = BufReader::with_capacity(65536, io::stdin().lock());
    let mut output = BufWriter::with_capacity(65536, io::stdout().lock());
    if workers == 1 {
        let mut line = String::new();
        loop {
            line.clear();
            if input.read_line(&mut line)? == 0 {
                break;
            }
            let record: Record<'_> = serde_json::from_str(&line)?;
            serde_json::to_writer(&mut output, &record.payload.value)?;
            output.write_all(b"\n")?;
        }
    } else {
        rayon::ThreadPoolBuilder::new()
            .num_threads(workers)
            .build_global()
            .unwrap();
        let mut batch: Vec<(String, Vec<u8>)> = vec![Default::default(); 512];
        loop {
            let mut n = 0;
            for (line, _) in &mut batch {
                line.clear();
                if input.read_line(line)? == 0 {
                    break;
                }
                n += 1;
            }
            if n == 0 {
                break;
            }
            batch[..n]
                .par_iter_mut()
                .try_for_each(|(line, out)| select(line, out))?;
            for (_, row) in &batch[..n] {
                output.write_all(row)?;
            }
        }
    }
    output.flush()
}
