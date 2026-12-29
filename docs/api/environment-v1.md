# Environment contract v1

Design draft. These operations are the acceptance target for providers. No endpoint ships yet.

## Request

The [starter catalog](../../examples/profiles.json) contains synthetic digests for dry runs only. Before live use an operator must approve the media and licensing, verify each digest and publish a new immutable revision. Only the operator can authorize trusted workloads for process isolation.

The caller identifies the project, attempt and idempotency key. The broker authenticates the caller independently and checks project membership. Profile references resolve through an operator-controlled catalog. The requested minimum isolation is a hard constraint.

```json
{
  "version": 1,
  "project": "example",
  "attempt": "install-42",
  "key": "install-42.1",
  "profile": "win11-webview",
  "workload": "desktop",
  "isolation": "machine",
  "lifetime": "disposable",
  "cpu": 2,
  "memoryMiB": 6144,
  "scratchMiB": 12288,
  "network": "offline",
  "volumes": [],
  "timeoutSeconds": 900
}
```

| Workload | Allowed isolation | Image family | Readiness |
| --- | --- | --- | --- |
| desktop | machine | Generalized Windows guest | Guest agent plus signed-in interactive session and UI probe |
| headless | machine | Generalized Windows guest | Guest agent and required tools |
| headless | hypervisor | Windows OCI | Isolated container and command probe |
| headless | process | Windows OCI | Compatible kernel and command probe, trusted workloads only |

Reject incompatible combinations before reserving capacity. Do not switch modes or substitute another image on failure. An operator can publish separate realizations of the same logical profile for different providers. Record the selected immutable digest, OS build, provider version, toolchain, trust policy and resource limits with each attempt. Reuse requires a match on all execution inputs, including source and command.

## Operations

| Operation | Successful response | Invariant |
| --- | --- | --- |
| Probe | Provider ID, API versions, features, limits, health and observation time | Expired observations cannot admit work |
| Resolve | Immutable plan, budget and rejection reasons | No side effects or host paths from callers |
| Acquire | Environment ID, generation, lease expiry and state | Identical replay returns the original handle. Conflicting key reuse fails |
| Inspect / Watch | State, last transition, event sequence, readiness details | Resume after a cursor or fetch current state on a gap |
| Stage | Verified workspace digest | Reject traversal, links outside the root and expanded size overruns |
| Exec | Execution ID and bounded event stream, then exit code or infrastructure error | At most one execution per execution key. Ambiguous starts require reconciliation |
| Attach | Short-lived connection for authorized developer sessions | Observe-only during unattended UI tests |
| Cancel | Cancellation receipt | Stop the process tree and verify termination |
| Collect | Immutable result digest, declared files, sizes and hashes | Separate test failure from export failure |
| Release | Cleanup receipt or quarantine reason | Preserve output spool and named volumes |
| Reconcile | Observed ownership and next recovery action | Unknown resources are never deleted |

Execution payloads carry an execution key, executable and argument array or an explicit shell plus script, workspace-relative working directory, approved environment values and deadline. Pass secrets through short-lived references. The broker never executes a guest command locally. Use an authenticated local pipe for the client. Keep provider handles private to the broker. Feature negotiation precedes any mutation.

## Lifecycle

### Guest bootstrap probe

