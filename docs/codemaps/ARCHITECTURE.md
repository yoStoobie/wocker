# Titan architecture

The [Space binding](../../src/bin/desktop/space.rs) checks fixed batch policy, ownership and generations inside broker transactions. The [driver](../../src/bin/desktop/driver.rs) checks the private reply from the [native provider](../../scripts/local.py). The [sweeper](../../scripts/desktop_sweep.py) carries the handle through polling and expiry.

The [QA observer](../../scripts/observation.py) evaluates one explicitly enrolled candidate through the private service. Its inventory is separate from the dispatch registry. It returns advisory readiness and a proposed lease key without opening either ledger.

The full job runner chooses fixed test arguments for approved single-file Node recipes. The Cargo worker passes the optional test debug profile to the native runner through its private environment.

The trusted build runner uses native_windows.build_step to launch directly in a Windows job with kill-on-close. POSIX steps start in fresh process groups. The Cargo worker retains at most 64 MiB of large target contents for exact comparison during warm runs and verifies remaining files by digest.

The [trusted job runner](../../scripts/full_job.py) resolves an owner-approved recipe through the controller, routes pinned tools, checks archives, verifies optional Windows SDK pins, publishes a verified private cache seed and runs fixed Node steps on the supervised worker. The [offline audit adapter](../../src/bin/deny.rs) restricts plugin arguments and delegates to the pinned worker executable. Browser jobs use disposable Windows profile directories.

The Cargo verifier groups hard links by filesystem and file identity during a single scan. The manifest associates the resulting digest with each path. No digest survives as a substitute for reading a file during the next scan.

The local [Cargo worker](../../scripts/cargo_worker.py) uses the existing build claim before calling [Rust test execution](../../src/cargo_worker.rs). One reviewed workspace and actor own the session. Cargo handles compilation and dependency fingerprints. The worker verifies the retained target contents between jobs and the Rust process checks harness summaries.

The [tool checker](../../scripts/build_tools.py) shares short-lived version and library path observations only during [worker matching](../../scripts/routing.py). The broker starts the standard-library provider named local.py without Python site initialization. The [provider](../../scripts/local.py) defers execution imports until it needs them.

The [controller](../../scripts/controller.py) owns a broker pipe per active executor thread. The [driver](../../src/bin/desktop/driver.rs) reuses a local provider only within one disposable batch lease. The broker reloads actor policy per frame and the provider checks workspace cleanliness between restricted child processes.

The controller overlaps [input verification](../../scripts/preflight.py) with final tool checks and wakes on the first completed dispatch. Read operations use deferred transactions on the current schema. Migration and claim updates still take the writer reservation.

The [QA recipe](../../scripts/qa_rust.py) transports a pinned test executable between Windows workers through controller evidence and a verified consumer snapshot. The [worker entry point](../../scripts/qa_rust_worker.py) uses the same build gate as local Rust preparation.

The trusted QA launcher invokes [Rust preparation](../../scripts/rust_cache.py) through the controller build gate. It publishes immutable executables on shared storage and stages verified copies into the local digest store. [ADR 009](../adr/009-rust-cache.md) separates private Cargo state from fleet reads.

The [Windows Rust launcher](../../scripts/windows_rust.py) and [library launcher](../../scripts/cached_cargo.py) use controller admission and the [tool gate](../../scripts/build_tools.py). The [snapshot helper](../../scripts/rust_snapshot.py) verifies and stages immutable compiler objects and advances the private index after publisher review. Fleet jobs own their local daemon and can persist debug outputs per tree. See [ADR 008](../adr/008-compiler-cache.md).

The [controller recovery checks](../../scripts/reliability.py) read broker records and resource charges without changing broker state. The dispatcher owns the queue, its exclusive lock and a heartbeat beside it. Admission waits run independently for each logical worker. See the [operator contract](../api/controller-v1.md) and [recovery decision](../adr/006-controller-recovery.md).

The [standalone service](../../scripts/service.py), [Home projection](../../scripts/home.py) and [worker](../../scripts/desktop_worker.py) use the [local broker](../../src/bin/desktop/main.rs). The [admission transaction](../../src/bin/desktop/admission.rs) binds each attempt to a stable project and principal, charges quotas and persists intent before calling the [driver](../../src/bin/desktop/driver.rs). The [ledger](../../migrations/desktop/0001.sql) and [workspace index](../../migrations/desktop/0002.sql) preserve evidence and ownership between runs.

The [local controller](../../scripts/controller.py) accepts opt-in submissions through the service or Home. The [local matcher](../../scripts/routing.py) checks worker profiles, reservations and tool pins before dispatch. The [build worker gate](../../scripts/build_tools.py) verifies pinned tools before local compilation. Its [private ledger](../../migrations/controller/0001.sql) holds request identity, FIFO claims, execution state and counters. Each eligible logical worker obtains a lease from the same Rust broker. Ordered batches reuse the lease and read per-sequence results from released broker evidence after authorization. The [preflight module](../../scripts/preflight.py) checks approved inputs, constructs restricted libtest selections and verifies results. [ADR 005](../adr/005-workload-controller.md) covers interruption and ownership.

The [runtime](../../scripts/local.py) stages an approved digest and dispatches to [Linux](../../scripts/native_linux.py) or [Windows](../../scripts/native_windows.py). The [scratch supervisor](../../scripts/scratch.py) serves the [Rust client](../../sdk/scratch.rs) through private pipes, resolves both rename paths inside the lease and checks real operations from the [probe](../../sdk/probe.rs). The [Linux display supervisor](../../scripts/private_display.py) requires a delegated cgroup and starts a [private graphical session](../../scripts/interactive.py). The [sweeper](../../scripts/desktop_sweep.py) handles queue and expiry. The [security model](../security.md) defines the limitations.

The separate [preview CLI](../../src/main.rs), [Windows pipe](../../src/broker/windows.rs) and [preview ledger](../../src/ledger.rs) retain compatibility only. They do not launch workloads. See [the local service contract](../api/worker-v1.md).
