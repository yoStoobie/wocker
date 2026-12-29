use super::{Runtime, dispatch};
use crate::ledger::Ledger;
use crate::ledger::recovery::UnconfiguredProvider;
use std::collections::{HashMap, HashSet};
use std::ffi::{OsStr, c_void};
use std::io;
use std::os::windows::ffi::OsStrExt;
use std::path::{Path, PathBuf};
use std::ptr::{null, null_mut};
use std::sync::OnceLock;
use std::sync::atomic::{AtomicBool, Ordering};
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};
use windows_sys::Win32::Foundation::*;
use windows_sys::Win32::Security::Authorization::*;
use windows_sys::Win32::Security::*;
use windows_sys::Win32::Storage::FileSystem::*;
use windows_sys::Win32::System::EventLog::*;
use windows_sys::Win32::System::Pipes::*;
use windows_sys::Win32::System::Services::*;
use windows_sys::Win32::System::Threading::*;

type Projects = HashMap<String, HashSet<String>>;
const PIPE: &str = r"\\.\pipe\Wocker.v1";
const SERVICE: &str = "Wocker";
const FRAME: usize = 4096;
const CLIENT_RIGHTS: u32 = FILE_GENERIC_READ | FILE_WRITE_DATA;
static STOP: AtomicBool = AtomicBool::new(false);
static SETTINGS: OnceLock<(Projects, PathBuf)> = OnceLock::new();

struct Handle(HANDLE);
impl Drop for Handle {
    fn drop(&mut self) {
        unsafe {
            CloseHandle(self.0);
        }
    }
}

struct Local(*mut c_void);
impl Drop for Local {
    fn drop(&mut self) {
        unsafe {
            LocalFree(self.0);
        }
    }
}

fn wide(value: &str) -> Vec<u16> {
    OsStr::new(value).encode_wide().chain([0]).collect()
}

fn check(result: i32) -> io::Result<()> {
    if result == 0 {
        Err(io::Error::last_os_error())
    } else {
        Ok(())
    }
}

pub fn run_service(policy: &OsStr) -> io::Result<()> {
    let projects = serde_json::from_slice(&std::fs::read(policy)?)?;
    let policy_path = Path::new(policy);
    if !policy_path.is_absolute() || policy_path.extension().and_then(OsStr::to_str) != Some("json")
    {
        return Err(io::ErrorKind::InvalidInput.into());
    }
    SETTINGS
        .set((projects, policy_path.with_extension("sqlite")))
        .map_err(|_| io::Error::other("Policy already initialized"))?;
    let mut name = wide(SERVICE);
    let table = [
        SERVICE_TABLE_ENTRYW {
            lpServiceName: name.as_mut_ptr(),
            lpServiceProc: Some(service_main),
        },
        SERVICE_TABLE_ENTRYW {
            lpServiceName: null_mut(),
            lpServiceProc: None,
        },
    ];
    check(unsafe { StartServiceCtrlDispatcherW(table.as_ptr()) })
}

unsafe extern "system" fn service_main(_: u32, _: *mut *mut u16) {
    let status = unsafe { RegisterServiceCtrlHandlerW(wide(SERVICE).as_ptr(), Some(control)) };
    if status.is_null() {
        return;
    }
    let (projects, ledger_path) = SETTINGS.get().unwrap();
    let result = create_pipe(PIPE, projects).and_then(|pipe| {
        let source = unsafe { RegisterEventSourceW(null(), wide(SERVICE).as_ptr()) };
        if source.is_null() {
            return Err(io::Error::last_os_error());
        }
        let source = Audit(source);
        report(status, SERVICE_RUNNING, NO_ERROR)?;
        let mut ledger = Ledger::open(ledger_path).map_err(io::Error::other)?;
        let mut provider = UnconfiguredProvider;
        ledger
            .reconcile(&mut provider, now())
            .map_err(io::Error::other)?;
        serve(
            &pipe,
            projects,
            &STOP,
            Some(&source),
            Some(Runtime {
                ledger: &mut ledger,
                provider: &mut provider,
            }),
        )
    });
    let code = result
        .err()
        .and_then(|error| error.raw_os_error())
        .unwrap_or_else(|| {
            if STOP.load(Ordering::Relaxed) {
                0
            } else {
                ERROR_INVALID_DATA as i32
            }
        });
    let _ = report(status, SERVICE_STOPPED, code as u32);
}

