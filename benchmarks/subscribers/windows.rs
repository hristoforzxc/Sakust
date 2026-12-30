use std::os::windows::io::{AsRawSocket, RawSocket};
fn listener_id(s: &TcpListener) -> RawSocket { s.as_raw_socket() }
fn stream_id(s: &TcpStream) -> RawSocket { s.as_raw_socket() }

#[repr(C)]
struct PollFd {
    fd: RawSocket,
    events: i16,
    revents: i16,
}
#[link(name = "ws2_32")]
extern "system" {
    fn WSAPoll(items: *mut PollFd, count: u32, timeout: i32) -> i32;
}
struct Selector {
    items: Vec<PollFd>,
    keys: Vec<usize>,
    slots: Vec<usize>,
}
impl Selector {
    fn new() -> Selector {
        Selector { items: Vec::new(), keys: Vec::new(), slots: Vec::new() }
    }
    fn watch(&mut self, key: usize, fd: RawSocket, writing: bool, add: bool) {
        let entry = PollFd { fd, events: if writing { 0x10 } else { 0x100 }, revents: 0 };
        if add {
            assert_eq!(key, self.slots.len());
            self.slots.push(self.items.len());
            self.keys.push(key);
            self.items.push(entry);
        } else {
            self.items[self.slots[key]] = entry;
        }
    }
    fn remove(&mut self, key: usize) {
        let slot = self.slots[key];
        self.items.swap_remove(slot);
        self.keys.swap_remove(slot);
        if slot < self.keys.len() { self.slots[self.keys[slot]] = slot; }
    }
    fn wait(&mut self, ready: &mut Vec<usize>) {
        // SAFETY: the vector owns count consecutive WSAPOLLFD values. It
        // cannot move until the synchronous call returns.
        let n = unsafe { WSAPoll(self.items.as_mut_ptr(), self.items.len() as u32, 30000) };
        if n <= 0 { exit(1); }
        for (i, item) in self.items.iter().enumerate() {
            if item.revents != 0 { ready.push(self.keys[i]); }
        }
    }
    fn close(&mut self) {}
}
