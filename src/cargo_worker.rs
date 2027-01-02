use std::io::{self, BufRead, BufReader};
use std::path::Path;
use std::process::{Command, Stdio};

fn summary(line: &str) -> Option<usize> {
    let (count, _) = line
        .strip_prefix("test result: ok. ")?
        .split_once(" passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in ")?;
    count.parse().ok()
}

pub fn run(cargo: &Path, rustc: &Path, target: &Path) -> io::Result<i32> {
    if !cargo.is_absolute() || !rustc.is_absolute() || !target.is_absolute() {
        return Err(io::ErrorKind::InvalidInput.into());
    }
    let mut child = Command::new(cargo)
        .args([
            "test",
            "--locked",
            "--offline",
            "--all-targets",
            "-j",
            "4",
            "--target-dir",
        ])
        .arg(target)
        .args(["--", "--test-threads=4"])
        .env("RUSTC", rustc)
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .spawn()?;
    let mut passed = 0;
    let mut observed = 0;
    let mut valid = true;
    let stream = BufReader::new(child.stdout.take().unwrap());
    for line in stream.lines() {
        let Ok(line) = line else {
            valid = false;
            let _ = child.kill();
            break;
        };
        if line.starts_with("test result:") {
            valid &= summary(&line) == Some(observed);
            passed += observed;
            observed = 0;
        } else if line.starts_with("test ") && line.ends_with(" ... ok") {
            observed += 1;
        }
        println!("{line}");
    }
    let status = child.wait()?;
    Ok(if !status.success() {
        status.code().unwrap_or(1)
    } else if !valid || passed == 0 || observed != 0 {
        125
    } else {
        0
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn reject_incomplete_summaries() {
        let good = "test result: ok. 2 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 0.01s";
        assert_eq!(summary(good), Some(2));
        for bad in ["1 ignored", "1 failed", "1 filtered out"] {
            assert_eq!(
                summary(&good.replace(&bad.replacen('1', "0", 1), bad)),
                None
            );
        }
        assert_eq!(summary("test result: ok. 2 passed"), None);
    }
}
