# Compare QA pools

Use the existing scheduler with its normal idle shutdown policy as the control. Keep inventory, commands, traces, worker identities and measurements private. Do not change power settings, route work or retire guests to measure demand.

## Baseline status

A seven-day Windows demand sample ending 29 December 2026 includes a policy transition. Only part of the window has power observations. It supports workload analysis. It cannot establish a week of idle time under the new policy. Refresh after seven complete days of stable policy and again before rollout. The [pilot gates](plans/2026-12-29-wocker.md) still apply.

## Reproduce the comparison

1. In a single read-only controller snapshot record the UTC cutoff, scheduler and power revisions, approved pool, exclusions and telemetry coverage. Take the preceding 168 hours, including the start and excluding the cutoff. Separate shared, dedicated and pinned work. Include asleep but maintained installations. Exclude templates, stale probes and drained capacity from the eligible pool.
2. Select Windows jobs created in the window by OS requirement and separately count all outstanding queued jobs at cutoff. Include pre-start cancellations, blocked and awaiting-plan jobs. Join attempts to jobs by job ID. Count starts by attempt, including retries, failures and cancellations. Retain open attempts without inventing completion times. Report admission and execution outcomes separately.
3. Classify desktop requests as GUI. Record reboot and administrator requirements independently. Treat a command as trusted headless only with explicit operator authorization and compatible image, kernel, tools and isolation. Mark known conflicts incompatible. Unspecified trust or missing requirements remain unknown and cannot qualify a command for process isolation. Preserve the original routing for both groups.
4. For each cohort report sample count and nearest-rank p50 and p95 in seconds for queue entry to claim, claim to verified guest readiness, and command start to exit. Separate cold and warm starts. Use rank ceiling of percentile times count, starting at one. Count invalid and missing pairs separately. Report unknown when no pair exists. A cancelled wait without a claim contributes to demand and queue age only.
5. Report controller execution from attempt start through finish separately. This includes staging and export. A power start to worker-ready interval measures wake latency only. Neither interval can fill a missing guest or command timestamp.
6. Clip overlapping attempt intervals to the window. Process finishes before starts at equal timestamps to find peak concurrency. Count maintained installations, participating physical hosts, occupied guest-hours and measured physical bytes including shared layers once. Subtract the union of occupied intervals from verified powered-on intervals per guest. Report partial coverage separately. A missing heartbeat cannot prove shutdown or idle time.

Replay comparable arrivals with the same profile, placement restrictions, host limits and failure mix. Compare queue tails, readiness, execution, evidence delivery and cleanup as well as footprint. Recollect after changes to policy, pool membership, workload mix or instrumentation. Keep the current pool until a qualified canary demonstrates safe recovery and measured savings.
