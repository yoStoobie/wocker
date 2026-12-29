CREATE TABLE preparation_intents (
    environment_id INTEGER NOT NULL REFERENCES leases(environment_id),
    generation INTEGER NOT NULL,
    outcome TEXT,
    resource_id TEXT,
    PRIMARY KEY (environment_id, generation)
) STRICT;

CREATE TABLE lease_events (
    sequence INTEGER PRIMARY KEY,
    environment_id INTEGER NOT NULL REFERENCES leases(environment_id),
    generation INTEGER NOT NULL,
    state TEXT NOT NULL,
    reason TEXT
) STRICT;

CREATE INDEX lease_event_cursor ON lease_events(environment_id, generation, sequence);

INSERT INTO lease_events (environment_id, generation, state)
SELECT environment_id, generation, state FROM leases ORDER BY environment_id;

PRAGMA user_version = 2;
