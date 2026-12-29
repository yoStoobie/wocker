# Intended architecture

The [CLI](../../src/main.rs) calls the [host probe](../../src/provider.rs) directly for read-only diagnostics. The [Windows broker](../../src/broker/windows.rs) handles status and reservations over a local named pipe and stores leases through the [SQLite ledger](../../src/ledger.rs). Runtime adapters and the other connections below are planned.

For `plan`, the CLI reads a request and an operator catalog. The [resolver](../../src/plan.rs) receives only those inputs, an immutable probe snapshot and the current time. It has no provider handle or access to a reservation ledger.

The broker's [startup recovery](../../src/ledger/recovery.rs) observes unfinished preparation intents before enabling admission. The same module records ordered lease events and returns a current snapshot when a cursor has no matching event.

The [guest bootstrap probe](../../src/guest/windows.rs) verifies the socket peer VM and lease generation before accepting a guest tool report. The [guest executable](../../src/bin/guest.rs) connects to its parent over Hyper-V sockets. The interactive session helper remains a separate component.

```mermaid
flowchart TD
  UI[Desktop client] --> B[Local Windows broker]
  C[CLI] --> B
  Q[Existing scheduler] --> W[Enrolled worker]
  W --> B
  B --> L[(Leases and image metadata)]
  B --> P[Provider interface]
  P --> H[Hyper-V guest]
  P --> T[Windows container]
  H --> G[Guest agent and session helper]
  G --> E[Evidence spool]
  T --> E
  E --> W
```

A developer can launch a persistent workspace through the same broker that creates disposable QA environments. Use a local authenticated connection. Only the worker communicates with its CI controller. A local caller receives results through the broker.

| Resource | Owner | Lifetime |
| --- | --- | --- |
| Queue, retry policy, worker identity, physical host limits | Existing scheduler | Fleet |
| Profile, approved image digests, network policy | Operator | Versioned |
| Capacity reservation, generation, operation journal | Broker | Attempt plus reconciliation |
| VM, virtual switch port, scratch disk or writable container layer | Provider | Lease |
| Named data volume | Project | Until explicit removal |
| Bounded result bundle | Broker and worker | Until acknowledged and retention expires |

See the [decision](../adr/001-runtime-providers.md), [contract](../api/environment-v1.md) and [build sequence](../plans/2026-12-29-wocker.md).
