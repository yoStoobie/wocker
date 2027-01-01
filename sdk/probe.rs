use std::{env, fs, io, path::PathBuf};

fn main() -> io::Result<()> {
    let root = env::temp_dir();
    #[cfg(windows)]
    if ["TMP", "TEMP"]
        .iter()
        .any(|key| env::var_os(key).map(PathBuf::from).as_ref() != Some(&root))
    {
        return Err(io::ErrorKind::PermissionDenied.into());
    }
    #[cfg(not(windows))]
    if root != PathBuf::from(env::var_os("TITAN_TEMP").ok_or(io::ErrorKind::NotFound)?) {
        return Err(io::ErrorKind::PermissionDenied.into());
    }
    let dir = root.join("probe");
    let file = dir.join("roundtrip");
    fs::create_dir_all(&dir)?;
    let staged = dir.join("pending");
    fs::write(&file, b"previous")?;
    fs::write(&staged, b"titan")?;
    fs::rename(staged, &file)?;
    if fs::read(&file)? != b"titan" {
        return Err(io::ErrorKind::InvalidData.into());
    }
    fs::remove_file(file)?;
    fs::remove_dir_all(dir)
}
