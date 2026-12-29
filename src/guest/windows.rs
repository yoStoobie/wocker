use super::{
    Ack, Bootstrap, Handshake, MAX_FRAME, Tools, accept_report, child_id, read_frame, write_frame,
};
use std::io::{self, Read, Write};
use std::path::Path;
use std::ptr::null_mut;
use std::time::{Duration, Instant};
use windows_sys::Win32::Networking::WinSock::*;
use windows_sys::core::GUID;

const RAW: i32 = 1;
const SERVICE: u128 = 0x6efb30b7_54d3_4314_a7c5_94af852a6671;
const PARENT: u128 = 0xa42e7cda_d03f_480c_9cc2_a4de20abb878;
const CHILDREN: u128 = 0x90db8b89_0d35_4f79_8ce9_49ea0ac8b7cd;
const TIMEOUT: Duration = Duration::from_secs(10);

#[repr(C)]
struct Address {
    family: u16,
    reserved: u16,
    vm: GUID,
    service: GUID,
}

impl Address {
    fn new(vm: u128) -> Self {
        Self {
            family: AF_HYPERV,
            reserved: 0,
            vm: GUID::from_u128(vm),
            service: GUID::from_u128(SERVICE),
        }
    }

    fn raw(&self) -> *const SOCKADDR {
        std::ptr::from_ref(self).cast()
    }

    fn id(&self) -> u128 {
        u128::from_be_bytes([
            (self.vm.data1 >> 24) as u8,
            (self.vm.data1 >> 16) as u8,
            (self.vm.data1 >> 8) as u8,
            self.vm.data1 as u8,
            (self.vm.data2 >> 8) as u8,
            self.vm.data2 as u8,
            (self.vm.data3 >> 8) as u8,
            self.vm.data3 as u8,
            self.vm.data4[0],
            self.vm.data4[1],
            self.vm.data4[2],
            self.vm.data4[3],
            self.vm.data4[4],
            self.vm.data4[5],
            self.vm.data4[6],
            self.vm.data4[7],
        ])
    }
}

struct Winsock;

impl Winsock {
    fn start() -> io::Result<Self> {
        let mut data = WSADATA::default();
        let code = unsafe { WSAStartup(0x0202, &mut data) };
        if code == 0 {
            Ok(Self)
        } else {
            Err(io::Error::from_raw_os_error(code))
        }
    }
}

impl Drop for Winsock {
    fn drop(&mut self) {
        unsafe {
            WSACleanup();
        }
    }
}

struct Socket {
    raw: SOCKET,
    deadline: Instant,
}

impl Socket {
    fn open() -> io::Result<Self> {
        let raw = unsafe { socket(i32::from(AF_HYPERV), SOCK_STREAM, RAW) };
        Self::nonblocking(raw)
    }

    fn nonblocking(raw: SOCKET) -> io::Result<Self> {
        if raw == INVALID_SOCKET {
            return Err(socket_error());
        }
        let socket = Self {
            raw,
            deadline: Instant::now() + TIMEOUT,
        };
        check(unsafe { ioctlsocket(raw, FIONBIO, &mut 1) })?;
        Ok(socket)
    }

    fn wait(&self, read: bool) -> io::Result<()> {
        let remaining = self
            .deadline
            .checked_duration_since(Instant::now())
            .ok_or(io::ErrorKind::TimedOut)?;
        let timer = TIMEVAL {
            tv_sec: remaining.as_secs() as i32,
            tv_usec: remaining.subsec_micros() as i32,
        };
        let mut ready = FD_SET {
            fd_count: 1,
            ..Default::default()
        };
        ready.fd_array[0] = self.raw;
        let mut errors = ready;
        let count = unsafe {
            if read {
                select(0, &mut ready, null_mut(), null_mut(), &timer)
            } else {
                select(0, null_mut(), &mut ready, &mut errors, &timer)
            }
        };
        check(count)?;
        if count == 0 {
            return Err(io::ErrorKind::TimedOut.into());
        }
        Ok(())
    }

    fn connect(&self) -> io::Result<()> {
        let parent = Address::new(PARENT);
        if unsafe { connect(self.raw, parent.raw(), size_of::<Address>() as i32) } == 0 {
            return Ok(());
        }
        let error = socket_error();
        if error.raw_os_error() != Some(WSAEWOULDBLOCK) {
            return Err(error);
        }
        self.wait(false)?;
        let mut code = 0i32;
        let mut size = size_of::<i32>() as i32;
        check(unsafe {
            getsockopt(
                self.raw,
                SOL_SOCKET,
                SO_ERROR,
                std::ptr::from_mut(&mut code).cast(),
                &mut size,
            )
        })?;
        if code != 0 {
            return Err(io::Error::from_raw_os_error(code));
        }
        Ok(())
    }

