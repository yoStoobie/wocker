# ADR 009 Rust test cache ownership

Proposed for maintainer review on 2027-01-01. Extends [ADR 005](005-workload-controller.md).

## Context

Independent QA machines can compile identical test suites. Local build claims track attempts and cannot replay private callback output.

## Decision

Keep the controller claim per attempt. Use a separate shared directory per trusted owner for immutable binaries. Partition by owner, host OS and architecture, recipe including image, target and environment, tool hashes and lockfile. Include staged source contents, paths and modes in the binary key. Publish after compilation by atomic rename under an exclusive directory claim. Let Cargo determine freshness in a separate private target directory per compatibility group under a single writer.

## Consequences

Binary key version 2 publishes an input identity and output digest together in a binding file. A reader rejects a misplaced entry or a substituted file even if its filename matches its own digest. The first lookup after upgrade misses older binaries. Cargo dependency directories retain their original keys. Only authorized builders may write bindings and binaries.

Windows QA uses the existing controller evidence store as a transport. A producer publishes once and a consumer names the receipt and approved digest explicitly. No worker needs the controller credentials of another worker. The submitting client transfers the executable again for each consumer. Compare that transfer cost against saved compilation time before adopting this path for small suites.

Compatible workers need consistent mounts and reviewed input identities. A digest detects damaged bytes. Storage permissions establish publisher trust. Runtime policy still controls execution. Omit both flags to stop reuse without deleting data or changing the broker.
