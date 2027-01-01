# Titan

Titan runs approved workloads on a single Linux or Windows machine. The Rust broker reserves resources in SQLite and starts restricted processes through local operating system APIs. It needs no infrastructure account or remote machine manager.

**Experimental and private.** CPU-only batch execution was tested on both platforms. Two simultaneous private Linux displays passed [GTK and Tauri swap checks](docs/journal/2026-12-31-desktops.md). This requires a separately qualified image and delegated resources. Windows desktop and GPU requests are unavailable. Do not expose this service publicly. See the [security and release gates](docs/security.md).

## Run locally

1. Build with `cargo build --locked --bins`. Install the matching scripts together with the binaries under a trusted, unprivileged service account. Use 64-bit Python 3.11 or newer.
2. Copy the [example policy](examples/local.json) outside the checkout. Set the absolute paths, actor binding and host budgets. The store contains reviewed native executables named by lowercase SHA-256. List their hashes in the owner's allowlist.
3. Start `python -I scripts/service.py target/debug/titan-desktop /private/policy.json primary` from a trusted launcher. Use the appropriate Python executable on Linux. Send one JSON object per line over the private pipe. Start with the [local contract](docs/api/worker-v1.md). Use the same account and database for the [sweeper](scripts/desktop_sweep.py).
4. Keep the launcher, policy, database and build store inaccessible to payloads. A caller able to invoke the broker directly as its service account has operator privileges. Never give agents a shell as that account.

The standalone harness works offline. The optional Home connection shares one state projection with authorized clients. The QA scheduler owns placement, priorities and retry decisions.

## Route internal jobs

Use the [local workload controller](docs/api/controller-v1.md) for explicitly selected native jobs. Its private service supports capability requirements, FIFO admission, idempotent job keys, status, cancellation and results. Enable it only on a qualified machine. Clients without this opt-in keep their current route.

## Compatibility

`titan doctor` reports observations. `titan plan examples/job.json` and the Windows reservation pipe retain the [historical v1 preview](docs/api/environment-v1.md). They do not grant local execution. A [name change](docs/adr/003-titan.md) preserves repository and board bindings.

[Architecture](docs/codemaps/ARCHITECTURE.md) · [Implementation status](docs/plans/2026-12-29-titan.md) · [Host requirements](docs/hosts.md) · [Decision record](docs/adr/004-local-runtime.md)

Read the [guardrails](docs/guardrails.md) and [review responsibilities](docs/ownership.md) before opening a PR. Report public proposals through [GitHub Issues](https://github.com/yoStoobie/wocker/issues). Keep credentials, host details, private evidence and sensitive findings out of public issues.

Titan is licensed under the [Apache License 2.0](LICENSE).
