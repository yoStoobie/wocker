CREATE TABLE leases (
    environment_id INTEGER PRIMARY KEY,
    project TEXT NOT NULL,
    owner_sid TEXT NOT NULL,
    attempt TEXT NOT NULL,
    idempotency_key TEXT NOT NULL,
    generation INTEGER NOT NULL CHECK (generation > 0),
    expires_at INTEGER NOT NULL,
    operation TEXT NOT NULL,
    state TEXT NOT NULL,
    cpu INTEGER NOT NULL CHECK (cpu > 0),
    memory_mib INTEGER NOT NULL CHECK (memory_mib > 0),
    scratch_mib INTEGER NOT NULL CHECK (scratch_mib > 0),
    UNIQUE (project, owner_sid, idempotency_key)
) STRICT;

PRAGMA user_version = 1;
