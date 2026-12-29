use serde_json::{Value, json};
use std::path::PathBuf;
use std::sync::atomic::{AtomicUsize, Ordering};
use std::sync::{Arc, Barrier};
use wocker::broker::{Runtime, dispatch};
use wocker::ledger::recovery::{Identity, Observation, PreparationProvider, UnconfiguredProvider};
use wocker::ledger::{Budget, Ledger, Refusal, Reservation};

struct Database(PathBuf);

impl Database {
    fn new() -> Self {
        static NEXT: AtomicUsize = AtomicUsize::new(0);
        let dir = std::env::temp_dir().join(format!(
            "wocker-ledger-{}-{}",
            std::process::id(),
            NEXT.fetch_add(1, Ordering::Relaxed)
        ));
        std::fs::create_dir(&dir).unwrap();
        Self(dir)
    }

    fn open(&self) -> Ledger {
        Ledger::open(&self.0.join("leases.sqlite")).unwrap()
    }
}

impl Drop for Database {
    fn drop(&mut self) {
        let _ = std::fs::remove_file(self.0.join("leases.sqlite"));
        let _ = std::fs::remove_dir(&self.0);
    }
}

fn reservation(key: &str) -> Reservation {
    Reservation {
        key: key.into(),
        attempt: "install-1".into(),
        budget: Budget {
            cpu: 2,
            memory_mi_b: 4096,
            scratch_mi_b: 10240,
        },
    }
}

#[test]
fn persists_replay_and_fences_expired_leases() {
    let database = Database::new();
    let request = reservation("key");
    let first = database
        .open()
        .acquire("build", "owner", &request, 100)
        .unwrap();
    let mut reopened = database.open();
    assert!(reopened.has_reservations().unwrap());
    assert_eq!(
        reopened.acquire("build", "owner", &request, 101).unwrap(),
        first
    );
    let mut conflict = reservation("key");
    conflict.budget.cpu = 3;
    assert_eq!(
        reopened.acquire("build", "owner", &conflict, 101),
        Err(Refusal::Conflict)
    );
    assert_eq!(
        reopened.inspect(
            "build",
            "other",
            first.environment_id,
            first.generation,
            101
        ),
        Err(Refusal::Missing)
    );
    assert_eq!(
        reopened.inspect(
            "build",
            "owner",
            first.environment_id,
            first.generation + 1,
            101
        ),
        Err(Refusal::Stale)
    );
    assert_eq!(
        reopened.acquire("build", "owner", &request, first.expires_at),
        Err(Refusal::Stale)
    );
    assert_eq!(
        reopened.acquire("build", "owner", &reservation("new"), first.expires_at),
        Err(Refusal::Capacity)
    );
}

#[test]
fn only_one_connection_can_claim_the_last_slot() {
    let database = Database::new();
    let _ = database.open();
    let barrier = Arc::new(Barrier::new(2));
    let mut results = std::thread::scope(|scope| {
        ["one", "two"]
            .map(|key| {
                let barrier = Arc::clone(&barrier);
                let mut ledger = database.open();
                scope.spawn(move || {
                    barrier.wait();
                    ledger
                        .acquire("build", key, &reservation(key), 100)
                        .map(|_| ())
                })
            })
            .map(|thread| thread.join().unwrap())
    });
    results.sort_by_key(Result::is_err);
    assert_eq!(results, [Ok(()), Err(Refusal::Capacity)]);
}

