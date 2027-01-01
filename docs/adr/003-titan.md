# ADR 003 · Titan product name

2026-12-31 · Maintainer review required before rollout

Titan replaces Wocker as the product, Rust package and executable name. The repository URL, checkout, board identifier, historical commits and guest socket GUID remain unchanged. The local service uses a dedicated database. Do not repurpose legacy records.

This is a coordinated service upgrade. The Windows service and pipe are now Titan and Titan.v1. Stop and drain the old service before registering the new service under review. Never operate both against the same ledger. Keep the absolute policy path and corresponding SQLite file, take a consistent backup and update clients together. Roll back with matched binaries and ledger. No script migrates a live service.

Update automation to use titan and TITAN_CATALOG. The old WOCKER_CATALOG is a fallback only when the new variable is absent. Preserve existing records offline. Configure new QA manifests with titan-output.json.
