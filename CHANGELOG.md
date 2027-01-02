# Changelog

## Unreleased

### Changed

- Added fixed-image Linux batch Spaces with generation checks, replacement, teardown receipts and cleanup reconciliation.

- Support direct single-file Node tests and line-table debug information for Cargo test sessions. Skip remaining probes after a worker fails a required tool check during Cargo dispatch.
- Stop timed-out build steps and their process groups, isolate Node compilation caches and compare warm Cargo outputs against bounded in-memory snapshots.
- Stage a pinned offline Cargo audit tool and RustSec snapshot, and create private Windows browser profile directories for approved jobs.
- Verify pinned MSVC and Windows SDK files and test linking in the private build environment.
- Admit approved Node jobs with pinned Node and pnpm probes, isolated copies of offline dependency caches and per-worker preflight diagnostics.
- Check Node and Cargo against verified bytes, overlap warm Cargo checks, resolve Windows PowerShell and preserve Unix executable permissions.
- Run reviewed locked Cargo test jobs through Rust and reuse verified build artifacts across separately admitted jobs in one local worker session.
- Avoid hashing hard-linked Cargo outputs twice in one pass and reserve parallel readers for large inputs.

- Reduce native dispatch overhead by reusing pinned compiler probe output during worker matching and loading sandbox dependencies only for execution.
- Keep native brokers warm and let compatible test suites share a disposable lease with separate case selections and verified results.
- Overlap native preflight checks, verify staged bytes through the original file handle and wake the scheduler on completion. Status and result reads no longer reserve a controller writer.
- Trusted Windows Rust fleet jobs can schedule one or two builds using worker availability and matching Cargo outputs. They use stable workspaces and verified sccache snapshots. Operators can enable automatic refresh from a trusted publisher and preserve Cargo debug outputs per worker and source tree. The standalone library launcher supports a pinned wrapper and reports the passing cases.

- Match local jobs to authorized workers using live tool probes, resource requirements, availability and expiry. Registered build workers now need per-worker pins and controller ledger version two.

- Added owner-scoped build preflight for pinned Cargo, Rust, the host standard library and cargo-deny.

- Added same-lease atomic rename and file replacement to the Rust scratch client, supervisor and readiness probe.

- Titan now dispatches the oldest runnable job, distinguishes heartbeat from queue progress and recovers confirmed releases after an interruption. See [controller operations](docs/api/controller-v1.md#operations-and-recovery).

- Renamed Wocker to Titan. Use `titan` and `titan-desktop`. See [upgrade instructions](docs/adr/003-titan.md) before changing the Windows service.

### Added

- Report enrollment, availability and attempt eligibility through the dispatch-disabled QA observer.

- Opt into shared Rust test executables and worker-local Cargo dependency reuse independently with [the Windows QA build recipe](docs/api/controller-v1.md#windows-qa-fleet-recipe).

- Provide quota-enforced temporary files for approved Rust suites, verify file operations before running tests and distinguish setup, test and coverage failures.

- Inspect worker requirements, run approved dependency probes and verify up to 100 selected Rust tests from one registered binary.

- Run up to eight approved programs in order under one local lease and retrieve per-case results. Linux x86-64 supports bounded glibc test threads.

- Added a two-version Tauri fixture and Linux rendered-frame pressure test.
- Added the opt-in workload controller, private metrics and an explicit worker route for internal clients.

- Added local Linux and Windows restricted batch execution, a private service interface, scheduler adapter, workspace persistence, security regressions and pressure fixtures. Experimental Linux graphical support includes private X displays, explicit focus for single-window applications and a GDK screen capture option.

- Retained the historical bootstrap framing tests after retiring the remote guest executable.

- Added broker conformance checks for authorization, retries, startup recovery and provider write counts.

- Added broker restart reconciliation and an ordered, ownership-checked lease event stream.

- Added durable SQLite lease reservations, idempotent replay, and ownership-checked inspection.

- Added a local Windows broker status endpoint with named-pipe authentication and project authorization.

- Added dry-run placement previews with resource costs and stable refusal codes.
- Added the read-only Rust CLI and a synthetic Windows host report.
- Added sample profiles for clean desktops, WebView2 development and trusted headless commands.
- Documented Windows host qualification and per-mode pilot blockers.
- Defined design targets for disposable Windows desktops, headless containers, persistent development volumes and a staged QA fleet pilot.
- Added contributor guidance and the Apache License 2.0.
- Defined a repeatable QA demand comparison that accounts for sleeping workers and missing timing evidence.
