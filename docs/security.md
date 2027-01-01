# Security and public release gate

**Private evaluation only. Public exposure is blocked.** The scoped regressions below provide functional evidence. They cannot replace the independent assessment required before public service.

## Scratch review

Before releasing [brokered scratch](api/scratch.md), review path normalization, filesystem aliases, service-owned parent permissions, stream framing, failed writes, concurrent leases and crash recovery on each OS. Exercise a quota refusal while sibling files remain private. Do not grant host temp access or share a scratch root. The client handles a limited filesystem API and requires trusted source review. Failure classification based on captured output is diagnostic and cannot confer authorization.

## Threat model

Treat workload code, output, graphical sessions, callers, stale credentials and concurrent requests as untrusted inputs. Protect sibling state, control authority, host files, credentials, availability and evidence. The OS kernel, trusted launcher, service identity, policy, approved binary store and protected database are trusted. A user with interactive access as the service identity can bypass the launcher. Do not grant it to workers. Do not accept arbitrary executables or unreviewed contributions.

1. Use an unprivileged service account with private directories, service-owned pipes and a trusted PATH. Restrict policy modification, database, runtime, Python installation and store access. On Windows isolate profile directories and deny unrelated package access. Keep secrets out of state and stdout.
2. Derive actors from the authenticated local transport. Home validates current permissions for every connected command. Re-read policy on each request. Remove or expire mappings to deny new actions. No public listener is included. Revocation cannot undo an action already dispatched. Reconcile active sessions before assigning another controller.
3. Bind a workspace to project and stable principal, an execution to a fresh key and mutations to the current controller. Require a current sequence for launch and input. Reserve under a SQLite immediate transaction. Retain reservations after ambiguous results.
4. Limit approved executable sizes, state, output and concurrent grants. Require operator-managed filesystem quotas, memory headroom and evidence retention. Treat exported bytes as data. Never evaluate them as commands.
5. Disable unsupported capabilities. In particular, do not route to a shared desktop, expose a runtime socket, enable a network exception or temporarily grant administrator privileges to pass a test.

## Regression evidence

- [Native probe](../tests/fixtures/native_probe.rs) and [direct harness](../tests/native_direct.py) check an ordinary synthetic sibling directory, missing credential canary, child creation, non-administrative execution and a private loopback listener. The Windows probe checks AppContainer and elevation tokens. The Linux probe checks restricted filesystem and socket access.
- [Native lifecycle](../tests/native_runtime.py) exercises two simultaneous leases, a third queued, allowlist refusals, revocation, handoff restrictions, persistent state across fresh runs, disposable cleanup and bounded allocation pressure.
- [Service checks](../tests/service_security.py) cover identity source, control transfer, expiry, sweep, reassignment, restart and retained capacity after ambiguity. [Home checks](../tests/home_contract.py) verify principal-specific projection and an upgraded database copy.

Keep logs, hashes and host identifiers private. Document pass, failure, timing and gaps separately for each platform. Do not claim an untested OS, display, isolation policy or device.

## Recovery

Stop admissions, preserve the ledger and evidence and identify the affected account and private root. Correlate ticket, sequence, timestamps, retained state and OS resources. A pending intent is never replayed. Run the sweeper after initialization. Unconfirmed operations older than one hour are quarantined. A revoked controller requires operator reconciliation. Never delete a retained workspace or reassign a directory to clear a queue. Restore only matched backups under review. No automatic migration from earlier infrastructure backends is supported.

## Required before public service

Obtain separate independent professional security assessment of both operating systems and the connected and standalone trust boundaries. Include authorization and immediate revocation, sibling process and file access, host metadata, networking in both directions, Win32k and AppContainer behavior, credential and display isolation, native package provenance, output integrity, concurrent resource exhaustion, quotas, data retention and crash cleanup. Require written findings, remediation, independent retest and maintainer sign-off. Repeat after relevant boundary changes.

The [private GTK and Tauri checks](journal/2026-12-31-desktops.md) exercised two independent software displays and a synthetic outer listener on an offline Linux system. They only establish behavior for that trusted fixture. Require an updated image, dependency review and new evidence before expanding access.

Currently unqualified areas include hostile workloads, complete network policy and metadata confidentiality, service account deployment, general graphical isolation, Windows interactive support, untrusted or third-party application swaps, whole filesystem persistence, storage exhaustion, interruption during native launch, OS-level memory guarantees for batch execution and GPU isolation. Do not enable these for public users.
