# ADR 005 · Opt-in local workload routing

Build workers accept owner-scoped recipe identifiers. An operator approves source bytes, command arguments and offline dependencies together. Keep native sandbox leases separate from trusted builds. Publish only immutable cache seeds and throw away each writable copy.

Pending maintainer review.

Keep QA observations in a separate enrollment map. The worker can compare a scheduler attempt against an expiring inventory snapshot without opening a ledger or entering local admission. A proposed lease key names the immutable inputs and qualification. It grants no execution authority. See [QA observation](../api/worker-v1.md#qa-observation).

A client submits a stable, owner-scoped key, an approved digest or ordered batch and capability requirements over the existing private service. The [controller contract](../api/controller-v1.md) applies equally to standalone tools and connected services. Keep machine placement and remote credentials outside the controller. Use local, profile-bound execution slots behind a FIFO. The broker remains the only lease and workload authority. Run fixed, digest-pinned tool probes on the build worker before invoking its trusted build function. Keep the executable search path private to prevent an undeclared plugin from satisfying a requirement.

Keep worker-specific pins local to each executor. Recheck the queue head against current policy before charging a lease. A synchronous build reserves a worker with a durable claim. Its private output stays with the caller. An interrupted build blocks reuse until reconciliation.

Keep a separate private queue ledger and a single dispatcher lock. Persist the dispatch claim before contacting the broker. A crash can leave the effect unknown. Hold the worker and require reconciliation in this case. A known unsuccessful program exit is a completed invocation. The caller can retrieve its result.

Use one lease only for an explicit submission from one actor. Never merge queued requests. Store the ordered digest list as JSON in the existing text field while preserving legacy single digests. Drain before a downgrade. After broker export, read the bounded sequence range from the released ticket using a read-only connection scoped to its owner and lease. Match the final payload with the broker receipt. A missing result remains unconfirmed.

Separate read-only inspection from mandatory checks at execution. Keep legacy capability lists valid. For requests with probes or a catalog, pin the probe digests and ordered catalog hash alongside the requirements. Refuse changed policy. Discovery uses the same restricted runtime as the payload and its evidence precedes the case results. Never interpret a zero exit as proof of suite completeness.

Use [brokered scratch](../api/scratch.md) for approved clients where unprivileged directory quotas are unavailable. Give each invocation a private request channel and a hard aggregate allowance. Keep the original native file restrictions. Serialize rename with writes and use a single native replacement within one private root. Copying and then deleting would expose partial contents and require additional quota. A per-file maximum cannot enforce a sum. On Windows, [FSRM directory quotas](https://learn.microsoft.com/en-us/windows-server/storage/fsrm/quota-management) require a server feature. On Linux the ability to create a [bounded tmpfs](https://man7.org/linux/man-pages/man5/tmpfs.5.html) depends on host mount policy. Neither is assumed.

Record operational durations and available resource counters separately from evidence. Never copy application output into measurement data. Enable the new route explicitly for each client or attempt, and preserve the previous route for existing clients. A shared fleet rollout needs its own authorization.
