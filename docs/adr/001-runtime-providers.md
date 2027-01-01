# ADR 001 · Replaceable Windows runtime providers

Historical proposal · 2026-12-29 · Superseded by [local execution](004-local-runtime.md).

## Context

A desktop installer needs a real interactive session. Build tools may work in a headless Windows container. Maintaining one manually configured Windows machine per combination of tools and OS releases makes clean runs hard to reproduce.

## Decision

Expose one [environment contract](../api/environment-v1.md). The broker owns authorization, leases, evidence and cleanup. Each provider owns its opaque resource handles and implements the supported operations. Start with Hyper-V desktop guests and Windows containers. The broker selects a provider by required capabilities and policy before execution. A provider cannot change isolation to make a job fit.

Start with built-in implementations behind a versioned interface. Do not load arbitrary native plugins into a privileged service. Add a process boundary for an external adapter only when one is needed. Keep image metadata portable. A VHDX and an OCI image need separate builds even when they represent the same toolchain.

## Consequences

- Concurrent interactive test sessions still cost one running guest each. Shared base disks reduce duplicate disk blocks. They do not share live memory.
- Swapping a provider applies to new leases. Drain existing leases on their original provider. Moving a live guest and automatic disk conversion are outside v1.
- A fleet scheduler assigns work. Titan supplies an environment for an assigned attempt. No scheduler credentials belong in a guest.
- Use supported host combinations. In particular, avoid relying on [Hyper-V nested under another vendor's hypervisor](https://learn.microsoft.com/en-us/windows-server/virtualization/hyper-v/nested-virtualization). A future direct hypervisor provider can meet the same machine contract.
- Alternatives included always using a VM, which spends a desktop-sized allocation on simple commands, and process-only isolation, which cannot supply [interactive Windows desktops](https://learn.microsoft.com/en-us/virtualization/windowscontainers/quick-start/lift-shift-to-containers).
