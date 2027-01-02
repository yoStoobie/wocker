# Quota-limited scratch for Rust suites

Private evaluation on Linux x86-64 and Windows x64. Use the [controller](controller-v1.md) for a single approved disposable suite per lease. Scratch is opt-in and requires a compatible build. No host temporary directory is exposed and no driver or elevated mount is required.

## Package a compatible suite

Compile the [scratch fixture](../../tests/fixtures/scratch_cases.rs) with the SDK shim and run it through [the scratch runtime check](../../tests/scratch_runtime.py). The quota case needs the isolated scratch backend. The second case deliberately fails to exercise failure classification.

The [Rust client](../../sdk/scratch.rs) supports directory creation, enumeration, file writes, reads, atomic rename and removal under the supplied temp root. Prefer an explicit import of titan_scratch::fs when authoring a workload. Rebuild existing compatible source with an explicit standard library alias only after reviewing its filesystem calls. The alias reexports standard modules and substitutes this limited filesystem client for std::fs. It does not adapt already compiled dependencies or arbitrary native binaries. Compile errors for unsupported calls should block admission. The following commands assume an existing private output directory and a reviewed standalone library.

```sh
rustc --edition=2024 --crate-name titan_scratch --crate-type rlib sdk/scratch.rs -o target/libtitan_scratch.rlib
rustc --edition=2024 --extern std=target/libtitan_scratch.rlib sdk/probe.rs -o target/probe
rustc --edition=2024 --extern std=target/libtitan_scratch.rlib --test suite/lib.rs -o target/suite
```

On Windows use .exe output filenames for the last two commands. Build on the target platform. Place the two executables in the protected store by SHA-256. Keep the trusted [probe](../../sdk/probe.rs) outside the client's allowlist. Only the operator can pin it. Authorize the suite for its owner and configure the full test catalog. Synthetic top-level policy fields follow.

```json
{
  "scratch": {
    "limitMiB": 4,
    "probe": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
    "builds": ["aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"]
  },
  "suites": {
    "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa": ["tests::first"]
  }
}
```

Send matching requests over the authenticated launcher pipe.

```jsonl
{"op":"work.preflight","key":"job1","requires":["cpu"],"digest":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","cases":[0],"scratchMiB":1}
{"op":"work.submit","key":"job1","requires":["cpu"],"digest":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","cases":[0],"scratchMiB":1}
{"op":"work.status","key":"job1"}
{"op":"work.result","key":"job1"}
```

## Guarantees and limits

The operator limit and profile disk budget both apply. Requests are integer MiB from 1 to 64. A registered scratch suite requires an explicit amount. Admission accounts for the staged program and probe. Inspection is read-only. After discovery the supervisor launches the pinned probe with the same restricted identity, scratch directory, protocol and limits as the test process. Windows reuses the same temporary AppContainer for the two launches. Linux keeps the same service user, Landlock and seccomp restrictions. The probe creates a directory, writes two files, atomically replaces the first with the second, verifies the resulting bytes and deletes the remaining entries. Rebuild and pin the updated probe for rename coverage. Older pinned probes still check basic I/O only. An unsuccessful or incomplete probe stops execution before any selected test runs.

Linux receives TMPDIR, TMP, TEMP and TITAN_TEMP. On Windows AppContainer supplies package-specific TMP and TEMP values. The probe checks those against the guest temp directory. The client strips the guest prefix before the supervisor resolves the relative path in its private backing directory. Kernel permissions remain restricted. The supervisor receives relative operations over private process pipes and performs actual storage I/O. Standard input and standard error are reserved for this protocol. Standard output carries test results. Keep the service directory private and inaccessible for direct modification by guest processes. Only reviewed clients may use this profile.

Use `fs::rename(from, to)` with both paths below the same guest temp root. The supervisor resolves each endpoint in the current lease and calls `os.replace` once. Both parent directories must exist. A directory requires a vacant destination. Staging and previous files both count against quota until successful replacement releases the old destination charge. A refused move leaves both charges intact. There is no copy fallback or guarantee of durability after power loss.

Quota is an aggregate namespace charge, with 4 KiB per directory and at least 4 KiB per file rounded up in 4 KiB blocks. The root is excluded. The broker serializes operations and refuses growth before writing. This limits file and directory contents, with separate host headroom required for filesystem metadata and evidence. Whole-file transfers are limited to 1 MiB. Relative paths allow at most 24 components of ASCII letters, digits, dots, underscores and hyphens. No links, absolute paths or traversal. The supervisor removes the tree on normal exit and errors. Retain uncertain leases for operator reconciliation after interruption. Never reassign an uncleared directory.

Report scratch_required for undeclared size, invalid_scratch for bad input, scratch_unsupported for unregistered builds, and scratch_insufficient for budget or staging failures. Inspect scratch_preflight before retrying any workload with zero completed programs. For failed workloads, scratch_quota or scratch_denied indicates a refused storage operation. Metrics include scratchMiB, scratchPeakBytes and scratchProbeMs. Probe time is nested in execution. No diagnostic text is copied to metrics.
