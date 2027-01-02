# Local sandbox contract

The trusted launcher fixes the account, actor name, policy and binary. [The service](../../scripts/service.py) reads newline-delimited JSON over a private standard input pipe. The service checks the current policy. Execution operations invoke the Rust broker. Optional work operations use the [workload controller](controller-v1.md). The actor comes from the launcher. A request cannot select an identity, driver, path or command. Never expose the raw process to an untrusted caller. The synchronous endpoint serves one actor. Use independent service processes sharing the same SQLite database for concurrent callers.

## Disposable Spaces

On a qualified non-root Linux x86-64 host, add a dedicated batch profile with a `fixed` object. Set `os` to `linux`, `isolation` to `landlock` and `digest` to the lowercase SHA-256 of one reviewed executable in the owner's allowlist and private store. Use the [native provider](../../scripts/local.py) with the [host prerequisites](../hosts.md). Keep the root, ledger, runtime and actor mapping stable. No VM or container daemon is needed.

1. Send `{"op":"acquire","key":"build-01","profile":"fixed"}`. Omit volumes. Keep the returned receipt. Its only fields are `space`, `generation`, `os`, `image` (the digest) and `teardown`. Treat the generation as opaque. The enclosing response can contain private workload output.
2. Include the returned `space` and `generation` with that key on every following operation. Poll while queued. Once ready, use `run` with the current sequence and the exact digest. Arguments, handoff, other images and persistent storage are unavailable. Export before release or cancel to discard. A heartbeat extends a ready lease. Run the [sweeper](../../scripts/desktop_sweep.py) periodically for expiry.
3. Check teardown via status. `pending` means cleanup has not been confirmed. `confirmed` means the provider reported removal. `unprovisioned` means no sandbox was allocated. `held` retains capacity. For a quarantined destroy, investigate unexpected contents and retry with `reconcile` using the same handle. The provider removes only its own known files. Other uncertain actions require operator investigation.
4. After release, acquire with a fresh key, the same profile and the previous Space and generation. Only the current controller can replace it. Use the returned generation from then on. An identical acquisition retry uses the original request fields. Replacing compute does not copy data.

## Standalone

```json
{"op":"acquire","key":"run-01","profile":"local","volume":"work"}
```

Omit volume for a disposable run. Keys and volume names accept 1–96 ASCII letters, digits, hyphens or underscores. One project/principal pair owns each workspace. An actor is a trusted mapping to that pair. Removing it revokes new commands. Optional expires entries are absolute Unix milliseconds. Change policies atomically. Do not reuse actor IDs. Use a separate ledger and root for the local runtime. Keep prior backend records offline for reviewed recovery.

- Read status or poll with the key. Poll starts the FIFO head when the node and owner budgets permit. Ready means a reservation is provisioned. For batch execution the restricted process exists only during run. Check the result exit code separately.
- Send run with key, sequence from the latest response and digest. Only allowlisted native executables run. The child receives the previous bounded text under TITAN_STATE. A successful process replaces persistent state with up to 8192 bytes from stdout. Do not send secrets. Export retrieves the latest durable result. Release requires export for disposable runs. Cancel or expiry terminates a ready lease without client acknowledgement.
- Stop or release preserves a named workspace. Reacquire its volume with a new key under the same principal. Two independent actors cannot activate the same volume concurrently. A sibling principal using the same name gets a different workspace.
- Heartbeat renews a ready lease. Disconnect enters bounded grace. Connect probes a retained session. Handoff names another authorized target actor for the same owner. Only the controller can send actions. Recheck status after each operation. Never retry a command with an unknown outcome.
- Burst requests the approved maximum. Reclaim requests the floor. Check chargeMiB. A queued request blocks new bursts. GPU profiles fail closed. Host budgets count slots, logical CPUs, MiB of charged memory and MiB of reserved storage. Keep physical headroom outside the policy.
- The experimental Linux desktop profile accepts swap with sequence and digest, screen with sequence, and input with sequence and target. Target is a JSON string encoding a coordinate pair or short text. Screen returns a scaled base64 PNG. Stop retains only the UTF-8 state file under TITAN_VOLUME, limited to 8192 bytes. The surrounding scratch directory is disposable.
- Run `python -I scripts/desktop_sweep.py BINARY CONFIG` on startup after database initialization and periodically. It polls waiting requests and expires abandoned leases. Unconfirmed operations retain capacity. Reconcile revoked or missing controllers manually. Quarantine an interrupted operation after one hour. See [recovery](../security.md).

