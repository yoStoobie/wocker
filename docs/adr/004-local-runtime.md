# ADR 004 · One local sandbox service

Supersedes the execution paths in ADR 001 and ADR 002. Pending maintainer review.

## Decision

Use the current operating system on an ordinary computer. Titan does not provision machines or request virtualization permissions. Keep scheduler placement external. The standalone service needs a private pipe and one operator policy. The optional Home caller uses the same broker, quotas, state and revocation rules. No additional account, desktop gateway or third-party agent controller is required.

Use only reviewed, digest-pinned payloads. A shared kernel and inherited host policy limit what Titan can promise. Never advertise a generic container, complete workstation, full filesystem volume or hostile multi-tenant boundary. Unsupported execution modes must fail closed.

## Fixed executable images

An opt-in Restricted Space uses a reviewed native executable as its image on Linux. The kernel, loader and libraries remain host dependencies. Qualify those independently. The broker serializes replacement with admission in SQLite. It uses a random owner-scoped Space ID and the ledger's increasing reservation ticket as the generation. Preserve all ledger rows. Never roll back a live ledger or reuse a restored copy with active handles.

The trusted service launches a fresh provider over inherited private pipes per action. The provider checks the pending ledger record and operation and returns a single-use challenge bound to ticket, sequence and action. The broker removes the proof before recording evidence. This assumes trusted provider code and a private account. It does not authenticate remote workers. An uncertain destroy keeps its charge until a confirmed retry. Drain and reconcile all fixed leases before rolling back the broker, provider and sweeper together. Older brokers cannot enforce the new fields.

## Linux

The batch launcher uses [Landlock](https://docs.kernel.org/userspace-api/landlock.html) ABI 3 or newer for file access, no-new-privileges, an x86-64 [seccomp filter](https://docs.kernel.org/userspace-api/seccomp_filter.html), lower scheduling priority and resource limits. The executable and dynamic loader need execute rights. System libraries are readable. Only one process runs. Network, process creation, input devices and display connections are outside the syscall allowlist. File metadata visibility and kernel attack surface still require review.

Interactive mode is separate. [Bubblewrap](https://manpages.debian.org/bookworm/bubblewrap/bwrap.1.en.html) supplies private namespaces, a read-only approved filesystem, scratch tmpfs and a minimal device set. Start Xvfb and a private session bus inside that boundary. Use a window manager when available and explicit X focus for a single-window fixture otherwise. Request the user namespace explicitly before disabling nested namespaces. Share no host display, clipboard, home, agent socket, device or network. The in-session helper controls only that display. Never fall back to the user's current desktop. Applications and descendants in one lease share trust. A different principal must receive a different namespace.

The [cgroup v2 controller](https://docs.kernel.org/admin-guide/cgroup-v2.html) protects charged memory only to the extent the ancestor allocation supports it. An operator must provide a private delegated subtree, CPU and memory controllers, physical headroom and a protected ancestor budget. The runtime never enables delegation or changes host policy. Reduce the cap only when current use fits and confirm the resulting limit and usage. Keep the previous charge if uncertain. Batch uses address-space limits and can change grants only between invocations.

## Windows

Launch the reviewed console executable in a fresh [AppContainer](https://learn.microsoft.com/en-us/windows/win32/secauthz/implementing-an-appcontainer) with no declared capabilities, a unique per-user profile and explicit read/execute permission on the staged executable. Supply only the minimal environment and an output pipe. Apply the Win32k system call restriction and [Job Object](https://learn.microsoft.com/en-us/windows/win32/procthread/job-objects) before execution. Limit process count, CPU rate and committed memory. Kill remaining job processes on close and remove the profile before reporting success. Profile cleanup failure is uncertain ownership.

A window station switch does not establish the required independent desktop. Titan declines Windows GUI requests. AppContainer can create sockets. Validate communication denial with an independent local endpoint. Do not infer complete network isolation from token capabilities. Windows profile scratch needs independent filesystem quota controls.

## Resource and recovery guarantees

Reserve floor capacity in the ledger before starting work. CPU budgets count maximum runnable units. Batch memory grants are upper bounds, not physical RAM reservations. Reclaim only after a process has exited. Never charge based on a predicted working set. Persistent state is a small named record, scoped by owner. Staging is on demand. Root and evidence volume quotas remain deployment prerequisites. No GPU device is admitted. Requalify on any change to platform, policy, executable, helper or isolation dependencies.