unsafe extern "system" fn control(code: u32) {
    if code == SERVICE_CONTROL_STOP {
        STOP.store(true, Ordering::Relaxed);
    }
}

fn report(status: SERVICE_STATUS_HANDLE, state: u32, error: u32) -> io::Result<()> {
    check(unsafe {
        SetServiceStatus(
            status,
            &SERVICE_STATUS {
                dwServiceType: SERVICE_WIN32_OWN_PROCESS,
                dwCurrentState: state,
                dwControlsAccepted: if state == SERVICE_RUNNING {
                    SERVICE_ACCEPT_STOP
                } else {
                    0
                },
                dwWin32ExitCode: error,
                dwServiceSpecificExitCode: 0,
                dwCheckPoint: 0,
                dwWaitHint: 0,
            },
        )
    })
}

fn create_pipe(name: &str, projects: &Projects) -> io::Result<Handle> {
    let mut sddl = String::from(if name == PIPE {
        "O:SYD:P(A;;GA;;;SY)"
    } else {
        "D:P(A;;GA;;;SY)"
    });
    for sid in projects.values().flatten().collect::<HashSet<_>>() {
        if !sid.starts_with("S-1-") || !sid[4..].bytes().all(|c| c.is_ascii_digit() || c == b'-') {
            return Err(io::Error::other("Invalid project member SID"));
        }
        sddl.push_str(&format!("(A;;0x{CLIENT_RIGHTS:x};;;{sid})"));
    }
    let mut sd = null_mut();
    check(unsafe {
        ConvertStringSecurityDescriptorToSecurityDescriptorW(
            wide(&sddl).as_ptr(),
            SDDL_REVISION_1,
            &mut sd,
            null_mut(),
        )
    })?;
    let descriptor = Local(sd);
    let security = SECURITY_ATTRIBUTES {
        nLength: size_of::<SECURITY_ATTRIBUTES>() as u32,
        lpSecurityDescriptor: descriptor.0,
        bInheritHandle: 0,
    };
    let handle = unsafe {
        CreateNamedPipeW(
            wide(name).as_ptr(),
            PIPE_ACCESS_DUPLEX | FILE_FLAG_FIRST_PIPE_INSTANCE,
            PIPE_TYPE_MESSAGE | PIPE_READMODE_MESSAGE | PIPE_NOWAIT | PIPE_REJECT_REMOTE_CLIENTS,
            1,
            FRAME as u32,
            FRAME as u32,
            0,
            &security,
        )
    };
    if handle == INVALID_HANDLE_VALUE {
        Err(io::Error::last_os_error())
    } else {
        Ok(Handle(handle))
    }
}

struct Audit(HANDLE);

impl Drop for Audit {
    fn drop(&mut self) {
        unsafe {
            DeregisterEventSource(self.0);
        }
    }
}

fn now() -> i64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .ok()
        .and_then(|duration| i64::try_from(duration.as_secs()).ok())
        .unwrap_or(0)
}

fn serve(
    pipe: &Handle,
    projects: &Projects,
    stop: &AtomicBool,
    audit: Option<&Audit>,
    mut state: Option<Runtime<'_>>,
) -> io::Result<()> {
    for request_id in 1.. {
        if stop.load(Ordering::Relaxed) {
            break;
        }
        if unsafe { ConnectNamedPipe(pipe.0, null_mut()) } == 0 {
            match unsafe { GetLastError() } {
                ERROR_PIPE_CONNECTED => {}
                ERROR_PIPE_LISTENING => {
                    std::thread::sleep(Duration::from_millis(20));
                    continue;
                }
                ERROR_NO_DATA => {
                    unsafe {
                        DisconnectNamedPipe(pipe.0);
                    }
                    continue;
                }
                _ => return Err(io::Error::last_os_error()),
            }
        }
        if let Ok(payload) = receive(pipe, stop) {
            let sid = caller(pipe);
            let recovered = state.is_some();
            let runtime = state.as_mut().map(|state| Runtime {
                ledger: &mut *state.ledger,
                provider: &mut *state.provider,
            });
            let response = dispatch(
                request_id,
                &payload,
                sid.as_deref(),
                projects,
                recovered,
                runtime,
                now(),
            );
            if let Some(audit) = audit {
                let entry = wide(&format!("requestId={request_id} code={}", response.code));
                check(unsafe {
                    ReportEventW(
                        audit.0,
                        EVENTLOG_INFORMATION_TYPE,
                        0,
                        1,
                        null_mut(),
                        1,
                        0,
                        &entry.as_ptr(),
                        null(),
                    )
                })?;
            }
            if let Ok(message) = serde_json::to_vec(&response)
                && send(pipe, &message).is_ok()
            {
                let _ = receive(pipe, stop);
            }
        }
        unsafe {
            DisconnectNamedPipe(pipe.0);
        }
    }
    Ok(())
}

