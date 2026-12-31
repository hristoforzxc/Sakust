// The FFI is restricted to the Linux x86-64 ABI checked by the driver.
extern "C" {
    fn epoll_create1(flags: i32) -> i32;
    fn epoll_ctl(epfd: i32, op: i32, fd: i32, event: *mut u8) -> i32;
    fn epoll_wait(epfd: i32, events: *mut u8, maxevents: i32, timeout: i32) -> i32;
    fn close(fd: i32) -> i32;
}
fn create_set() -> i32 { unsafe { epoll_create1(0x80000) } }
fn update_set(epfd: i32, fd: i32, add: bool, event: &mut [u8; 12]) -> i32 {
    // SAFETY: event is one initialized Linux x86-64 epoll_event.
    unsafe { epoll_ctl(epfd, if add { 1 } else { 3 }, fd, event.as_mut_ptr()) }
}
fn wait_set(epfd: i32, events: &mut [u8; 3072]) -> i32 {
    loop {
        // SAFETY: the writable array holds 256 packed events.
        let n = unsafe { epoll_wait(epfd, events.as_mut_ptr(), 256, 30000) };
        if n >= 0 || io::Error::last_os_error().kind() != ErrorKind::Interrupted { return n; }
    }
}
fn close_set(fd: i32) { unsafe { close(fd); } }
