use serde::{Deserialize, Serialize};
use std::time::{SystemTime, UNIX_EPOCH};

#[derive(Default, Deserialize)]
#[serde(rename_all = "camelCase")]
struct Facts {
    build: Option<u32>,
    memory_mi_b: Option<u64>,
    scratch_mi_b: Option<u64>,
    hyper_v_running: Option<bool>,
    containerd_running: Option<bool>,
}

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
pub struct Resources {
    pub cpu: Option<usize>,
    pub memory_mi_b: Option<u64>,
    pub scratch_mi_b: Option<u64>,
}

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
pub struct Report {
    pub provider: &'static str,
    pub provider_version: &'static str,
    pub api_version: u32,
    pub observed_at: u64,
    pub health: &'static str,
    pub architecture: &'static str,
    pub resources: Resources,
    pub build: Option<u32>,
    hyper_v_running: Option<bool>,
    containerd_running: Option<bool>,
    pub supported_modes: Vec<&'static str>,
    reasons: Vec<&'static str>,
}

#[cfg(windows)]
fn observe() -> Option<Facts> {
    let shell = std::path::PathBuf::from(std::env::var_os("SystemRoot")?)
        .join(r"System32\WindowsPowerShell\v1.0\powershell.exe");
    let script = r#"
        $ErrorActionPreference = 'Stop'
        $os = Get-CimInstance Win32_OperatingSystem -OperationTimeoutSec 5
        $drive = Get-PSDrive -Name $os.SystemDrive.TrimEnd(':')
        function Read-ServiceState($name) {
            $service = Get-Service -Name $name -ErrorAction SilentlyContinue
            if ($service) { return $service.Status -eq 'Running' }
            return $null
        }
        @{
            build = [int]$os.BuildNumber
            memoryMiB = [long][math]::Floor($os.FreePhysicalMemory / 1024)
            scratchMiB = [long][math]::Floor($drive.Free / 1MB)
            hyperVRunning = Read-ServiceState 'vmms'
            containerdRunning = Read-ServiceState 'containerd'
        } | ConvertTo-Json -Compress
    "#;
    let result = std::process::Command::new(shell)
        .args(["-NoProfile", "-NonInteractive", "-Command", script])
        .output()
        .ok()?;
    if !result.status.success() {
        return None;
    }
    serde_json::from_slice(&result.stdout).ok()
}

#[cfg(not(windows))]
fn observe() -> Option<Facts> {
    None
}

pub fn now() -> u64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap_or_default()
        .as_secs()
}

pub fn probe() -> Report {
    report(
        observe(),
        now(),
        std::thread::available_parallelism().ok().map(usize::from),
        std::env::consts::ARCH,
    )
}

fn report(
    facts: Option<Facts>,
    observed_at: u64,
    cpu: Option<usize>,
    architecture: &'static str,
) -> Report {
    let mut reasons = Vec::new();
    let health = if facts.is_some() && observed_at != 0 && cpu.is_some() {
        "unqualified"
    } else {
        reasons.push("Check the Windows host, clock, CPU access and read access to CIM and the system drive.");
        "unknown"
    };
    let facts = facts.unwrap_or_default();
    reasons.push(if facts.hyper_v_running == Some(true) {
        "Verify Hyper-V placement, licensing and interactive guest readiness."
    } else {
        "Check Hyper-V support and VM management service access."
    });
    reasons.push(if facts.containerd_running == Some(true) {
        "Verify runtime isolation, image compatibility and workload trust."
    } else {
        "Check the container runtime and compatible Windows images."
    });
    Report {
        provider: "windows-host",
        provider_version: env!("CARGO_PKG_VERSION"),
        api_version: 1,
        observed_at,
        health,
        architecture,
        resources: Resources {
            cpu,
            memory_mi_b: facts.memory_mi_b,
            scratch_mi_b: facts.scratch_mi_b,
        },
        build: facts.build,
        hyper_v_running: facts.hyper_v_running,
        containerd_running: facts.containerd_running,
        supported_modes: Vec::new(),
        reasons,
    }
}

#[cfg(test)]
pub fn test_host() -> Report {
    let mut host = report(
        Some(Facts {
            build: Some(20348),
            memory_mi_b: Some(8192),
            scratch_mi_b: Some(32768),
            ..Facts::default()
        }),
        100,
        Some(4),
        "x86_64",
    );
    host.health = "ready";
    host.provider = "test";
    host.supported_modes = vec!["machine", "process"];
    host
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn observed_services_do_not_grant_placement() {
        let facts = Facts {
            build: Some(26100),
            memory_mi_b: Some(8192),
            scratch_mi_b: Some(32768),
            hyper_v_running: Some(true),
            containerd_running: Some(false),
        };
        let report = report(Some(facts), 1798502400, Some(4), "x86_64");
        let expected: serde_json::Value =
            serde_json::from_str(include_str!("../examples/doctor.json")).unwrap();
        assert_eq!(serde_json::to_value(report).unwrap(), expected);
    }

    #[test]
    fn missing_service_preserves_other_observations() {
        let facts: Facts = serde_json::from_str(
            r#"{"build":26100,"hyperVRunning":true,"containerdRunning":null}"#,
        )
        .unwrap();
        assert_eq!(facts.build, Some(26100));
        assert_eq!(facts.hyper_v_running, Some(true));
        assert_eq!(facts.containerd_running, None);
    }

    #[test]
    fn failed_query_keeps_unknown_resources_unavailable() {
        let report = report(None, 1, None, "aarch64");
        assert_eq!(report.health, "unknown");
        assert!(report.supported_modes.is_empty());
        assert!(report.resources.memory_mi_b.is_none());
        assert!(!report.reasons.is_empty());
    }
}
