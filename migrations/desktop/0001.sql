CREATE TABLE IF NOT EXISTS desktops(
 owner TEXT NOT NULL, key TEXT NOT NULL, ticket INTEGER NOT NULL UNIQUE,
 state TEXT NOT NULL, record TEXT NOT NULL, PRIMARY KEY(owner,key)
);
CREATE INDEX IF NOT EXISTS desktop_state ON desktops(state,ticket);
CREATE TABLE IF NOT EXISTS transitions(
 id INTEGER PRIMARY KEY, ticket INTEGER NOT NULL, at INTEGER NOT NULL,
 operation TEXT NOT NULL, state TEXT NOT NULL, elapsed INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS evidence(
 ticket INTEGER NOT NULL, sequence INTEGER NOT NULL, payload TEXT NOT NULL,
 PRIMARY KEY(ticket,sequence)
);
PRAGMA user_version=1;