#[test]
fn broker_only_returns_handles_to_the_authenticated_owner() {
    let database = Database::new();
    let mut ledger = database.open();
    let projects = [("build".into(), ["owner".into(), "other".into()].into())].into();
    let request = json!({"version":1,"operation":"acquire","project":"build","reservation":{
        "attempt":"install","key":"key","budget":{"cpu":2,"memoryMiB":4096,"scratchMiB":8192}
    }});
    let mut provider = UnconfiguredProvider;
    let mut send = |sid: &str, request: &Value, recovered| {
        serde_json::to_value(dispatch(
            1,
            &serde_json::to_vec(request).unwrap(),
            Some(sid),
            &projects,
            recovered,
            Some(Runtime {
                ledger: &mut ledger,
                provider: &mut provider,
            }),
            100,
        ))
        .unwrap()
    };
    assert_eq!(send("outsider", &request, true)["code"], "FORBIDDEN");
    assert_eq!(send("owner", &request, false)["code"], "STARTING");
    let reply = send("owner", &request, true);
    assert_eq!(reply["code"], "OK");
    assert_eq!(send("owner", &request, true)["handle"], reply["handle"]);
    let mut changed = request.clone();
    changed["reservation"]["budget"]["cpu"] = json!(3);
    assert_eq!(
        send("owner", &changed, true)["code"],
        "IDEMPOTENCY_CONFLICT"
    );
    let target = json!({
        "environmentId":reply["handle"]["environmentId"],"generation":reply["handle"]["generation"]
    });
    let inspect = json!({"version":1,"operation":"inspect","project":"build","target":target});
    assert_eq!(send("owner", &inspect, true)["handle"], reply["handle"]);
    let denied = send("other", &inspect, true);
    assert_eq!(denied["code"], "LEASE_NOT_FOUND");
    assert!(denied.get("handle").is_none());
    let mut different = request.clone();
    different["reservation"]["key"] = json!("other-key");
    let refused = send("other", &different, true);
    assert_eq!(refused["code"], "CAPACITY_UNAVAILABLE");
    assert_eq!(refused["retryable"], true);
}

fn prepare_request(
    ledger: &mut Ledger,
    provider: &mut dyn PreparationProvider,
    caller: &str,
    id: Identity,
) -> Value {
    let projects = [("build".into(), ["owner".into(), "other".into()].into())].into();
    let request = json!({
        "version": 1,
        "operation": "prepare",
        "project": "build",
        "target": { "environmentId": id.id, "generation": id.generation }
    });
    serde_json::to_value(dispatch(
        1,
        &serde_json::to_vec(&request).unwrap(),
        Some(caller),
        &projects,
        true,
        Some(Runtime { ledger, provider }),
        101,
    ))
    .unwrap()
}

#[derive(Default)]
struct CountingProvider {
    enabled: bool,
    mutations: usize,
}

impl PreparationProvider for CountingProvider {
    fn supports_preparation(&self) -> bool {
        self.enabled
    }

    fn prepare(&mut self, owner: Identity) -> Observation {
        self.mutations += 1;
        Observation::Owned(owner, "synthetic-resource".into())
    }

    fn observe(&mut self, _: Identity) -> Observation {
        Observation::Unknown
    }
}

#[test]
fn authorization_and_capability_precede_every_provider_write() {
    let database = Database::new();
    let mut ledger = database.open();
    let first = ledger
        .acquire("build", "owner", &reservation("key"), 100)
        .unwrap();
    let id = (&first).into();
    let mut enabled = CountingProvider {
        enabled: true,
        ..Default::default()
    };
    let mut disabled = CountingProvider::default();
    for (caller, code) in [("outsider", "FORBIDDEN"), ("other", "LEASE_NOT_FOUND")] {
        let refusal = prepare_request(&mut ledger, &mut enabled, caller, id);
        assert_eq!(refusal["code"], code);
        assert!(refusal.get("handle").is_none());
    }
    let stale = Identity {
        generation: first.generation + 1,
        ..id
    };
    assert_eq!(
        prepare_request(&mut ledger, &mut enabled, "owner", stale)["code"],
        "STALE_LEASE"
    );
    assert_eq!(
        prepare_request(&mut ledger, &mut disabled, "owner", id)["code"],
        "MODE_UNAVAILABLE"
    );
    assert_eq!(enabled.mutations, 0);
    assert_eq!(disabled.mutations, 0);
    let first = prepare_request(&mut ledger, &mut enabled, "owner", id);
    assert_eq!(first["code"], "OK");
    assert_eq!(first["handle"]["state"], "ready");
    let retry = prepare_request(&mut ledger, &mut enabled, "owner", id);
    assert_eq!(retry["handle"], first["handle"]);
    assert_eq!(enabled.mutations, 1);
}

#[derive(Default)]
struct InterruptedProvider {
    owner: Option<wocker::ledger::recovery::Identity>,
    mutations: usize,
    crash_after_write: bool,
}

