# ADR 008 Compiler caching for trusted Rust jobs

Proposed for maintainer review on 1 January 2027. Extends [ADR 005](005-workload-controller.md).

## Context

Parallel Cargo jobs can contend on one target directory. Fresh targets avoid that contention but repeatedly compile shared dependencies.

## Decision

Use the same stable workspace key for a project's trusted Windows Rust jobs across workers. Keep one job per worker and a private Cargo target on each. The controller admits an authorized worker and distributes the operator-approved snapshot on demand. Verify the digest before publishing a replica and again inside the job. Run the pinned daemon only for the job. Leave native leases and unrelated routes unchanged.

## Consequences

Only trusted publishers can supply objects. Read-only replicas do not publish local misses. A private index can advance after a trusted revision passes fleet review. A failed transfer leaves private staging data for operator inspection. Keep debug outputs outside disposable workspaces, local to the worker and scoped by project workspace, compiler and source tree. Reconcile storage usage and retire old generations separately. A cache hit establishes no test outcome. The daemon port requires an isolated trusted guest.
