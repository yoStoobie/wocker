# Changelog

## Unreleased

### Added

- Added a lease-bound guest bootstrap probe over host-only Hyper-V sockets.

- Added broker conformance checks for authorization, retries, startup recovery and provider write counts.

- Added broker restart reconciliation and an ordered, ownership-checked lease event stream.

- Added durable SQLite lease reservations, idempotent replay, and ownership-checked inspection.

- Added a local Windows broker status endpoint with named-pipe authentication and project authorization.

- Added dry-run placement previews with resource costs and stable refusal codes.
- Added the read-only Rust CLI and a synthetic Windows host report.
- Added sample profiles for clean desktops, WebView2 development and trusted headless commands.
- Documented Windows host qualification and per-mode pilot blockers.
- Defined design targets for disposable Windows desktops, headless containers, persistent development volumes and a staged QA fleet pilot.
- Added contributor guidance and the Apache License 2.0.
- Defined a repeatable QA demand comparison that accounts for sleeping workers and missing timing evidence.