impl wocker::ledger::recovery::PreparationProvider for InterruptedProvider {
    fn supports_preparation(&self) -> bool {
        true
    }

    fn prepare(
        &mut self,
        id: wocker::ledger::recovery::Identity,
    ) -> wocker::ledger::recovery::Observation {
        if self.crash_after_write {
            self.owner = Some(id);
            self.mutations += 1;
        }
        panic!("injected interruption")
    }

    fn observe(
        &mut self,
        _: wocker::ledger::recovery::Identity,
    ) -> wocker::ledger::recovery::Observation {
        match self.owner {
            Some(owner) => {
                wocker::ledger::recovery::Observation::Owned(owner, "private-provider-id".into())
            }
            None => wocker::ledger::recovery::Observation::Absent,
        }
    }
}

#[test]
fn restart_observes_intent_without_repeating_provider_work() {
    for crash_after_write in [false, true] {
        let database = Database::new();
        let mut ledger = database.open();
        let handle = ledger
            .acquire("build", "owner", &reservation("key"), 100)
            .unwrap();
        let id = (&handle).into();
        let checkpoint = ledger.watch("build", "owner", id, 0).unwrap();
        let mut provider = InterruptedProvider {
            crash_after_write,
            ..Default::default()
        };
        let interrupted = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
            let _ = prepare_request(&mut ledger, &mut provider, "owner", id);
        }));
        assert!(interrupted.is_err());
        drop(ledger);
        let mut ledger = database.open();
        ledger.reconcile(&mut provider, 102).unwrap();
        ledger.reconcile(&mut provider, 102).unwrap();
        assert_eq!(provider.mutations, usize::from(crash_after_write));
        let events = ledger
            .watch("build", "owner", id, checkpoint.cursor)
            .unwrap();
        let state = if crash_after_write {
            "ready"
        } else {
            "quarantined"
        };
        assert_eq!(events.handle.state, state);
        assert_eq!(
            events
                .events
                .iter()
                .map(|e| e.state.as_str())
                .collect::<Vec<_>>(),
            ["preparing", state]
        );
        assert_eq!(
            events.events[1].reason.as_deref(),
            if crash_after_write {
                None
            } else {
                Some("outcome-unconfirmed")
            }
        );
        assert!(
            !serde_json::to_string(&events)
                .unwrap()
                .contains("private-provider-id")
        );
        let reset = ledger
            .watch("build", "owner", id, events.cursor + 100)
            .unwrap();
        assert!(reset.reset);
        assert!(reset.events.is_empty());
        assert_eq!(reset.handle.state, state);
        assert_eq!(reset.cursor, events.cursor);
        assert_eq!(
            ledger.acquire("build", "owner", &reservation("other"), 103),
            Err(Refusal::Capacity)
        );
    }
}

#[test]
fn restart_preserves_an_unknown_generation_and_releases_only_empty_reservations() {
    let database = Database::new();
    let mut ledger = database.open();
    let first = ledger
        .acquire("build", "owner", &reservation("expired"), 1)
        .unwrap();
    ledger.reconcile(&mut UnconfiguredProvider, 901).unwrap();
    let released = ledger.watch("build", "owner", (&first).into(), 0).unwrap();
    assert_eq!(released.handle.state, "released");
    let lease = ledger
        .acquire("build", "owner", &reservation("next"), 902)
        .unwrap();
    assert_ne!(lease.environment_id, first.environment_id);
    let id = (&lease).into();
    let mut provider = InterruptedProvider::default();
    let _ = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
        let _ = ledger.prepare("build", "owner", id, 903, &mut provider);
    }));
    provider.owner = Some(wocker::ledger::recovery::Identity {
        id: lease.environment_id,
        generation: lease.generation + 1,
    });
    ledger.reconcile(&mut provider, 904).unwrap();
    let watch = ledger.watch("build", "owner", id, 0).unwrap();
    assert_eq!(watch.handle.state, "quarantined");
    assert_eq!(
        watch.events.last().unwrap().reason.as_deref(),
        Some("ownership-unverified")
    );
    assert_eq!(provider.mutations, 0);
}
