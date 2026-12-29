# Wocker

**Disposable Windows environments for desktop development and QA.**

Wocker is a proposed Windows service, CLI and desktop app. The goal is to test an installer on a clean Windows desktop, collect evidence, discard the changes and repeat without building a permanent machine for every test.

**Status · Design stage.** This repository contains the plan and contracts. There is no executable, installer or published Windows image yet.

[Implementation plan](docs/plans/2026-12-29-wocker.md) · [Architecture](docs/codemaps/ARCHITECTURE.md) · [Provider contract](docs/api/environment-v1.md) · [Decision record](docs/adr/001-runtime-providers.md)

## Planned stack

The Windows service and CLI will use Rust and Cargo. SQLite will store leases and image metadata on each host. The desktop client will use Tauri, React, TypeScript and pnpm. Both clients will use the same broker so a new runtime can serve existing workflows.

## Pick the environment by workload

Before selecting a machine, check [host eligibility and pilot gaps](docs/hosts.md).

| I need to… | Planned environment | What survives |
| --- | --- | --- |
| Test install, upgrade, reboot or uninstall | Disposable Hyper-V desktop with a signed-in user | Declared results, logs and approved captures |
| Work on a desktop app over several days | Persistent Hyper-V desktop | Private system disk until reset, named volumes across resets |
| Build or run a trusted command | Process-isolated Windows container on a compatible host | Declared outputs and approved caches |
| Run a headless tool with a separate kernel | Hyper-V-isolated Windows container | Declared outputs |

Windows containers [cannot provide an interactive desktop](https://learn.microsoft.com/en-us/virtualization/windowscontainers/quick-start/lift-shift-to-containers). Each concurrent desktop needs its own running guest. The proposed design shares immutable base disks and gives each guest a private writable layer.

## How a QA run would work

1. The existing scheduler assigns a job to an eligible worker.
2. The worker asks Wocker for a clean environment with the required OS, tools, resources and isolation.
3. Wocker verifies readiness, stages the workspace and runs preparation and tests inside that environment.
4. The worker receives the exit status, logs and verified artifacts. Wocker releases the environment after results are safe.
5. The next job starts from a clean baseline. A failed cleanup quarantines the slot.

A fleet can start with one slot. More slots require measured spare capacity. The [pilot criteria](docs/plans/2026-12-29-wocker.md#capacity-and-decision-gates) cover queue time, active guests, storage and failure recovery.

## Explore or contribute

```powershell
git clone https://github.com/yoStoobie/wocker.git
Set-Location wocker
Get-Content docs/plans/2026-12-29-wocker.md
.\scripts\check-docs.ps1
```

The PowerShell check validates local documentation links and the example request. No dependencies, environment variables or elevated permissions are needed to read the design. Build, run and application test commands will arrive with the first runnable milestone. Use [GitHub Issues](https://github.com/yoStoobie/wocker/issues) for public proposals. A useful example includes the workload, whether it needs an interactive desktop or a reboot, and what data must persist.

Read the [guardrails](docs/guardrails.md) and [review responsibilities](docs/ownership.md) before opening a PR. Include the reason for the change, how to verify it, a plan link and a [changelog](CHANGELOG.md) entry. Keep private infrastructure, VM disks, product keys and real QA evidence out of public issues and commits.

## License

Wocker is licensed under the [Apache License 2.0](LICENSE). Bring your own authorized Windows images and licenses.
