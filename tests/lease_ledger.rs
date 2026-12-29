use serde_json::{Value, json};
use std::path::PathBuf;
use std::sync::atomic::{AtomicUsize, Ordering};
use std::sync::{Arc, Barrier};
use wocker::broker::dispatch;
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
    let mut send = |sid: &str, request: &Value, recovered| {
        serde_json::to_value(dispatch(
            1,
            &serde_json::to_vec(request).unwrap(),
            Some(sid),
            &projects,
            recovered,
            Some(&mut ledger),
            100,
        ))
        .unwrap()
    };
    assert_eq!(send("outsider", &request, true)["code"], "FORBIDDEN");
    assert_eq!(send("owner", &request, false)["code"], "STARTING");
    let reply = send("owner", &request, true);
    assert_eq!(reply["code"], "OK");
    let target = json!({
        "environmentId":reply["handle"]["environmentId"],"generation":reply["handle"]["generation"]
    });
    let inspect = json!({"version":1,"operation":"inspect","project":"build","target":target});
    assert_eq!(send("owner", &inspect, true)["handle"], reply["handle"]);
    let denied = send("other", &inspect, true);
    assert_eq!(denied["code"], "LEASE_NOT_FOUND");
    assert!(denied.get("handle").is_none());
    let mut different = request;
    different["reservation"]["key"] = json!("other-key");
    let refused = send("other", &different, true);
    assert_eq!(refused["code"], "CAPACITY_UNAVAILABLE");
    assert_eq!(refused["retryable"], true);
}
