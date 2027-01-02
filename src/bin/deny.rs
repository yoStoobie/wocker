use std::env;
use std::process::{Command, ExitCode};

fn main() -> ExitCode {
    let args: Vec<_> = env::args_os().skip(1).collect();
    if args != ["deny", "--locked", "check"] && args != ["deny", "--version"] {
        return ExitCode::from(2);
    }
    let Ok(path) = env::current_exe() else {
        return ExitCode::FAILURE;
    };
    let binary = path.with_file_name(format!("approved-deny{}", env::consts::EXE_SUFFIX));
    match Command::new(binary)
        .arg("--offline")
        .args(&args[1..])
        .status()
    {
        Ok(status) => ExitCode::from(
            status
                .code()
                .and_then(|n| u8::try_from(n).ok())
                .unwrap_or(1),
        ),
        Err(_) => ExitCode::FAILURE,
    }
}