fn caller(pipe: &Handle) -> Option<String> {
    check(unsafe { ImpersonateNamedPipeClient(pipe.0) }).ok()?;
    let mut token = null_mut();
    let opened = unsafe { OpenThreadToken(GetCurrentThread(), TOKEN_QUERY, 1, &mut token) };
    if unsafe { RevertToSelf() } == 0 {
        std::process::abort();
    }
    check(opened).ok()?;
    token_sid(Handle(token))
}

fn token_sid(token: Handle) -> Option<String> {
    let mut buffer = [0usize; 32];
    let mut returned = 0;
    check(unsafe {
        GetTokenInformation(
            token.0,
            TokenUser,
            buffer.as_mut_ptr().cast(),
            size_of_val(&buffer) as u32,
            &mut returned,
        )
    })
    .ok()?;
    let user = unsafe { &*buffer.as_ptr().cast::<TOKEN_USER>() };
    let mut ptr = null_mut();
    check(unsafe { ConvertSidToStringSidW(user.User.Sid, &mut ptr) }).ok()?;
    let local = Local(ptr.cast());
    let len = (0..).take_while(|&i| unsafe { *ptr.add(i) != 0 }).count();
    let text = String::from_utf16(unsafe { std::slice::from_raw_parts(ptr, len) }).ok();
    drop(local);
    text
}

fn send(pipe: &Handle, message: &[u8]) -> io::Result<()> {
    let mut written = 0;
    check(unsafe {
        WriteFile(
            pipe.0,
            message.as_ptr(),
            message.len() as u32,
            &mut written,
            null_mut(),
        )
    })?;
    if written as usize == message.len() {
        Ok(())
    } else {
        Err(io::ErrorKind::WriteZero.into())
    }
}

fn receive(pipe: &Handle, stop: &AtomicBool) -> io::Result<Vec<u8>> {
    let deadline = Instant::now() + Duration::from_secs(2);
    let mut buffer = [0u8; FRAME];
    while !stop.load(Ordering::Relaxed) && Instant::now() < deadline {
        let mut count = 0;
        if unsafe {
            ReadFile(
                pipe.0,
                buffer.as_mut_ptr(),
                FRAME as u32,
                &mut count,
                null_mut(),
            )
        } != 0
        {
            return Ok(buffer[..count as usize].to_vec());
        }
        let error = io::Error::last_os_error();
        if error.raw_os_error() != Some(ERROR_NO_DATA as i32) {
            return Err(error);
        }
        std::thread::sleep(Duration::from_millis(20));
    }
    Err(io::ErrorKind::TimedOut.into())
}

fn connect(name: &str) -> io::Result<Handle> {
    let pipe = unsafe {
        CreateFileW(
            wide(name).as_ptr(),
            CLIENT_RIGHTS,
            0,
            null(),
            OPEN_EXISTING,
            SECURITY_SQOS_PRESENT | SECURITY_IDENTIFICATION,
            null_mut(),
        )
    };
    if pipe == INVALID_HANDLE_VALUE {
        return Err(io::Error::last_os_error());
    }
    Ok(Handle(pipe))
}

fn system_owner(pipe: &Handle) -> bool {
    let mut sid = null_mut();
    let mut descriptor = null_mut();
    if unsafe {
        GetSecurityInfo(
            pipe.0,
            SE_FILE_OBJECT,
            OWNER_SECURITY_INFORMATION,
            &mut sid,
            null_mut(),
            null_mut(),
            null_mut(),
            &mut descriptor,
        )
    } != NO_ERROR
    {
        return false;
    }
    let _descriptor = Local(descriptor);
    unsafe { IsWellKnownSid(sid, WinLocalSystemSid) != 0 }
}