Build `wocker` and `guest` with Cargo on Windows. The operator registers Hyper-V socket service GUID `6efb30b7-54d3-4314-a7c5-94af852a6671` on the host using [Microsoft's integration service setup](https://learn.microsoft.com/en-us/windows-server/virtualization/hyper-v/make-integration-service). This probe requires a Hyper-V host and a live Windows child.

For one lease, the trusted provisioner places a private JSON bootstrap file on each endpoint with `environmentId`, `generation`, `child` (the Hyper-V VM GUID) and `credential` (a fresh 32-byte random token encoded as 64 hex characters). Restrict file access to the endpoint accounts and place the guest copy only in the specialized child. Run `wocker guest-probe <bootstrap-file>` on the host and `guest <bootstrap-file>` in the child. Each endpoint consumes its token file. A failed exchange after consumption requires a fresh provisioned token.

The host checks the VM ID from the socket rather than relying on the message's child field. A guest tool report applies only while the connection is open. Desktop readiness stays unknown. A disconnect or deadline invalidates the tool report. The probe does not accept guest commands or expose token values in output.

### Local broker status

The Windows service accepts a v1 JSON message with `version`, `project` and `operation` fields. The supported operation is `status`. The server derives the caller SID from the pipe client token and checks it against the project membership policy. The response includes a server-generated request ID, a code, service liveness and provider readiness. During recovery, authorized callers receive `STARTING` with liveness true and provider readiness false. Missing or out-of-project identities receive `FORBIDDEN`. Other operations return `UNSUPPORTED_OPERATION`. Status responses contain no provider handles.

Run Wocker as an own-process Windows service named `Wocker` under LocalSystem using `wocker.exe broker-service <absolute-policy-path>`. The JSON policy file maps project names to arrays of Windows user SIDs. Place the service binary, policy and its sibling SQLite file in directories writable only by administrators and SYSTEM. Restart the service after policy changes. Use `wocker broker-status PROJECT` from an allowed user's session. The pipe rejects remote connections, caps messages at 4 KiB and limits each read to two seconds. The service writes request IDs and response codes to the Windows Application log.

`wocker broker-request FILE` sends a v1 request to the same authenticated pipe. For `acquire`, supply a `reservation` with `attempt`, `key` and a `budget` with `cpu`, `memoryMiB` and `scratchMiB`. For `inspect`, supply a `target` with `environmentId` and `generation`. Identical replay within the same project and caller returns the stored handle. Changed inputs under that key return `IDEMPOTENCY_CONFLICT`. Expired or mismatched generations return `STALE_LEASE`. Inspection checks both project and owner before returning a handle.

The preview ledger reserves one logical slot for 900 seconds. An occupied slot returns retryable `CAPACITY_UNAVAILABLE`. Startup releases an expired reservation that has no provider intent. An uncertain or known provider resource retains its slot. The preview reports provider readiness as false until an adapter supports preparation.

`prepare` accepts the same lease target as inspection. After checking ownership, expiry and provider capability, the broker commits preparation intent in SQLite before calling the provider. It records the provider outcome and the resulting state event in a second transaction. Startup observes unfinished intents before accepting reservations. Exact ID and generation evidence confirms ownership. An absent, uncertain, expired or differently owned resource is quarantined with its evidence and retains the slot. The broker does not replay the preparation call during recovery.

`watch` accepts the same target and an optional `after` sequence. It returns up to 16 events in order, with a cursor for the next request. An unknown cursor returns the current handle with `reset` set and a fresh cursor. Both operations use the authenticated owner and keep provider resource identifiers private.

```text
reserved -> preparing -> ready -> running -> collecting -> releasing -> released
                             \-> stopped -> ready  (developer mode only)
```

Cancel, timeout or failure from any live state enters termination and collection when safe. An uncertain owner, liveness or upload state blocks reuse. Persist intent before each external mutation, reconcile by environment ID and generation after restart, and fence stale handles. A durable local evidence copy permits guest disposal before remote acknowledgement. Retain the spool until acknowledgement and apply backpressure when space is low.

Only explicitly persistent developer environments may stop and restart with the same private disk. Reset requires confirmation, preserves selected named volumes and creates a fresh generation. A QA lease is single-use. Prewarmed capacity must be clean and unassigned.

## Errors and compatibility

The local preview accepts offline disposable jobs with empty volumes. It requires an exact profile and isolation match. Process isolation additionally requires a trusted project in the catalog and a matching host build. These checks support planning only. The broker must authenticate and authorize execution independently.

| Preview code | Meaning |
| --- | --- |
| `OK` | The request fits the observed host for this dry run |
| `UNSUPPORTED_VERSION` | Job, catalog or probe API major differs from v1 |
| `STALE_PROBE` | Missing clock, future observation or observation older than 60 seconds |
| `HOST_PATH` | Host path in an identifier, hostPath field or volume |
| `ISOLATION_MISMATCH`, `UNSUPPORTED_COMBINATION`, `TRUST_REQUIRED` | Correct the request or obtain an authorized profile |
| `UNKNOWN_PROFILE`, `INVALID_CATALOG`, `INVALID_REQUEST` | Check the input format and profile metadata |
| `REQUEST_UNREADABLE`, `CATALOG_UNREADABLE` | Check read access and UTF-8 encoding |
| `LIMIT_EXCEEDED`, `CAPACITY_UNAVAILABLE` | Profile ceiling exceeded or insufficient verified resources |
| `MODE_UNAVAILABLE`, `INCOMPATIBLE_HOST` | Host lacks qualification, supported isolation, architecture or build |

Return a stable code, operation, request ID, retryability, safe detail and affected resource. Distinguish invalid requests, forbidden access, unsupported profiles, unavailable capacity, failed readiness, timeout, lost lease, failed export and uncertain cleanup. Retry temporary capacity errors through the scheduler. Never replay an ambiguous command automatically. Reject unknown major versions and unsupported required fields. Add optional fields compatibly and document breaking changes in an ADR.