## Home attachment

The standalone local harness must start and run without a Lyra sign-in or a reachable Home service. Local-only state stays in its explicit local scope. Connecting a service does not transfer ownership of that state.

For connected services Home uses the existing Lyra account and current permissions across laptops. Titan requires no additional end-user login. Home authorizes the requested action for the specific project, stable principal, workspace and run, including explicit delegation to act for a bot. Reject revoked or unavailable authority. A new laptop or client session never creates a new bot or inherits control automatically. Revoke old controller access before handing off. Keep the Home service key off laptops. These are client integration requirements, not a bundled identity provider.

Register [one connection](../../scripts/home.py) by starting the service with --home in place of the actor. Only the trusted Home process may hold this private pipe. Home checks permissions and constructs the envelope itself. Never forward caller-selected identity fields. The broker and projection check the actor mapping again.

```json
{"version":1,"project":"project1","principal":"bot1","actor":"primary","request":{"op":"workspaces"}}
```

The list reads the current workspace rows and excludes process IDs, results, control credentials and host paths. Clients refresh from Home after handoff, expiry or reconnect. Initialize the database before listing. No client implementation or external registration is bundled.

## Worker

After placement invoke `python -I scripts/desktop_worker.py BINARY CONFIG ACTOR RUN PROFILE DIGEST` in a fresh trusted attempt directory. The worker waits for admission, runs the approved build, exports and releases, then writes titan-output.json and one receipt chunk. Declare outputManifest with maxFiles 1 and both byte limits 262144. An interrupted adapter relies on the sweeper. Neither agents nor payloads get scheduler credentials.

## QA observation

Use `python -I scripts/desktop_worker.py --observe BINARY CONFIG ACTOR` from the trusted QA adapter. Pass one JSON attempt on stdin and read the JSON report on stdout. The adapter sends only `work.observe` to the existing private service. The scheduler keeps placement, retries and routing. The observer opens no ledger, claims no capacity and launches no tool, broker or guest. A blocked report exits zero. A request error exits one.

Enroll a candidate in private `qaObservers` policy keyed by worker ID. Observation-only candidates need no controller configuration. The enrolled owner must match the authenticated actor's project and principal.

```json
{"qaObservers":{"candidate":{"owner":"project1/bot1","os":"windows","isolation":"machine","imageDigest":"dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd","profileRevision":"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb","toolchainDigest":"cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc","cpu":2,"memoryMiB":256,"diskMiB":64,"heartbeatAtMs":1800000000000,"validUntilMs":1800000060000,"availability":"ready"}}}
```

Publish the snapshot atomically from trusted inventory. Use `windows` or `linux`, `machine` or `process`, and availability `ready`, `busy`, `booting`, `draining` or `unknown`. The limits describe qualified capacity. A future heartbeat or expired snapshot reports stale. Use current Unix milliseconds for the heartbeat, expiry and request deadline.

```json
{"key":"attempt-1","worker":"candidate","sourceDigest":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","profileRevision":"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb","toolchainDigest":"cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc","os":"windows","isolation":"machine","cpu":2,"memoryMiB":256,"diskMiB":64,"deadlineMs":1800000060000}
```

Pass the scheduler's immutable attempt ID as `key`. Use lowercase SHA-256 digests for the source snapshot, profile revision, toolchain manifest and image. The stable `leaseKey` identifies a proposed lease for this actor, owner, attempt and worker qualification. It has no broker authority. Eligibility is recalculated from the snapshot on each read. The report includes heartbeat, OS, qualified isolation, image digest, availability, readiness and one bounded diagnostic code in `logs`. Observation reports `dispatch: false`, `result: null` and `cleanup: "not_started"`.
