pub use std::*;

pub mod fs {
    use std::ffi::OsString;
    use std::io::{self, BufRead, Error, ErrorKind, Read, Write};
    use std::path::{Path, PathBuf};
    use std::sync::Mutex;

    static CHANNEL: Mutex<()> = Mutex::new(());

    fn relative_name(path: &Path) -> io::Result<String> {
        #[cfg(windows)]
        let root = std::env::temp_dir();
        #[cfg(not(windows))]
        let root = std::env::var_os("TITAN_TEMP").ok_or(ErrorKind::Unsupported)?;
        let relative = path
            .strip_prefix(root)
            .map_err(|_| ErrorKind::PermissionDenied)?
            .to_str()
            .ok_or(ErrorKind::InvalidInput)?
            .replace('\\', "/");
        if relative.len() > 500 || relative.bytes().any(|c| c.is_ascii_control()) {
            return Err(ErrorKind::InvalidInput.into());
        }
        Ok(relative)
    }

    fn call(op: &str, path: &Path, data: &[u8]) -> io::Result<Vec<u8>> {
        let relative = relative_name(path)?;
        if data.len() > 1048576 {
            return Err(ErrorKind::InvalidInput.into());
        }
        let _guard = CHANNEL.lock().map_err(|_| ErrorKind::BrokenPipe)?;
        let mut send = io::stderr().lock();
        let mut recv = io::stdin().lock();
        writeln!(send, "TS1 {op} {} {relative}", data.len())?;
        send.write_all(data)?;
        send.flush()?;
        let mut header = String::new();
        recv.read_line(&mut header)?;
        let size = match header.trim() {
            "quota" => return Err(ErrorKind::StorageFull.into()),
            "missing" => return Err(ErrorKind::NotFound.into()),
            "denied" => return Err(ErrorKind::PermissionDenied.into()),
            s => s.parse::<usize>().map_err(|_| ErrorKind::InvalidData)?,
        };
        if size > 1048576 {
            return Err(ErrorKind::InvalidData.into());
        }
        let mut bytes = vec![0; size];
        recv.read_exact(&mut bytes)?;
        Ok(bytes)
    }

    pub fn create_dir_all(path: impl AsRef<Path>) -> io::Result<()> {
        call("mkdir", path.as_ref(), &[]).map(drop)
    }

    pub fn write(path: impl AsRef<Path>, data: impl AsRef<[u8]>) -> io::Result<()> {
        call("write", path.as_ref(), data.as_ref()).map(drop)
    }

    pub fn read(path: impl AsRef<Path>) -> io::Result<Vec<u8>> {
        call("read", path.as_ref(), &[])
    }

    pub fn read_to_string(path: impl AsRef<Path>) -> io::Result<String> {
        String::from_utf8(read(path)?).map_err(|e| Error::new(ErrorKind::InvalidData, e))
    }

    pub fn rename(from: impl AsRef<Path>, to: impl AsRef<Path>) -> io::Result<()> {
        let destination = relative_name(to.as_ref())?;
        call("rename", from.as_ref(), destination.as_bytes()).map(drop)
    }

    pub fn remove_file(path: impl AsRef<Path>) -> io::Result<()> {
        call("unlink", path.as_ref(), &[]).map(drop)
    }

    pub fn remove_dir_all(path: impl AsRef<Path>) -> io::Result<()> {
        call("remove", path.as_ref(), &[]).map(drop)
    }

    pub struct DirEntry(PathBuf, bool);
    pub struct FileType(bool);

    impl FileType {
        pub fn is_dir(&self) -> bool {
            self.0
        }

        pub fn is_file(&self) -> bool {
            !self.0
        }
    }

    impl DirEntry {
        pub fn path(&self) -> PathBuf {
            self.0.clone()
        }

        pub fn file_name(&self) -> OsString {
            self.0.file_name().unwrap_or_default().to_owned()
        }

        pub fn file_type(&self) -> io::Result<FileType> {
            Ok(FileType(self.1))
        }
    }

    pub fn read_dir(
        path: impl AsRef<Path>,
    ) -> io::Result<std::vec::IntoIter<io::Result<DirEntry>>> {
        let path = path.as_ref();
        let listing = call("list", path, &[])?;
        let text = std::str::from_utf8(&listing).map_err(|_| ErrorKind::InvalidData)?;
        let mut entries = Vec::new();
        for line in text.lines() {
            entries.push(Ok(DirEntry(path.join(&line[1..]), line.starts_with('d'))));
        }
        Ok(entries.into_iter())
    }
}
