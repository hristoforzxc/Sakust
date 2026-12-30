// Linux x86-64 uses a packed 12-byte epoll_event. Keep the byte layout
// identical in rustc and Rattle without taking unaligned references.
use std::os::fd::AsRawFd;
fn listener_id(s: &TcpListener) -> i32 { s.as_raw_fd() }
fn stream_id(s: &TcpStream) -> i32 { s.as_raw_fd() }

struct Selector {
    fd: i32,
    events: [u8; 3072],
}
impl Selector {
    fn new() -> Selector {
        let fd = create_set();
        if fd < 0 { exit(1); }
        Selector { fd, events: [0; 3072] }
    }
    fn watch(&mut self, key: usize, fd: i32, writing: bool, add: bool) {
        let mut event = [0_u8; 12];
        event[0] = if writing { 4 } else { 1 };
        event[4..8].copy_from_slice(&(key as u32).to_le_bytes());
        if update_set(self.fd, fd, add, &mut event) != 0 { exit(1); }
    }
    // Closing the only descriptor automatically removes it from epoll.
    fn remove(&mut self, _key: usize) {}
    fn wait(&mut self, ready: &mut Vec<usize>) {
        let n = wait_set(self.fd, &mut self.events);
        if n <= 0 { exit(1); }
        for i in 0..n as usize {
            let pos = i * 12 + 4;
            let bytes = &self.events;
            let key = u32::from_le_bytes([bytes[pos], bytes[pos+1], bytes[pos+2], bytes[pos+3]]);
            ready.push(key as usize);
        }
    }
    fn close(&mut self) { close_set(self.fd); }
}
