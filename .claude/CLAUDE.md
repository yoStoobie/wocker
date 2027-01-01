# Titan project instructions

Titan uses Rust and Cargo for the local broker and CLI. The sandbox launchers and service transport use Python. The broker stores state in SQLite. The planned desktop uses Tauri, React, TypeScript and pnpm.

## Working agreements

- Start with [guardrails](../docs/guardrails.md), [ownership](../docs/ownership.md) and the relevant contract. Keep the broker responsible for authorization and leases. Isolate provider-specific details.
- Explore, plan, implement, verify and remove unused code. Update the affected plan, API contract and architecture map. Capture durable decisions in docs/adr/ and lessons in docs/journal/. Review project health after structural changes.
- Use immutable migrations. Protect credentials, guest data and operator details. Get maintainer review for security, release infrastructure and guardrail changes.
- Target dev for integration and main for releases. Use feature/, fix/, chore/ or refactor/ for public work. Keep PRs focused, ideally under 10 files and 300 changed lines. Include the verification method and a CHANGELOG.md entry.
- Write focused cases before new behavior and a regression case for each bug. Aim for 80% coverage of new code. Use rustfmt, Clippy and Cargo tests for Rust. Use Prettier, ESLint and Vitest for the desktop when those packages land.
- Run tests on request or at an applicable gate. Scope checks with CodebaseIQ and reuse results for unchanged inputs. Follow the path-based guidance in docs/guardrails.md while no source index exists. Keep generated reports in artifacts/.

## Ticketing & Work Sessions

Public contributors can work through GitHub Issues and PRs without access to the maintainer board. The Lyra workflow below applies to maintainers with a bound checkout.

For maintainers bound to WOCKER, use the lyra-board skill and run `lyra project current` before board work. Find the issue with `lyra ticket search --query "topic"` and load it with `lyra ticket get KEY --full`. Before editing, use `lyra ticket start KEY --agent claude_code --claim` and work in the returned checkout. Use `lyra session start KEY --agent claude_code` only for a session that the ticket workflow requires you to start separately. Check `lyra inbox check` at start, before committing or handing off, and before stopping. Record progress with `lyra session update SESSION_ID --content "update"`.

Use the lyra-ticket-work skill for verification, a real commit, integration, status, Git linkage and session finalization. Keep local bindings, hooks and private evidence outside Git.

<!-- lyra:delivery-flow:begin (managed by `lyra repo check --fix`; change lyra.repo.json, not this block) -->
## Lyra delivery flow

This repository is bound to Lyra. All development goes through a Lyra ticket.

- Start every ticket with `lyra ticket start <KEY> --agent <agent> --claim` and work only in the worktree it prints: one ticket, one branch, one worktree.
- Verify a ticket with its impact-scoped lane, `powershell -NoProfile -File scripts/check-docs.ps1 -Changed`, which tests only the modules the change touches.
- Close a ticket with `lyra session finalize <sessionId> --integrate --cleanup`. It merges the ticket into `dev` and moves it to In Review.
- `dev` reaches `main` only by sprint promotion, after the gated quality lane (`powershell -NoProfile -File scripts/check-docs.ps1`) and the smoke lane (`powershell -NoProfile -File scripts/check-docs.ps1 -Smoke`) pass on the same commit. Promoted tickets move to Done.
- Never merge or push a ticket branch or worktree directly to `main`. The only exception is a hotfix ticket (`--delivery-lane hotfix`), which finalization delivers through the configured hotfix commands.
- Refine tickets with the `lyra-analyst` skill and keep the project current with the `lyra-project-manager` skill.
<!-- lyra:delivery-flow:end -->
