use super::*;
use crate::provider::test_host;

const JOB: &str = include_str!("../../examples/job.json");
const CATALOG: &str = include_str!("../../examples/profiles.json");

fn check(job: &Value, host: &Report) -> Value {
    let before = serde_json::to_value(host).unwrap();
    let result = resolve(&job.to_string(), CATALOG, host, 100);
    assert_eq!(serde_json::to_value(host).unwrap(), before);
    assert_eq!(result["dryRun"], true);
    assert_eq!(result["eligible"], result["code"] == "OK");
    result
}

#[test]
fn resolves_all_starter_profiles_from_read_only_snapshots() {
    let mut job: Value = serde_json::from_str(JOB).unwrap();
    for id in ["win11-clean", "win11-webview", "servercore-trusted"] {
        job["profile"] = json!(id);
        if id == "servercore-trusted" {
            job["workload"] = json!("headless");
            job["isolation"] = json!("process");
        }
        let result = check(&job, &test_host());
        assert_eq!(result["eligible"], true, "{result}");
        assert_eq!(result["revision"], format!("{id}-r1"));
        assert_eq!(result["provider"], "test");
        assert_eq!(result["cost"]["cpuSeconds"], 1800);
        assert_eq!(result["limits"]["memoryMiB"], 8192);
        assert!(result["readiness"].as_array().unwrap().len() >= 2);
        assert!(
            result["imageDigest"]
                .as_str()
                .unwrap()
                .starts_with("sha256:")
        );
    }
}

#[test]
fn refuses_unsafe_inputs_without_changing_isolation() {
    let fixture = include_str!("../../examples/refused.json");
    let job: Value = serde_json::from_str(fixture).unwrap();
    assert_eq!(check(&job, &test_host())["code"], "HOST_PATH");
    for (field, value, code) in [
        ("version", json!(2), "UNSUPPORTED_VERSION"),
        ("isolation", json!("process"), "ISOLATION_MISMATCH"),
        ("workload", json!("headless"), "UNSUPPORTED_COMBINATION"),
        ("hostPath", json!("C:/data"), "HOST_PATH"),
        ("cpu", json!(10), "LIMIT_EXCEEDED"),
        ("other", json!(true), "INVALID_REQUEST"),
    ] {
        let mut request: Value = serde_json::from_str(JOB).unwrap();
        request[field] = value;
        assert_eq!(check(&request, &test_host())["code"], code);
    }
}

#[test]
fn process_requires_trust_and_a_compatible_kernel() {
    let mut job: Value = serde_json::from_str(JOB).unwrap();
    job["profile"] = json!("servercore-trusted");
    job["workload"] = json!("headless");
    job["isolation"] = json!("process");
    let mut host = test_host();
    host.build = Some(26100);
    assert_eq!(check(&job, &host)["code"], "INCOMPATIBLE_HOST");
    job["project"] = json!("other");
    assert_eq!(check(&job, &test_host())["code"], "TRUST_REQUIRED");
}

#[test]
fn refuses_invalid_catalog_revisions() {
    let mut catalog: Value = serde_json::from_str(CATALOG).unwrap();
    catalog["version"] = json!(2);
    let host = test_host();
    let evaluate = |catalog: &Value| resolve(JOB, &catalog.to_string(), &host, 100);
    assert_eq!(evaluate(&catalog)["code"], "UNSUPPORTED_VERSION");
    catalog["version"] = json!(1);
    catalog["profiles"]["win11-webview"]["imageDigest"] = json!("latest");
    assert_eq!(evaluate(&catalog)["code"], "INVALID_CATALOG");
}

#[test]
fn rejects_unknown_stale_and_unsupported_hosts() {
    let job: Value = serde_json::from_str(JOB).unwrap();
    let mut host = test_host();
    host.observed_at = 39;
    assert_eq!(check(&job, &host)["code"], "STALE_PROBE");
    host.observed_at = 101;
    assert_eq!(check(&job, &host)["code"], "STALE_PROBE");
    host.observed_at = 100;
    host.api_version = 9;
    assert_eq!(check(&job, &host)["code"], "UNSUPPORTED_VERSION");
    host.api_version = 1;
    host.resources.memory_mi_b = None;
    assert_eq!(check(&job, &host)["code"], "CAPACITY_UNAVAILABLE");
    host.supported_modes.clear();
    assert_eq!(check(&job, &host)["code"], "MODE_UNAVAILABLE");
}
