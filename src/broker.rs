use serde::{Deserialize, Serialize};
use std::collections::{HashMap, HashSet};

#[cfg(windows)]
pub mod windows;

#[derive(Deserialize)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
struct Request {
    version: u32,
    project: String,
    operation: String,
}

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
pub struct Response {
    request_id: u64,
    code: &'static str,
    live: bool,
    provider_ready: bool,
}

pub fn dispatch(
    request_id: u64,
    payload: &[u8],
    caller_sid: Option<&str>,
    projects: &HashMap<String, HashSet<String>>,
    recovered: bool,
) -> Response {
    let code = match (caller_sid, serde_json::from_slice::<Request>(payload)) {
        (None, _) => "FORBIDDEN",
        (Some(_), Err(_)) => "INVALID_REQUEST",
        (Some(sid), Ok(request)) => {
            if !projects
                .get(&request.project)
                .is_some_and(|members| members.contains(sid))
            {
                "FORBIDDEN"
            } else if request.version != 1 {
                "UNSUPPORTED_VERSION"
            } else if request.operation == "status" {
                if recovered { "OK" } else { "STARTING" }
            } else {
                "UNSUPPORTED_OPERATION"
            }
        }
    };
    Response {
        request_id,
        code,
        live: true,
        provider_ready: false,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    const STATUS: &[u8] = br#"{"version":1,"project":"example","operation":"status"}"#;
    const RESERVE: &[u8] = br#"{"version":1,"project":"example","operation":"reserve"}"#;

    #[test]
    fn project_access_requires_authenticated_membership() {
        let policy = HashMap::from([("example".into(), HashSet::from(["member".into()]))]);
        for caller in [None, Some("other-project-member")] {
            let response =
                serde_json::to_value(dispatch(42, STATUS, caller, &policy, false)).unwrap();
            assert_eq!(
                response,
                serde_json::json!({
                    "requestId": 42,
                    "code": "FORBIDDEN",
                    "live": true,
                    "providerReady": false
                })
            );
        }
        let forged =
            br#"{"version":1,"project":"example","operation":"status","callerSid":"member"}"#;
        assert_eq!(
            dispatch(42, forged, Some("other"), &policy, false).code,
            "INVALID_REQUEST"
        );
    }

    #[test]
    fn startup_reports_liveness_without_granting_provider_access() {
        let policy = HashMap::from([("example".into(), HashSet::from(["member".into()]))]);
        let response = dispatch(42, STATUS, Some("member"), &policy, false);
        assert!(response.live);
        assert!(!response.provider_ready);
        assert_eq!(response.code, "STARTING");
        assert_eq!(
            dispatch(42, STATUS, Some("member"), &policy, true).code,
            "OK"
        );
        assert_eq!(
            dispatch(42, RESERVE, Some("member"), &policy, false).code,
            "UNSUPPORTED_OPERATION"
        );
    }
}
