use crate::ledger::recovery::{Identity, PreparationProvider, Watch};
use crate::ledger::{LeaseHandle, Ledger, Refusal, Reservation};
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
    reservation: Option<Reservation>,
    target: Option<LeaseTarget>,
    after: Option<i64>,
}

#[derive(Deserialize)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
struct LeaseTarget {
    environment_id: i64,
    generation: i64,
}

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
pub struct Response {
    request_id: u64,
    code: &'static str,
    live: bool,
    provider_ready: bool,
    #[serde(skip_serializing_if = "Option::is_none")]
    handle: Option<LeaseHandle>,
    #[serde(skip_serializing_if = "std::ops::Not::not")]
    retryable: bool,
    #[serde(skip_serializing_if = "Option::is_none")]
    watch: Option<Watch>,
}

pub struct Runtime<'a> {
    pub ledger: &'a mut Ledger,
    pub provider: &'a mut dyn PreparationProvider,
}

pub fn dispatch(
    request_id: u64,
    payload: &[u8],
    caller_sid: Option<&str>,
    projects: &HashMap<String, HashSet<String>>,
    recovered: bool,
    runtime: Option<Runtime<'_>>,
    now: i64,
) -> Response {
    let mut handle = None;
    let mut watch = None;
    let provider_ready = recovered
        && runtime
            .as_ref()
            .is_some_and(|runtime| runtime.provider.supports_preparation());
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
            } else {
                match (
                    request.operation.as_str(),
                    request.reservation,
                    request.target,
                    request.after,
                ) {
                    ("status", None, None, None) => {
                        if recovered {
                            "OK"
                        } else {
                            "STARTING"
                        }
                    }
                    ("acquire", Some(reservation), None, None) => match runtime {
                        Some(runtime) if recovered => lease_response(
                            runtime
                                .ledger
                                .acquire(&request.project, sid, &reservation, now),
                            &mut handle,
                        ),
                        _ => "STARTING",
                    },
                    ("inspect", None, Some(target), None) => match runtime {
                        Some(runtime) => lease_response(
                            runtime.ledger.inspect(
                                &request.project,
                                sid,
                                target.environment_id,
                                target.generation,
                                now,
                            ),
                            &mut handle,
                        ),
                        None => "STARTING",
                    },
                    ("prepare", None, Some(target), None) => match runtime {
                        Some(runtime) if recovered => lease_response(
                            runtime.ledger.prepare(
                                &request.project,
                                sid,
                                Identity {
                                    id: target.environment_id,
                                    generation: target.generation,
                                },
                                now,
                                runtime.provider,
                            ),
                            &mut handle,
                        ),
                        _ => "STARTING",
                    },
                    ("watch", None, Some(target), cursor) => match runtime {
                        Some(runtime) => match runtime.ledger.watch(
                            &request.project,
                            sid,
                            Identity {
                                id: target.environment_id,
                                generation: target.generation,
                            },
                            cursor.unwrap_or(0),
                        ) {
                            Ok(result) => {
                                watch = Some(result);
                                "OK"
                            }
                            Err(error) => refusal(error),
                        },
                        None => "STARTING",
                    },
                    ("status" | "acquire" | "inspect" | "prepare" | "watch", _, _, _) => {
                        "INVALID_REQUEST"
                    }
                    _ => "UNSUPPORTED_OPERATION",
                }
            }
        }
    };
    Response {
        request_id,
        code,
        live: true,
        provider_ready: provider_ready && matches!(code, "OK" | "UNSUPPORTED_OPERATION"),
        handle,
        retryable: code == "CAPACITY_UNAVAILABLE",
        watch,
    }
}

fn lease_response(
    outcome: Result<LeaseHandle, Refusal>,
    handle: &mut Option<LeaseHandle>,
) -> &'static str {
    match outcome {
        Ok(lease) => {
            *handle = Some(lease);
            "OK"
        }
        Err(error) => refusal(error),
    }
}

fn refusal(error: Refusal) -> &'static str {
    match error {
        Refusal::InvalidRequest => "INVALID_REQUEST",
        Refusal::Conflict => "IDEMPOTENCY_CONFLICT",
        Refusal::Capacity => "CAPACITY_UNAVAILABLE",
        Refusal::Stale => "STALE_LEASE",
        Refusal::Missing => "LEASE_NOT_FOUND",
        Refusal::Unavailable => "LEDGER_UNAVAILABLE",
        Refusal::Unsupported => "MODE_UNAVAILABLE",
        Refusal::Uncertain => "OUTCOME_UNCERTAIN",
    }
}

#[cfg(test)]
mod tests {
    use super::HashMap;
    use super::HashSet;

    fn dispatch(
        id: u64,
        payload: &[u8],
        caller: Option<&str>,
        projects: &HashMap<String, HashSet<String>>,
        recovered: bool,
    ) -> super::Response {
        super::dispatch(id, payload, caller, projects, recovered, None, 100)
    }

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
