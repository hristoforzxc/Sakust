//! Shared source for rustc and Rattle. One reusable buffer per connection.
use std::env;
use std::io::{self, Read, Write};
use std::net::{TcpListener, TcpStream};
use std::process::exit;
use std::thread;

fn serve(mut stream: TcpStream) -> usize {
    stream.set_nodelay(true).unwrap();
    let mut buf = vec![0_u8; 65536];
    let mut used = 0;
    let mut count = 0;
    loop {
        let n = stream.read(&mut buf[used..]).unwrap();
        if n == 0 {
            if used != 0 { exit(1); }
            return count;
        }
        used += n;
        let mut at = 0;
        let mut needed = 4;
        while used - at >= 4 {
            let size = u32::from_be_bytes([buf[at], buf[at + 1], buf[at + 2], buf[at + 3]]) as usize;
            if size < 9 || size > 1048576 { exit(1); }
            needed = size + 4;
            if used - at < needed { break; }
            if buf[at + 4] != 1 { exit(1); }
            buf[at + 4] = 0;
            at += needed;
            count += 1;
        }
        if at != 0 {
            stream.write_all(&buf[..at]).unwrap();
            if used > at { buf.copy_within(at..used, 0); }
            used -= at;
        }
        if needed > buf.len() { buf.resize(needed, 0); }
    }
}

fn main() {
    let mut args = env::args().skip(1);
    let clients = match args.next() {
        Some(arg) => arg.parse::<usize>().unwrap_or(0),
        None => 0,
    };
    if clients == 0 || clients > 64 || args.next().is_some() { exit(2); }
    let listener = TcpListener::bind("127.0.0.1:0").unwrap();
    println!("{}", listener.local_addr().unwrap().port());
    io::stdout().flush().unwrap();
    let mut workers = Vec::new();
    let mut count = 0;
    for _ in 1..clients {
        let (stream, _) = listener.accept().unwrap();
        workers.push(thread::spawn(move || serve(stream)));
    }
    let (stream, _) = listener.accept().unwrap();
    count += serve(stream);
    for worker in workers { count += worker.join().unwrap(); }
    println!("{}", count);
}