    fn accept(&self) -> io::Result<(Self, u128)> {
        let address = Address::new(CHILDREN);
        check(unsafe { bind(self.raw, address.raw(), size_of::<Address>() as i32) })?;
        check(unsafe { listen(self.raw, 1) })?;
        self.wait(true)?;
        let mut peer = Address::new(0);
        let mut size = size_of::<Address>() as i32;
        let accepted = Self::nonblocking(unsafe {
            accept(self.raw, std::ptr::from_mut(&mut peer).cast(), &mut size)
        })?;
        if size != size_of::<Address>() as i32 || peer.family != AF_HYPERV {
            return Err(io::ErrorKind::InvalidData.into());
        }
        Ok((accepted, peer.id()))
    }
}

impl Drop for Socket {
    fn drop(&mut self) {
        unsafe {
            closesocket(self.raw);
        }
    }
}

impl Read for Socket {
    fn read(&mut self, bytes: &mut [u8]) -> io::Result<usize> {
        if bytes.is_empty() {
            return Ok(0);
        }
        self.wait(true)?;
        check(unsafe {
            recv(
                self.raw,
                bytes.as_mut_ptr(),
                bytes.len().min(i32::MAX as usize) as i32,
                0,
            )
        })
        .map(|count| count as usize)
    }
}

impl Write for Socket {
    fn write(&mut self, bytes: &[u8]) -> io::Result<usize> {
        if bytes.is_empty() {
            return Ok(0);
        }
        self.wait(false)?;
        check(unsafe {
            send(
                self.raw,
                bytes.as_ptr(),
                bytes.len().min(i32::MAX as usize) as i32,
                0,
            )
        })
        .map(|count| count as usize)
    }
    fn flush(&mut self) -> io::Result<()> {
        Ok(())
    }
}

fn socket_error() -> io::Error {
    io::Error::from_raw_os_error(unsafe { WSAGetLastError() })
}

fn check(result: i32) -> io::Result<i32> {
    if result == SOCKET_ERROR {
        Err(socket_error())
    } else {
        Ok(result)
    }
}

fn bootstrap(path: &Path) -> io::Result<Bootstrap> {
    let mut bytes = Vec::new();
    std::fs::File::open(path)?
        .take((MAX_FRAME + 1) as u64)
        .read_to_end(&mut bytes)?;
    if bytes.len() > MAX_FRAME {
        return Err(io::ErrorKind::InvalidData.into());
    }
    let configuration =
        serde_json::from_slice::<Bootstrap>(&bytes).map_err(|_| io::ErrorKind::InvalidData)?;
    if !configuration.valid() {
        return Err(io::ErrorKind::InvalidData.into());
    }
    Ok(configuration)
}

pub fn connect_guest(path: &Path) -> io::Result<()> {
    let configuration = bootstrap(path)?;
    let _network = Winsock::start()?;
    let mut socket = Socket::open()?;
    socket.connect()?;
    std::fs::remove_file(path)?;
    write_frame(&mut socket, &configuration)?;
    let ack: Ack = read_frame(&mut socket)?;
    if !ack.accepted {
        return Err(io::ErrorKind::PermissionDenied.into());
    }
    write_frame(
        &mut socket,
        &Tools {
            agent_version: env!("CARGO_PKG_VERSION").into(),
        },
    )?;
    let _ = socket.read(&mut [0]);
    Ok(())
}

pub fn probe_child(path: &Path, mut report: impl FnMut(serde_json::Value)) -> io::Result<()> {
    let expected = bootstrap(path)?;
    let peer = child_id(&expected.child).ok_or(io::ErrorKind::InvalidData)?;
    let _network = Winsock::start()?;
    let listener = Socket::open()?;
    let (mut socket, observed_peer) = listener.accept()?;
    if observed_peer != peer {
        return Err(io::ErrorKind::PermissionDenied.into());
    }
    let mut handshake = Handshake {
        expected: Some(expected),
    };
    let mut readiness = accept_report(&mut socket, &mut handshake, observed_peer, || {
        std::fs::remove_file(path)
    })?;
    report(serde_json::to_value(&readiness)?);
    let _ = socket.read(&mut [0]);
    readiness.disconnect();
    report(serde_json::to_value(readiness)?);
    Ok(())
}
