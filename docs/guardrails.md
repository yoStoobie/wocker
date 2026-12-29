# Guardrails

## Public repository

Use synthetic examples. Keep machine inventories, operator configuration, private board bindings, access material, screenshots, guest disks and QA evidence outside the public tree. Never read or commit local environment files or credentials. Never distribute a Windows image or activation material here. Review the staged file list and actual diff before publication.

## Boundaries

Treat workspace archives, test binaries and results as untrusted. Authenticate clients, check project ownership and enforce quotas before privileged actions. Never run guest preparation on the broker. Restrict process isolation to approved trusted workloads. Never expose a host runtime socket to a guest.

Require maintainer review for changes to CI, deployment, authentication, isolation, network policies, public contracts, dependencies, migrations, test deletion and these guardrails. Record breaking decisions in an ADR. Use immutable, ordered migrations and verify upgrade and recovery against a copy. Preserve uncertain leases and evidence. Removing persistent data requires an explicit operator decision.

## Verification

Inspect exact dependencies, provenance, versions, install hooks, transitive dependencies and current advisories before adoption. Pin versions, commit lockfiles and record review gaps. Keep generated output under ignored paths. Do not run arbitrary PR code on a privileged host.

For requested checks or a required gate, use `codebaseiq diff-impact --base <ref> --json` and affected references to select tests. Without an index, document coverage gaps and use path-based review. For docs, inspect links, examples and consistency. For provider code, include the shared contract and only affected provider cases. For worker changes include the lease, evidence and cancellation cases. Run Windows integration on an approved disposable host. Reuse passes while inputs match. Store the checked revision, environment and evidence pointer privately.

Log timestamp, level, operation, request ID, lease, provider and outcome. Redact secrets, personal data, payloads and command output by default. Watch for files above 300 lines and remove unused paths. Revisit project health after major structural changes.
