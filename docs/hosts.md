# Qualify a Windows host

Evaluate one host, image revision and requested mode at a time. Keep the signed inventory, operator identities and supporting evidence private. A read-only probe supplies observations. An operator owns approval. Recheck after a host, image, provider or policy change.

## Private record

1. Record observation time, expiry, evidence source, Windows edition, installation type, architecture, full build and patch level for host and image. Record physical or virtual placement and the outer hypervisor for a VM.
2. Confirm CPU architecture, available processors, RAM, free scratch space, storage quotas and required CPU features. For Hyper-V verify firmware virtualization, SLAT, DEP, the installed role, a running hypervisor and provider access. A hypervisor flag alone proves none of the guest capabilities. Verify [nested support](https://learn.microsoft.com/en-us/windows-server/virtualization/hyper-v/nested-virtualization) and exposed extensions separately.
3. Record supported runtime and version, API, isolation modes and host/image compatibility using the [support matrix](https://learn.microsoft.com/en-us/troubleshoot/windows-server/containers/support-for-windows-containers-docker-on-premises-scenarios) and [build table](https://learn.microsoft.com/en-us/virtualization/windowscontainers/deploy-containers/version-compatibility). Verify network policy and workload trust. Reserve [process isolation](https://learn.microsoft.com/en-us/virtualization/windowscontainers/manage-containers/container-security) for trusted commands.
4. For a desktop verify [guest requirements](https://learn.microsoft.com/en-us/windows/whats-new/windows-11-requirements), including Generation 2, Secure Boot and vTPM for Windows 11. Require a tested path to a signed-in interactive guest session, the requested user privileges, display and readiness probes. A service session cannot stand in for a desktop.
5. Record image origin, immutable digest, approval owner, [licensing owner](https://www.microsoft.com/licensing/guidance/Windows-11-Licensing-for-Virtual-Desktops), usage rights and expiry. Include the requested concurrency. Keep keys and media out of the record.

## Decision examples

Synthetic examples assume all unmentioned checks passed. Any failed requirement makes a combination ineligible. Missing, conflicting or stale evidence makes it unknown until resolved. Only eligible combinations may be placed. Never downgrade isolation to obtain a match.

| Host and request | Decision | Reason |
| --- | --- | --- |
| Physical Windows Server 2022, approved runtime, matching Server Core LTSC 2022 image, trusted build | Eligible for process isolation | Compatible build and trusted command |
| Physical Windows Server 2022, verified Hyper-V and container runtime, matching Server Core image, headless command | Eligible for Hyper-V isolation | Runtime and utility VM checks passed |
| Physical Windows 11 Pro with verified Hyper-V, approved Windows 11 guest and interactive session | Eligible for machine isolation | Guest requirements and desktop probes passed |
| Server Core process container requested for a WebView2 UI test | Ineligible | Reject the request. A container cannot provide the [interactive desktop](https://learn.microsoft.com/en-us/virtualization/windowscontainers/quick-start/lift-shift-to-containers) |
| Windows VM reporting a hypervisor, outer platform unspecified, machine request | Unknown | Nested support and extension exposure unverified. Block placement |

## Pilot entry

No Wocker host has been approved yet. Clear each gap independently using the private record.

- Desktop VM needs a supported Hyper-V host and evidence of a working interactive Windows 11 guest.
- Process container needs an approved Windows host, a compatible runtime/image pair and a trusted workload allowlist.
- Hyper-V container needs a supported Hyper-V and runtime combination with verified utility VM support.

An existing worker registration does not qualify a host. Leave features, services, scheduling and power settings unchanged during qualification.
