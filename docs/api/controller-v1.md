# Local workload controller

## Scope and trust

Use the [service](../../scripts/service.py) over a private, authenticated launcher pipe. Its actor is fixed by the launcher. For a Home connection use the [existing envelope](worker-v1.md) and let Home set the actor, project and stable principal from its authenticated context. Never expose either command line or a raw pipe to untrusted callers. The service has no public listener or self-asserted sign-in.

The [controller](../../scripts/controller.py) schedules digest-pinned native workloads on this machine. Agents, QA and other internal services can use the same operations. A worker is one logical executor with a trusted profile and capability list. An upstream scheduler retains placement across machines. The Rust broker owns final authorization, execution leases, charges, evidence and teardown. Interactive workspace control stays on the [lease interface](worker-v1.md).

## Build worker admission

Broker streaming can keep the local provider alive for one ordinary disposable batch lease. The controller still sends each request through broker authorization. A [fixed-image Space](worker-v1.md#disposable-spaces) uses a fresh provider and one-use proof for every action, even when the broker pipe remains open. The streaming provider rejects Space bindings.

### Trusted Cargo test sessions

Set buildTools.testDebug to `line-tables-only` on the trusted worker to retain file and line information and debug assertions while omitting local variable debug information from test builds. Omit it to retain the project profile. During build execution a failed prerequisite ends that worker's probe sequence. Preflight still reports all requested tools.

Each verification pass hashes small files inline and uses up to four readers for larger files. Hard links to a shared file use one digest within the pass. The manifest retains each path and the worker checks the bytes again on the next pass.

On a dedicated build worker, point the local [Cargo worker](../../scripts/cargo_worker.py) at an approved Titan executable, private worker policy, actor and clean reviewed source snapshot. Supply a distinct job key for each run. For example, `python -I scripts/cargo_worker.py /opt/titan/titan /private/policy primary /private/source first second` runs two jobs. The owner policy must require both Cargo and rustc. Prepare all locked dependencies before starting. Use standard Rust test harnesses and a self-contained workspace with no linked inputs, external path dependencies or workspace overrides for the build directories.

Each key takes a fresh build claim. The [Rust runner](../../src/cargo_worker.rs) runs locked offline tests for all targets with four build jobs and four test threads. Cargo failures retain their exit code. Successful commands with no passing tests, inconsistent counts, ignored tests or filtered tests return 125. The worker stops on failure. A duplicate or denied claim cannot launch a second copy.

Only this invocation owns the temporary target directory. The worker checks the policy, runner, source bytes, tool paths and previous artifact contents before reuse and discards the directory at normal session exit. Tests run again on every accepted key. Protect the policy, runner, source, toolchain and dependency cache externally. The initial snapshot detects changes and does not establish trust. This path inherits the build worker's OS privileges. Keep untrusted workloads on the restricted provider and never expose these local arguments over the service pipe.

Native worker matching retains up to 32 process-local Cargo and Rust compiler probe outputs in 30-second windows. Every match still verifies all executable bytes, applies current owner requirements and checks the standard library when requested. A changed path, digest or file identity requires a new probe. A candidate can stop at its first failed requirement. Cargo build admission, plugin resolution and the selected native worker's final check use live probes. No authorization, lease or test result is cached.

Before building reviewed source, configure an owner minimum set of exact versions and operator-approved SHA-256 pins on the worker. Keep the installation and SDK tree immutable and privately administered. Use real absolute paths to native executables, including the .exe suffix on Windows. Do not pin proxies, installers or scripts. The example pins are placeholders.

```json
{
  "buildTools": {
    "owners": {"project1/bot1":{"cargo":"1.90.0","rustc":"1.90.0","rust-std":"1.90.0"}},
    "pins": {
      "cargo":{"path":"/opt/reviewed/bin/cargo","sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"},
      "rustc":{"path":"/opt/reviewed/bin/rustc","sha256":"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"},
      "cargo-deny":{"path":"/opt/reviewed/bin/cargo-deny","sha256":"cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc"}
    }
  }
}
```

An authenticated caller can inspect readiness with this frame. Declare the union of requirements across all planned stages, including final checks. Add mandatory tools to the owner policy so callers cannot omit them.

```json
{"op":"work.build-preflight","key":"verify1","tools":{"cargo":"1.90.0","rustc":"1.90.0","rust-std":"1.90.0","cargo-deny":"0.18.0"}}
```

For execution, the trusted worker calls `controller.build_job(config, actor, packet, run)` locally before any build or test. Supply the same frame and a fixed worker-owned function. The function receives verified executable paths only after every check passes. Use those absolute paths, set RUSTC when invoking Cargo and invoke the approved plugin directly with its expected subcommand argument. The pipe can never supply a function, command, environment or path. The returned output belongs to the local caller. The upstream scheduler owns machine placement. Configure local worker matching as described below. A readiness query does not reserve a worker. Previously compiled digest submissions continue to use restricted runtime preflight.

The [build probes](../../scripts/build_tools.py) use an empty working directory, isolated home, offline Cargo and a private search path. Rust and Cargo must report exact stable versions. The host Rust SDK check queries the compiler's target library directory and checks its standard library archive. It does not validate cross targets or linking. Cargo resolves `cargo deny --version` with only a verified plugin copy eligible on the search path. A missing pin cannot fall through to a worker installation.

A blocked report carries scope build_worker, reason build_environment, required versions and per-tool status. For missing, provision an approved pin. For incompatible, reconcile the required and actual version. For unverified, check identities or prerequisites. For broken, inspect the reviewed executable and its runtime dependencies on the worker. Invalid declarations and unauthorized actors fail before probing. Raw output and host paths stay private. Treat this as setup evidence only. The restricted child gets no compiler access.

## Approved Node jobs

A worker recipe can set `nodeTest` to true with Node 24 or newer and exactly one argument-free step such as `[["tools/check.test.mjs"]]`. The runner launches the file directly with the Node test runner and TAP in a new process. The single file runs in that process without a second test subprocess. Use the normal recipe for tests requiring child-process isolation, extra arguments, wrappers or multiple files.

Each step has its own timeoutSeconds budget. A timeout stops the Windows job or POSIX process group before workspace cleanup. Confirmed cleanup produces failed with reason timeout and step exit 124. Submit a new key to retry. If termination or cleanup raises an error, reconcile the uncertain claim before reuse. Keep the outer supervisor to contain detached POSIX sessions. Jobs with pnpm use a private Node compile cache for the lifetime of one workspace.

Node version probes share the 30-second cache. Before using a cached version, the worker checks every byte against the approved pin. A process can keep one verified image each of Node and Cargo, up to 128 MiB each. A new pin requires SHA-256 verification. Subsequent checks compare all bytes including length. Larger files are hashed each time.

Windows jobs search the system WindowsPowerShell directory after System32. POSIX workers preserve archived Unix execute bits when unpacking files. They discard special permission bits.

The authenticated service accepts these two frames. A recipe grants every active actor of the configured owner permission to run its fixed steps. Keep each recipe in a dedicated trust domain.

```json
{"op":"work.job-preflight","key":"run17","recipe":"verify"}
{"op":"work.job","key":"run17","recipe":"verify"}
```

Add the following fields to a private worker policy. Replace the example paths, versions and digest placeholders. Set the owner's minimum tools in buildTools and configure a matching batch worker with these pins under controller.workers.

```json
{
  "jobCache":"/private/cache",
  "jobs":{"project1/bot1":{"verify":{
    "source":{"path":"/approved/source.zip","sha256":"SOURCE_SHA256"},
    "cache":{"path":"/approved/deps.zip","sha256":"SEED_SHA256"},
    "locks":{"pnpm-lock.yaml":"EXTRACTED_FILE_SHA256"},
    "tools":{"node":"24.22.0","pnpm":"11.28.10"},
    "steps":[["tools/verify.mjs","--check"]],
    "memoryMiB":2048,"diskMiB":8192,"timeoutSeconds":600
  }}}
}
```

```json
{"pins":{
  "node":{"path":"/approved/bin/node","sha256":"BINARY_SHA256"},
  "pnpm":{"path":"/approved/pm.zip","sha256":"ARCHIVE_SHA256"}
}}
```

The approved manager ZIP contains bin/pnpm.mjs and its complete reviewed runtime. Include node whenever requesting pnpm. Version probes use the pinned Node executable. Source ZIP paths start at the project root. Declare every relevant lock and pin the reviewed source, including packageManager and script arguments. Use a private absolute cache directory and a reviewed ZIP seed with cargo/ for CARGO_HOME and pnpm/ for the pnpm store. Supply a seed even for an empty store. Each cache entry binds the owner, platform, architecture, locks, tools, executable hashes and seed. Cold jobs publish verified bytes atomically. Hits recheck integrity and each job receives a disposable copy. Changes never flow back. Rotate seeds and prune retired entries offline. Limit each ZIP to 512 MiB compressed, 1 GiB expanded and 50,000 entries.

For a Rust build declare rustc and rust-std and add `"linkProbe":true` to the recipe. The worker links a fixed program with the same environment and never runs it. For linker_missing provision the target linker in the supervised environment. For link_failed check SDK libraries and for link_unverified check the compiler and timeout. For a pnpm installation add `"pnpmStore":true` and declare `"cacheFiles":["pnpm/v11/index.db"]` plus any mandatory store-relative paths under the seed root. For pnpm_store_empty provide a reviewed store containing files under the versioned files directory. For cache_file_missing rebuild the reviewed seed to include the named policy inputs. Both probes are optional for jobs that need only the version checks.

On a Windows x64 worker an optional recipe field `msvc` selects the installed C++ toolchain. Set `vc` to the absolute versioned MSVC directory above bin, `kits` to the absolute Windows Kits directory above Lib and `version` to the exact four-part SDK release. Supply SHA-256 values in `bin` for link.exe, cl.exe and lib.exe under bin/Hostx64/x64. Set `kernel` to the SDK um/x64/kernel32.lib digest and `ucrt` to the SDK ucrt/x64/ucrt.lib digest. Protect the entire installation including headers, supporting DLLs and libraries. These checks cover selected files. Provision the same installation on every eligible worker or restrict the recipe by capability.

For a Windows browser smoke job require the scheduler's desktop capability and a worker approved for browser execution. Set the recipe’s `browser` to the absolute path and SHA-256 pin of the reviewed Edge executable using the same path and sha256 fields as Node. Titan sets VEGA_SMOKE_BROWSER and creates AppData/Local, AppData/Roaming and tmp inside the disposable home. Give each launch a fresh private browser profile. A browser_unverified response requires checking the installed executable against operator policy. File verification alone does not establish DevTools readiness.

For offline Rust audits require cargo and cargo-deny in the tool map. Use the plugin pin on the worker and a recipe `denyShim` with path and sha256 for the target build of [titan-deny](../../src/bin/deny.rs). On Windows supply the approved git.exe path and sha256 as `git`. Linux uses the worker’s /usr/bin/git. Titan reads the advisory commit before execution and disables system and global Git configuration. A git_unverified response requires checking the Windows pin. For advisory_git check local Git availability and the repository objects. Supply the full RustSec main commit as `advisoryRevision`. The reviewed seed under cargo/advisory-dbs/advisory-db-3157b0e258782691 must contain the matching Git checkout, local main ref and advisory files. Do not copy authentication, hooks or operator configuration. Preserve the genuine commit and refresh the database before its staleness limit. Include all registry archives and sparse index entries for every workspace lock, including separate shell manifests.

The private bin directory stages the verified plugin under a distinct name and the adapter as cargo-deny. The adapter permits version queries and `cargo deny --locked check` only. It adds --offline and returns the checker’s exit status. An advisory_database rejection means the revision or snapshot is unavailable. For deny_unverified check the adapter pin. For deny_probe verify plugin compatibility and Cargo resolution. The real check still enforces the upstream project’s policy. Policy failures stop execution.

For MSVC the worker verifies the SDK pins, builds private PATH, LIB and INCLUDE values and links the Rust probe before launch. For sdk_unverified check the architecture, paths, headers and pinned versions. No developer shell, profile scripts or inherited compiler settings are required. Toolchain policy changes invalidate the cache key.

Prepare platform-specific pnpm stores separately on a trusted builder. Use the pinned manager against the reviewed package manifest and frozen lock with lifecycle scripts disabled. Verify the store index against the lock integrities and check the content files before publishing. Include the versioned package index and files under pnpm/ alongside cargo/ in the private ZIP. Set PNPM_CONFIG_CACHE_DIR to the extracted metadata/ subtree. Preserve both abbreviated and full registry records in their original versioned directory structure. Exclude the builder’s lockfile verification receipt so a clean job evaluates the policy itself. Pin the entire seed and require the necessary mirror paths in cacheFiles. ERR_PNPM_NO_OFFLINE_META indicates an incomplete mirror even when every package file is present. Keep credentials, generated links, project data and node_modules out of the seed. Validate an offline frozen install on each target.

Preflight validates tools, source, entries, lock bytes and cache without running the verifier. It cannot prove the store contains every dependency. A blocked worker returns diagnostics with the required version and corrective action. For source_integrity or cache_integrity restore the approved archive or remove a corrupt cached copy while idle. For source_archive or cache_archive inspect entry names, size and format. For lock_mismatch or entry_missing check the approved revision. Only job submission publishes a cache and claims execution. A zero-start rejection releases the key. A failed step stops the sequence. Duplicate terminal requests return state only. Record the first response privately.

This synchronous path runs reviewed build code with worker privileges. Use an isolated, supervised disposable worker without secrets, with external network, disk, CPU and process-tree controls. Keep tools, policy, artifacts and cache operator-owned. Offline package settings do not sandbox scripts. Review every transitive tool, shell invocation and package script. Do not delegate arbitrary repository builds or expose this endpoint publicly. Apply an outer worker timeout and reconcile interrupted claims before reuse.

## Optional Rust test reuse

Run [rust_cache.py](../../scripts/rust_cache.py) as the trusted build worker with the same private configuration and fixed actor as the controller. Both flags default off. Add a reviewed recipe for the owner to enable the command. Require pinned cargo, rustc and rust-std as above. Use a clean immutable source export containing Cargo.lock, excluding target, version control data, credentials and links. Build only trusted, reviewed standalone tests. Cargo executes build scripts on this worker. Never point this command at arbitrary submitted workspaces.

```json
{
  "rustTests": {
    "project1/bot1": {
      "source": "/private/snapshot",
      "package": "demo",
      "target": "x86_64-unknown-linux-gnu",
      "image": "linux-sdk-1",
      "env": {"PATH":"/usr/bin","CARGO_HOME":"/private/offline-cargo","HOME":"/private/home"},
      "binaries": "/fleet/reviewed/project1/binaries",
      "dependencies": "/private/project1/targets"
    }
  }
}
```

```sh
python scripts/rust_cache.py /private/controller.json primary --binaries --dependencies
```

The upstream QA recipe runs this step on each compatible machine before submitting tests. Omit either flag independently or both for a cold build. Use absolute paths outside the snapshot and prepopulate the offline Cargo home. Supply the complete reviewed environment including SDK and system paths on Windows. Set optional test to one named integration test (default library), features to a list of Cargo features, and timeoutSeconds to override 900. Use the same immutable image identifier only for equivalent SDKs, Cargo configuration, native dependencies and CPU baselines. Change it whenever an external input changes. Exclude builds depending on machine state, private paths or external source trees.

Mount binaries on shared storage supporting atomic directory creation and same-volume rename. Restrict writes to mutually trusted builders for this owner and reads to authorized workers. Keep dependencies on private worker storage. Configure filesystem quotas for both. On a miss Cargo builds with frozen inputs. A hit installs the verified executable into the existing local store without running Cargo test. The result includes digest and binary (off, hit or miss). On compilation freshArtifacts counts Cargo artifacts reported fresh. The command never grants execution. Review and authorize the digest and suite separately, then submit cases as below.

Retry busy later. Quarantine entries that fail integrity or permission checks. POSIX artifacts require execute access and must have both set-ID bits clear. Windows staging requires a readable regular file without reparse points. The execution policy and Windows ACLs still govern launch. After timeout or interruption reconcile the worker, processes and ledger before manually clearing abandoned lock directories. Drain writers and readers before operator-approved eviction. See [cache ownership](../adr/009-rust-cache.md).

### Windows QA fleet recipe

The [submitter](../../scripts/qa_rust.py) uses the QA controller's authenticated artifact storage. It needs the local QA CLI, a bound Lyra checkout, Python 3.11 or newer and a Windows x64 worker with Rust installed via rustup. The [worker](../../scripts/qa_rust_worker.py) verifies the actual tool executables through the build gate. Use only reviewed source, pins and test binaries in a trusted QA project. This recipe runs under the QA job account. It does not submit a Titan lease or modify broker permissions.

Save a private recipe under artifacts. Replace the placeholders with reviewed hashes of the real compiler and Cargo for the selected SDK. The source must be a separate, self-contained, offline Cargo export with Cargo.lock, with all dependencies vendored or local. Select a stable scope for each mutually trusted group. The command stages a temporary copy of the entire export and any imported executable in the checkout during QA snapshot creation. Keep credentials and private machine data out of the export. Avoid concurrent Git or snapshot operations during submission.

```json
{
  "source": "artifacts/approved-source",
  "scope": "qa-reviewed",
  "version": "1.90.0",
  "pins": {"cargo":"CARGO_SHA256","rustc":"RUSTC_SHA256"},
  "plan": {"package":"demo","target":"x86_64-pc-windows-msvc","image":"msvc-sdk-1"}
}
```

```sh
python scripts/qa_rust.py artifacts/recipe.json --ticket KEY --worker BUILDER --binaries --dependencies
python scripts/qa_rust.py artifacts/recipe.json --ticket KEY --worker RECEIVER --binaries --reuse REQUEST --digest SHA256
```

Each invocation prints a QA request ID. Wait for the producer to pass before distributing its request and reviewed SHA-256. The controller stores the chunked output under its normal evidence retention policy. The submitting client retrieves and verifies it and sends it in the consumer snapshot. A missing or incompatible import fails without compiling. Only add --run to the consumer for an explicitly approved standalone test in a trusted QA job. Omitting --reuse with --binaries produces a new artifact. Schedule one producer per input. Independent submissions do not automatically discover prior outputs.

Omit --binaries to skip publication and import. Omit --dependencies to skip persistent Cargo targets. Worker affinity matters for dependency reuse. The job reports compileMs for Cargo and prepareMs for build admission, hashing, compilation or import and local staging. Neither includes queuing, client transfer, QA setup, evidence upload or test execution.

## Windows Rust fleet

Run [windows_rust.py](../../scripts/windows_rust.py) from a trusted operator account. Its input is a private host policy containing administrator-owned commands. Do not accept policies or commands from a guest. Use a dedicated Windows QA guest per concurrent job with a signed-in desktop for UI work.

```text
python -I scripts/windows_rust.py CONFIG ACTOR WORKER UNIQUE_KEY CHECKOUT TICKET GIT_TREE BASE
python -I scripts/windows_rust.py CONFIG ACTOR auto KEY REPO TICKET TREE BASE --alongside KEY2 REPO2 TICKET2 TREE2 BASE2 --wait-seconds 900
```

With outputRoot enabled, set estimates for each permitted worker to measured warm and cold durations plus a busy penalty, all in seconds. Use auto for the lowest estimated finish time. Titan checks fleet eligibility, preflight admission and the presence of the exact tree's compiler-specific deps directory. The busy penalty is an operator estimate. The QA controller still enforces final placement and availability can change during planning.

Use --alongside to minimize the longer of two estimates on distinct idle workers. Titan reads QA host limits and conservatively counts each active attempt against the host. Selecting two guests on one host requires two available slots. Capacity can change before placement. Set --wait-seconds to poll when there are too few eligible workers. Measure from schedulingStarted to capture this wait. Each job has its own claim and QA request. A failed submission does not cancel its sibling. Select an explicit worker for --sync or --uncached.

Set the worker name as a unique capability in its registered batch profile's worker entry. Authorize cargo, rustc, rust-std and sccache in the owner's buildTools policy. Register local tool pins for admission and install matching versions and digests on the guests. The controller checks the repository binding, clean checkout and expected Git tree. Reserve a fresh key per attempt and keep the checkout immutable through submission.

The private windowsRust map selects a profile by owner. Specify projectId, a unique stable workspace key shared across that project's workers, toolchain, client executable path, dedicated port, qaCli path and a fleet job template with name, requirements, timeoutSeconds, resources and any outputManifest. Set verify to the project's PowerShell verifier and optional preflight to its prerequisite checks. Explicitly check each native exit code before continuing to another step. Set freshTarget with workspaceRoot for benchmark isolation only. This archives a prior target in the dedicated workspace and requires capacity for it. Normal jobs retain the worker's private Cargo output.

Set snapshot.publisher and snapshot.destinations[worker] to pinned SSH aliases or user@alias entries in snapshot.sshConfig. Use Windows PowerShell SSH hosts with private paths. Point snapshot.source to a frozen disk cache with no active writer. Set snapshot.directory to a private destination prefix, separate per trust domain. The [snapshot helper](../../scripts/rust_snapshot.py) verifies snapshot.sha256 over sorted relative paths and file hashes. Each line contains a backslash-separated relative path, one space and uppercase SHA-256. Join lines with a vertical bar and hash the UTF-8 bytes without a trailing delimiter. Approve that digest independently before distribution. Only the publisher can supply a missing generation.

Use --sync to pre-stage and verify a replica without submitting a fleet job. Normal execution automatically performs this check. Use --uncached for a measured control. A missing, modified or unapproved snapshot blocks cached execution. Retain failed staging directories for inspection. The operator manages seed creation, approval and retirement. A completed claim alone does not prove that a job passed. Check the fleet outcome and returned tree.

For automatic refresh, set snapshot.index to a private controller file and snapshot.trustedRef to a reviewed Git ref. Keep that ref current in the submitting checkout. A new tree on the publisher must be reachable from that ref. The publisher writes to a separate copy. After a passing review, Titan checks the worker, result and tree, hashes the copy and atomically replaces the index. Other workers fetch the selected generation on demand. Use one publisher per index. Omit snapshot.index to return to the approved seed.

If a candidate finishes before review approval, or the review reports gaps, the launcher returns `cache review required` and leaves the index unchanged. Inspect the QA request and the private candidate before retrying with a fresh key. A later review does not automatically publish a skipped candidate.

To persist debug outputs, set outputRoot to a private directory outside the QA workspace on the same volume and configure workspaceRoot. Titan restores debug only for the same workspace, rustc digest and Git tree. It moves debug back after successful verification. An interrupted run can leave the next attempt cold. Desktop evidence is collected anew. For a cold control, disable outputRoot and enable freshTarget. Monitor disk usage and retire inactive trees, archived targets and snapshots when workers are idle.

## Cached library tests

Owner requirements apply to every build request for that owner. Use a separate owner for Node-only recipes if they should run without the Rust wrapper. A worker may advertise both toolchains. Matching checks the wrapper digest even when a previous version probe is still valid. Only the trusted Rust launchers set RUSTC_WRAPPER.

Only a trusted launcher may invoke [cached_cargo.py](../../scripts/cached_cargo.py). Supply a private policy, fixed actor, unique attempt key, reviewed source root and library package. Require a registered build worker and pin cargo, rustc and rust-std as above. Use a read-only source snapshot with a populated private CARGO_HOME. The parent supervisor owns deadlines, termination and resource limits.

For a cache-enabled owner, add `"sccache": "0.23.0"` to that owner's buildTools requirements and a matching absolute executable path and reviewed SHA-256 under each eligible worker's pins. Start the pinned daemon under a dedicated account with the approved backend and pass its local port. Keep each daemon and cache namespace exclusive to one trust domain. Do not pass backend credentials to Cargo. Keep the policy, tools and service immutable throughout the job.

```text
python -I scripts/cached_cargo.py policy.json primary run01 /reviewed/source example-lib --cache-port 4226
```

Add `--cache-incremental` to cache incremental outputs. The wrapper does not transfer the local compiler query state. To disable caching, omit both flags and remove the owner's sccache requirement. A requested wrapper without approval or a matching pin blocks the run. A live daemon can still miss or have a backend error. Check its counters separately from test success.

The fixed command runs frozen Cargo library tests with one build job, one test thread and a temporary target per invocation. A successful exit requires a nonempty passing libtest summary with no ignored, measured or filtered cases. Compare the returned case names with the expected catalog. A completed claim records callback completion even if a test failed. Reconcile interrupted claims before retrying. See the [qualification notes](../journal/2027-01-01-compiler-cache.md).

## Matching local workers

With a controller worker registry, put the reviewed `pins` map shown above on each worker that provides those tools. The owner requirements remain in buildTools. Worker profiles without pins provide no tools. Global pins apply only to the older local build callback without a worker registry. Existing installations using global pins and a registry must configure per-worker pins before enabling this version. An optional worker `owners` list restricts eligible project and principal pairs. Omit it to use the existing broker authorizations. Only authorized workers are considered.

Declare tool versions on work.build-preflight or on both work.preflight and work.submit for a native job requiring that build environment. Set minimum guaranteed memory and disk in MiB if needed. The following synthetic native request assumes an already approved digest.

```json
{"op":"work.submit","key":"native1","requires":["cpu"],"memoryMiB":128,"diskMiB":32,"tools":{"cargo":"1.90.0","rustc":"1.90.0","rust-std":"1.90.0"},"digest":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"}
```

The [matcher](../../scripts/routing.py) tests local profiles in order against capabilities, resource bounds and actual worker-local probes. It skips unavailable workers and reports the first failure per examined worker. The selected worker and earlier candidates appear in preflight. A missing executable, incompatible version, invalid pin or broken probe cannot consume a lease. Operator fields `busy: true` and `validUntilMs` (Unix time in milliseconds) describe transient reservations and expiring inventory. Without an expiry a local profile stays registered. Keep expiry information current. Stale inventory needs a refresh. A busy job keeps its place for compatible workers while other runnable jobs can use independent workers. The dispatcher skips probes on occupied workers and keeps its heartbeat live during matching. Operator health shows inventory marked busy or stale and unresolved build claims as uncertain with phase build. Admission probes again and rejects changed authorization or stale policy. A selected tool environment is checked again before isolated launches. These checks describe the local build environment. The child retains its native restrictions.

For registered workers, synchronous trusted builds yield to queued jobs and return busy for a later attempt before dispatch. The [build claim migration](../../migrations/controller/0002.sql) records the owner, key, actor, worker and requested versions before invoking the callback. Use a unique key for each immutable build input. An identical duplicate returns the claim state without invoking the function or replaying its private output. An interrupted callback leaves the worker reserved as uncertain. Reconcile with original build evidence before any further action. Never automatically retry an uncertain operation. Back up the private database before upgrading and stop older controllers first. Earlier ledger readers reject schema version two.

## Opt in

Start with a private copy of [the example](../../examples/local.json). Configure real absolute paths, worker budgets and a service-owned directory. Put a reviewed standalone executable under store with its lowercase SHA-256 as filename. Add the digest to the intended owner's allowed list. Add this field to the policy only on the opted-in node.

```json
{
  "controller": {
    "db": "/private/jobs.sqlite",
    "workers": {
      "native-a": { "profile": "local", "capabilities": ["cpu"] },
      "native-b": { "profile": "local", "capabilities": ["cpu"] }
    }
  }
}
```

Use a separate database from the broker. Protect the ledger, its lock file, SQLite side files and results under the service account. The first open applies [the controller schema](../../migrations/controller/0001.sql). Keep one dispatcher per database. Use Python 3.11 or newer.

```sh
python3 -I scripts/controller.py /opt/titan/titan-desktop /private/policy.json --serve
```

Open the private client pipe from the trusted launcher. Use --home in place of primary only for the authenticated Home process.

```sh
python3 -I scripts/service.py /opt/titan/titan-desktop /private/policy.json primary
```

Send one object per line. Replace the example digest with the allowlisted digest. An example request and two reads follow.

```jsonl
{"op":"work.submit","key":"example-01","requires":["cpu"],"digest":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"}
{"op":"work.status","key":"example-01"}
{"op":"work.result","key":"example-01"}
```

The service scopes each key to the project and principal, and checks the submitting actor on reads and cancellation. Repeating the original request returns the same record. A new digest or requirements under that key returns conflict. A different actor cannot take over the record. Authorization is checked before dispatch and results export. Status reports state, worker, reason and timing. Result returns the protected broker reply including exit and bounded text, only after a confirmed run and cleanup.

Worker selection follows configuration order among free, eligible workers. Requirements are conjunctive. The operating system capability (linux or windows) is derived locally. Do not declare these reserved tags, gpu or desktop on a batch worker. The host queue setting bounds the queue. A waiting job keeps priority for its compatible workers while other workers can take later jobs. The broker can independently delay admission. Unsupported capabilities fail closed.

## Check setup before running

For approved Rust suites that need temporary files, declare scratchMiB and follow the [scratch protocol](scratch.md). A successful inventory check alone does not establish writable storage.

Declare required OS and operator-defined features in requires. Use checks for up to four named probes, for example an approved executable that imports the required library, checks its ABI and returns zero only on a match. Probes must be side-effect free, noninteractive, immutable and reviewed. Never pass arbitrary commands, packages, credentials, library paths or environment values. Titan installs nothing.

The operator maps each check to its executable SHA-256 in the private policy. Authorize both digests for the same owner. Each probe runs with the selected profile, launcher, lease, isolation and resource limits in its own process. A successful probe covers only its documented assertions. To verify a Rust libtest binary itself, register its complete ordered catalog under suites. These optional top-level policy fields illustrate a dependency check and two tests.

```json
{
  "checks": {"decoder_v2": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"},
  "suites": {"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa": ["tests::first", "tests::second"]}
}
```

Send these packets over the same authenticated service. Omit cases for ordinary programs. For a registered suite, select unique zero-based catalog positions. Keep the same inputs for both calls.

```jsonl
{"op":"work.preflight","key":"pair","requires":["cpu","linux"],"checks":["decoder_v2"],"digest":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","cases":[0,1]}
{"op":"work.submit","key":"pair","requires":["cpu","linux"],"checks":["decoder_v2"],"digest":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","cases":[0,1]}
{"op":"work.status","key":"pair"}
{"op":"work.result","key":"pair"}
```

The first request inspects the first eligible profile and hashes the approved inputs. It reserves no capacity and launches nothing. Its capabilities describe configured tags and its OS comes from the machine. An unverified response means the isolated checks are still pending. Submission repeats integrity checks on the selected worker, runs all declared probes and lists the entire registered suite before executing any selected case. Poll until terminal. Only trust verified case results after successful release. Never fall back to a less restricted route.

| Report | Action |
| --- | --- |
| unsupported or incompatible | Choose a worker with all required capabilities. |
| missing_dependency or denied | Ask the operator to register and authorize the reviewed probe for this owner. |
| missing_build, unreadable_build or digest_mismatch | Restore the exact approved file in the private store and verify permissions. |
| disk_limit | Select a profile with enough space for staging. |
| dependency_failed | Inspect the named probe at position metrics.probes, counting from one. Correct the dependency and use a fresh submission key. |
| invalid_selection or inventory_failed | Verify name order, binary, loader and complete test catalog on this OS. |
| scratch_preflight | The restricted probe could not complete its file round trip. No selected test started. |
| environment | Investigate a reported OS permission, missing file or storage error before evaluating test logic. |
| assertion | The full expected selection reported a test failure. Inspect the protected result for its assertion or panic. |
| incomplete | Look for truncated output, absent summaries, ignored, missing or duplicate cases. |
| uncertain | Preserve the lease and reconcile before retrying. |

A suite invocation uses one approved binary and one lease. It supports up to 100 distinct ASCII Rust test names, one thread of test scheduling, exact filters and 32 KiB bounded output. The allowed names use letters, digits, underscores and colons. The expected filtered count equals the catalog size less the selection size. Unexpected counts, ignored tests, wrong names and absent summaries fail verification. A passing suite returns verified and completionUs, cumulative microseconds at receipt of each successful output line in output order. These include launcher overhead and pipe buffering. They do not measure time inside the assertion. For arbitrary programs, success means a zero exit and satisfied declared checks. No test completeness is implied without an explicit catalog.

## Ordered batches

Preflight hashes each distinct input once per verification pass with at most two readers. The selected worker can check tools concurrently. Input errors retain request order. Every launch independently verifies the staged copy before execution. Identical digests in a batch still run once per requested position.

For registered test suites, supply one list of case indices per digest in the same order. For example, `"cases":[[0,1],[2]]` selects two cases from the first suite and one from the second. Register every suite in the batch. Keep a single digest's case list flat. Submit scratch builds separately.

Titan checks all inventories before running the first selection. Only payload results appear in `replies`. A changed catalog invalidates the selection. Each controller thread keeps a broker pipe for one actor and configuration at a time. The local provider stays alive within a disposable batch lease, checks for an empty workspace around each launch and exits on teardown. Each program still starts in a fresh restricted process. On Linux the reported peak RSS can include earlier children of that provider.

For one to eight approved programs use either a single digest as above or an ordered list of two to eight digests. The following request needs both builds on the same owner's allowlist.

```json
{"op":"work.submit","key":"pair-01","requires":["cpu"],"digests":["aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"]}
```

Submit together only when the programs share the same trust level, actor, owner, profile, resource budget and capability requirements. Order and repetitions form part of the idempotency key check. One FIFO entry consumes one worker and one disposable lease. The programs run sequentially in fresh restricted processes in that workspace. They receive no shared writable volume. Each launch uses the next broker sequence and rechecks authorization. The original lease deadline applies across the batch.

A confirmed nonzero exit stops the batch. After export and release, work.result returns an ordered replies array for the completed prefix. Each element has the same shape as the single reply. Compare metrics.completed with the requested count to identify the unstarted suffix. A revoked or uncertain job cannot export results. A batch cannot be partially retried under its original key. For the worker CLI append the extra digest arguments after the first.

## Operations and recovery

- Send `{"op":"work.cancel","key":"example-01"}` to withdraw queued work. During admission, cancelling waits for a confirmed broker cancellation. Running or cleaning jobs return too_late. Already launched work remains subject to the native runtime limit.
- Use `--drain` instead of `--serve` to process eligible requests and exit. A single dispatcher claims the oldest job with a free, compatible worker. A blocked job keeps its place. Admission and execution run on the same worker thread, bounded by the configured slot count. The broker still enforces its own admission order and quotas.
- A restart holds interrupted workers as `uncertain`. At startup and every two seconds the dispatcher checks for a matching terminal broker release and an absent workspace. A verified export with complete retained evidence restores the recorded outcome. Other proven releases close as failed with reason `interrupted`. Resubmitting a key never replays the job. Keep the [sweeper](../../scripts/desktop_sweep.py) running for abandoned leases. An operator must investigate missing, conflicting or quarantined evidence.
- Broker admission allows 120 seconds without a change of lease state, sequence or position in the queue, with a 900 second ceiling. A stall requests cancellation and reports `admission_stalled` only after confirmed release. Individual broker calls are limited to 60 seconds. The controller adapter waits up to 180 seconds without progress and 900 seconds overall, with a separate ten second budget to request cancellation of waiting work. Running work retains its lease after a client timeout.
- For a private operator snapshot use `python -I scripts/controller.py BINARY CONFIG --health` after queue initialization. The dispatcher updates a sibling `.pulse` file every two seconds. A missing pulse or one aged ten seconds is stale. Each logical worker reports state, phase, the age of its last heartbeat and the age of its last progress in milliseconds. Idle workers have no active job timestamps. Waiting workers refresh their heartbeat while polling. Only actual advancement refreshes progress. The available slots, CPU, RAM and disk describe broker budgets. Unknown capacity is null. The broker rechecks per-owner limits, queue order and actual admission. Keep this output private.
- To turn routing off, stop new submissions, cancel unwanted waiting jobs, finish admitted work, stop the dispatcher and remove the controller field. Keep both ledgers together for recovery. Existing direct clients continue to use their original interface.
- After external placement a QA client can use `python3 -I scripts/desktop_worker.py --controller BINARY CONFIG ACTOR RUN cpu DIGEST` in a fresh attempt directory with the dispatcher running. This is explicit per attempt. Never fallback to direct execution on a timeout or ambiguous outcome.

## Private measurement

For a local operator the minimal projection is `SELECT id,worker,state,reason,metrics FROM jobs ORDER BY id`. Keep this private. Do not export the entire ledger. The other columns contain protected routing data. Raw output stays in broker evidence and authorized client receipts.

Queue time ends at claim. Preflight time includes integrity verification, named probes and suite discovery after setup. Metrics.probes counts launched probes including discovery. Metrics.ready refers only to declared prerequisites. Setup includes broker queue time. Execution includes staging, launcher and broker overhead. Process time is the launch and wait measurement inside execution. Cleanup includes export and release. Total is submission to terminal update, excluding external placement and compilation. Reserved MiB is a budget. On Linux peak RSS (KiB) and CPU time (ms) include the restricted helper and its executable. Batch CPU and process durations are sums. Peak RSS is the largest per-launch reading. Unavailable counters are absent. A nonzero exit, admission failure, interruption and failed cleanup are separate outcomes.
