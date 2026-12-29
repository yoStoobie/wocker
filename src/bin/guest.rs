#[cfg(windows)]
fn main() {
    let mut args = std::env::args_os().skip(1);
    let input = args.next().filter(|_| args.next().is_none());
    if input.is_none_or(|input| {
        wocker::guest::windows::connect_guest(std::path::Path::new(&input)).is_err()
    }) {
        eprintln!("Guest bootstrap failed");
        std::process::exit(1);
    }
}

#[cfg(not(windows))]
fn main() {
    eprintln!("The guest agent requires Windows Hyper-V sockets");
    std::process::exit(1);
}
