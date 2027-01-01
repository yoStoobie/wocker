# Recover local capacity after an interruption

Pending maintainer review.

Preserve submission order among jobs that can run. A worker waiting for a broker slot must leave the dispatcher available to other workers. The dispatcher alone claims jobs. The broker alone decides whether resources can be allocated.

A timestamp can establish staleness. It cannot establish that execution ended. Reconcile only the original owner, actor, node and disposable lease with a released broker record, matching final transition, complete evidence for completed operations and no remaining workspace. Never infer successful execution from release alone. Retain all ambiguous holds, even when the dispatcher is healthy. This policy trades capacity for protection against duplicate work.

The heartbeat file is operational telemetry. The exclusive dispatcher lock and durable ledgers retain authority. Machine boot, machine quarantine and host placement remain external.
