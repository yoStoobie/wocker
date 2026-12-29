use crate::provider::Report;
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use std::collections::HashMap;

#[derive(Deserialize)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
struct Job {
    version: u32,
    project: String,
    attempt: String,
    key: String,
    profile: String,
    workload: String,
    isolation: String,
    lifetime: String,
    network: String,
    volumes: Vec<Value>,
    cpu: u32,
    memory_mi_b: u32,
    scratch_mi_b: u32,
    timeout_seconds: u32,
}

#[derive(Deserialize, Serialize)]
#[serde(rename_all = "camelCase")]
struct Limits {
    cpu: u32,
    memory_mi_b: u32,
    scratch_mi_b: u32,
    timeout_seconds: u32,
}

#[derive(Deserialize)]
#[serde(rename_all = "camelCase")]
struct Catalog {
    version: u32,
    synthetic_digests: bool,
    profiles: HashMap<String, Profile>,
}

#[derive(Deserialize)]
#[serde(rename_all = "camelCase")]
struct Profile {
    revision: String,
    architecture: String,
    build: u32,
    image_digest: String,
    workload: String,
    isolation: String,
    network: String,
    user: String,
    trust: String,
    session: String,
    limits: Limits,
    readiness: Vec<String>,
    #[serde(default)]
    trusted_projects: Vec<String>,
}

pub fn refusal(code: &str) -> Value {
    json!({"eligible":false,"code":code,"operation":"resolve","dryRun":true})
}

pub fn resolve(input: &str, catalog: &str, host: &Report, now: u64) -> Value {
    let Ok(job) = serde_json::from_str::<Job>(input) else {
        let raw = serde_json::from_str::<Value>(input).unwrap_or_default();
        return refusal(if raw.get("hostPath").is_some() {
            "HOST_PATH"
        } else if raw.get("version").is_some_and(|v| v != 1) {
            "UNSUPPORTED_VERSION"
        } else {
            "INVALID_REQUEST"
        });
    };
    let Ok(catalog) = serde_json::from_str::<Catalog>(catalog) else {
        return refusal("INVALID_CATALOG");
    };
    if job.version != 1 || catalog.version != 1 || host.api_version != 1 {
        return refusal("UNSUPPORTED_VERSION");
    }
    if host.observed_at == 0 || now.checked_sub(host.observed_at).is_none_or(|age| age > 60) {
        return refusal("STALE_PROBE");
    }
    let ids = [&job.project, &job.attempt, &job.key, &job.profile];
    if ids
        .iter()
        .any(|id| id.contains(['/', '\\', ':']) || *id == "..")
        || job.volumes.iter().any(|v| v.get("hostPath").is_some())
    {
        return refusal("HOST_PATH");
    }
    if ids.iter().any(|id| id.trim().is_empty())
        || [
            job.cpu,
            job.memory_mi_b,
            job.scratch_mi_b,
            job.timeout_seconds,
        ]
        .contains(&0)
    {
        return refusal("INVALID_REQUEST");
    }
    let Some(p) = catalog.profiles.get(&job.profile) else {
        return refusal("UNKNOWN_PROFILE");
    };
    if !p
        .image_digest
        .strip_prefix("sha256:")
        .is_some_and(|s| s.len() == 64 && s.bytes().all(|b| b.is_ascii_hexdigit()))
        || p.revision.trim().is_empty()
        || p.readiness.is_empty()
        || p.readiness.iter().any(|s| s.trim().is_empty())
        || p.build == 0
        || p.user.trim().is_empty()
    {
        return refusal("INVALID_CATALOG");
    }
    if job.isolation != p.isolation {
        return refusal("ISOLATION_MISMATCH");
    }
    if job.workload != p.workload
        || job.network != p.network
        || p.network != "offline"
        || job.lifetime != "disposable"
        || !job.volumes.is_empty()
        || !matches!(
            (
                p.workload.as_str(),
                p.isolation.as_str(),
                p.session.as_str()
            ),
            ("desktop", "machine", "interactive")
                | ("headless", "machine" | "process" | "hypervisor", "none")
        )
    {
        return refusal("UNSUPPORTED_COMBINATION");
    }
    if p.isolation == "process"
        && (p.trust != "trusted-only" || !p.trusted_projects.contains(&job.project))
    {
        return refusal("TRUST_REQUIRED");
    }
    let limit = &p.limits;
    if job.cpu > limit.cpu
        || job.memory_mi_b > limit.memory_mi_b
        || job.scratch_mi_b > limit.scratch_mi_b
        || job.timeout_seconds > limit.timeout_seconds
    {
        return refusal("LIMIT_EXCEEDED");
    }
    let code = if host.health != "ready" || !host.supported_modes.contains(&p.isolation.as_str()) {
        "MODE_UNAVAILABLE"
    } else if host.architecture != p.architecture
        || (p.isolation == "process" && host.build != Some(p.build))
    {
        "INCOMPATIBLE_HOST"
    } else if host.resources.cpu < Some(job.cpu as usize)
        || host.resources.memory_mi_b < Some(job.memory_mi_b.into())
        || host.resources.scratch_mi_b < Some(job.scratch_mi_b.into())
    {
        "CAPACITY_UNAVAILABLE"
    } else {
        "OK"
    };
    let seconds = u64::from(job.timeout_seconds);
    json!({
        "operation":"resolve","dryRun":true,"eligible":code=="OK","code":code,
        "profile":job.profile,"revision":p.revision,"imageDigest":p.image_digest,
        "syntheticDigest":catalog.synthetic_digests,"build":p.build,"architecture":p.architecture,
        "provider":host.provider,"providerVersion":host.provider_version,"isolation":p.isolation,
        "limits":limit,"readiness":p.readiness,"session":p.session,"user":p.user,"network":p.network,
        "cost":{"cpuSeconds":seconds*u64::from(job.cpu),"memoryMiBSeconds":seconds*u64::from(job.memory_mi_b),
        "scratchMiB":job.scratch_mi_b,"timeoutSeconds":job.timeout_seconds}
    })
}

#[cfg(test)]
mod tests;