fn status_payload(project: &str) -> io::Result<Vec<u8>> {
    Ok(serde_json::to_vec(&serde_json::json!({
        "version": 1, "project": project, "operation": "status"
    }))?)
}

fn exchange(pipe: &Handle, message: &[u8]) -> io::Result<serde_json::Value> {
    if message.len() > FRAME {
        return Err(io::ErrorKind::InvalidInput.into());
    }
    send(pipe, message)?;
    let deadline = Instant::now() + Duration::from_secs(2);
    loop {
        let mut available = 0;
        check(unsafe {
            PeekNamedPipe(
                pipe.0,
                null_mut(),
                0,
                null_mut(),
                &mut available,
                null_mut(),
            )
        })?;
        if available > 0 {
            break;
        }
        if Instant::now() >= deadline {
            return Err(io::ErrorKind::TimedOut.into());
        }
        std::thread::sleep(Duration::from_millis(20));
    }
    let payload = receive(pipe, &STOP)?;
    send(pipe, b"ack")?;
    Ok(serde_json::from_slice(&payload)?)
}

pub fn status(project: &str) -> io::Result<serde_json::Value> {
    request(&status_payload(project)?)
}

pub fn request(message: &[u8]) -> io::Result<serde_json::Value> {
    let pipe = connect(PIPE)?;
    if !system_owner(&pipe) {
        return Err(io::Error::new(
            io::ErrorKind::PermissionDenied,
            "Could not verify the broker pipe owner as LocalSystem",
        ));
    }
    exchange(&pipe, message)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn pipe_acl_refuses_a_caller_with_no_membership() {
        let name = format!(r"\\.\pipe\Wocker.denied.{}", std::process::id());
        let _pipe = create_pipe(&name, &Projects::new()).unwrap();
        let error = connect(&name).err().expect("unlisted client connected");
        assert_eq!(error.raw_os_error(), Some(ERROR_ACCESS_DENIED as i32));
    }

    #[test]
    fn local_pipe_checks_the_os_identity_and_project() {
        let mut token = null_mut();
        check(unsafe { OpenProcessToken(GetCurrentProcess(), TOKEN_QUERY, &mut token) }).unwrap();
        let sid = token_sid(Handle(token)).unwrap();
        let projects = Projects::from([("allowed".into(), HashSet::from([sid]))]);
        let name = format!(r"\\.\pipe\Wocker.test.{}", std::process::id());
        let stop = AtomicBool::new(false);
        let ready = AtomicBool::new(false);
        std::thread::scope(|scope| {
            let server = scope.spawn(|| {
                let pipe = create_pipe(&name, &projects).unwrap();
                ready.store(true, Ordering::Release);
                serve(&pipe, &projects, &stop, None, None).unwrap();
            });
            let client = (|| {
                let deadline = Instant::now() + Duration::from_secs(2);
                while !ready.load(Ordering::Acquire) && Instant::now() < deadline {
                    std::thread::sleep(Duration::from_millis(20));
                }
                let pipe =
                    connect(&name).map_err(|err| io::Error::other(format!("connect: {err}")))?;
                let allowed = exchange(&pipe, &status_payload("allowed")?)
                    .map_err(|err| io::Error::other(format!("exchange: {err}")))?;
                drop(pipe);
                while Instant::now() < deadline {
                    match connect(&name) {
                        Ok(pipe) => {
                            return Ok((allowed, exchange(&pipe, &status_payload("elsewhere")?)?));
                        }
                        Err(err) if err.raw_os_error() == Some(ERROR_PIPE_BUSY as i32) => {
                            std::thread::sleep(Duration::from_millis(20));
                        }
                        Err(err) => return Err(err),
                    }
                }
                Err(io::Error::from(io::ErrorKind::TimedOut))
            })();
            stop.store(true, Ordering::Relaxed);
            server.join().unwrap();
            let (allowed, denied) = client.unwrap();
            assert_eq!(allowed["code"], "STARTING");
            assert_eq!(allowed["providerReady"], false);
            assert_eq!(denied["code"], "FORBIDDEN");
            assert!(denied.get("handle").is_none());
        });
    }
}
