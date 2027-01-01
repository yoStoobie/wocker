use std::{env, fs, net::TcpStream, process::Command, time::Duration};

fn main() {
    if env::args().len() > 1 {
        return;
    }
    #[cfg(target_os = "linux")]
    {
        unsafe extern "C" {
            fn geteuid() -> u32;
        }
        if unsafe { geteuid() } == 0 {
            std::process::exit(15);
        }
    }
    #[cfg(windows)]
    {
        use std::ffi::c_void;
        #[link(name = "advapi32")]
        unsafe extern "system" {
            fn GetTokenInformation(
                token: *mut c_void,
                class: u32,
                info: *mut u32,
                size: u32,
                written: *mut u32,
            ) -> i32;
        }
        let mut length = 0;
        for (class, expected) in [(29, 1), (20, 0)] {
            let mut value = 0;
            if unsafe {
                GetTokenInformation(-4isize as *mut c_void, class, &mut value, 4, &mut length)
            } == 0
                || value != expected
            {
                std::process::exit(16);
            }
        }
    }
    if env::var_os("TITAN_CANARY").is_some()
        || env::var_os("DISPLAY").is_some()
        || env::var_os("HOME").is_some()
        || env::var_os("USERPROFILE").is_some()
    {
        std::process::exit(10);
    }
    if fs::read("../sibling/private").is_ok() || fs::write("../sibling/write", b"bad").is_ok() {
        std::process::exit(11);
    }
    #[cfg(target_os = "linux")]
    if std::net::TcpListener::bind(("127.0.0.1", 0)).is_ok() {
        std::process::exit(12);
    }
    #[cfg(target_os = "linux")]
    std::thread::spawn(|| {
        assert!(std::net::TcpListener::bind(("127.0.0.1", 0)).is_err());
        assert!(fs::read("/proc/1/status").is_err());
        assert!(Command::new("/proc/self/exe").arg("child").spawn().is_err());
    })
    .join()
    .unwrap();
    let state = env::var("TITAN_STATE").unwrap_or_default();
    if let Some((_, port)) = state.split_once(':') {
        if TcpStream::connect_timeout(
            &([127, 0, 0, 1], port.parse::<u16>().unwrap()).into(),
            Duration::from_secs(2),
        )
        .is_ok()
        {
            std::process::exit(17);
        }
    }
    if Command::new(env::current_exe().unwrap_or_else(|_| "missing".into()))
        .arg("child")
        .spawn()
        .is_ok()
    {
        std::process::exit(13);
    }
    #[cfg(target_os = "linux")]
    if fs::read("/proc/1/status").is_ok()
        || std::os::unix::net::UnixStream::connect("/tmp/.X11-unix/X0").is_ok()
    {
        std::process::exit(14);
    }
    let mut value = state
        .split(':')
        .next()
        .unwrap()
        .parse::<usize>()
        .unwrap_or_default();
    let mut too_large = Vec::<u8>::new();
    if too_large.try_reserve_exact(224 * 1024 * 1024).is_ok() {
        std::process::exit(18);
    }
    let size = if cfg!(heavy) { 64 } else { 8 };
    let mut buffer = vec![0u8; size * 1024 * 1024];
    for index in (0..buffer.len()).step_by(4096) {
        buffer[index] = std::hint::black_box(7);
    }
    value += usize::from(std::hint::black_box(buffer[0]) == 7);
    if cfg!(fail_case) {
        std::process::exit(19);
    }
    print!("{value}");
}
