// The driver appends the host's readiness adapter to this source. Rust and
// Rattle share this event loop, including partial reads and blocked sends.
use std::env;
use std::io::{self, Read, Write, ErrorKind};
use std::net::{TcpListener, TcpStream};
use std::process::exit;

struct Client {
    stream: TcpStream,
    record: [u8; 68],
    received: usize,
    written: usize,
}

fn retry(err: io::Error) -> bool {
    err.kind() == ErrorKind::WouldBlock || err.kind() == ErrorKind::Interrupted
}

fn main() {
    let mut args = env::args().skip(1);
    let limit = match args.next() {
        Some(n) => n.parse::<usize>().unwrap_or(0),
        None => 0,
    };
    if limit == 0 || limit > 8192 || args.next().is_some() { exit(2); }
    let host = TcpListener::bind("127.0.0.1:0").unwrap();
    host.set_nonblocking(true).unwrap();
    let mut sel = Selector::new();
    sel.watch(0, listener_id(&host), false, true);
    println!("{}", host.local_addr().unwrap().port());
    io::stdout().flush().unwrap();
    let mut clients: Vec<Option<Client>> = Vec::with_capacity(limit);
    let mut ready = Vec::with_capacity(256);
    let mut closed = 0;
    let mut total = 0_usize;
    while closed < limit {
        ready.clear();
        sel.wait(&mut ready);
        for &key in &ready {
            if key == 0 {
                let stream = match host.accept() {
                    Ok((s, _)) => s,
                    Err(e) => { if retry(e) { continue; } exit(1); }
                };
                if clients.len() >= limit { exit(1); }
                stream.set_nonblocking(true).unwrap();
                stream.set_nodelay(true).unwrap();
                sel.watch(clients.len() + 1, stream_id(&stream), false, true);
                clients.push(Some(Client { stream, record: [0; 68], received: 0, written: 0 }));
                continue;
            }
            let p = clients[key - 1].as_mut().unwrap();
            let resume = p.received == 68;
            if !resume {
                match p.stream.read(&mut p.record[p.received..]) {
                    Ok(0) => {
                        if p.received != 0 { exit(1); }
                        sel.remove(key);
                        clients[key - 1] = None;
                        closed += 1;
                        continue;
                    }
                    Ok(n) => p.received += n,
                    Err(e) => { if retry(e) { continue; } exit(1); }
                }
                if p.received < 68 { continue; }
                let data = &mut p.record;
                if u32::from_be_bytes([data[0], data[1], data[2], data[3]]) != 64 || data[4] != 1 {
                    exit(1);
                }
                data[4] = 0;
            }
            while p.written < 68 {
                match p.stream.write(&p.record[p.written..]) {
                    Ok(0) => exit(1),
                    Ok(n) => p.written += n,
                    Err(e) => { if retry(e) { break; } exit(1); }
                }
            }
            if p.written < 68 {
                if !resume { sel.watch(key, stream_id(&p.stream), true, false); }
                continue;
            }
            if resume { sel.watch(key, stream_id(&p.stream), false, false); }
            p.received = 0;
            p.written = 0;
            total += 1;
        }
    }
    sel.close();
    println!("{}", total);
}
