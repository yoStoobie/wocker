CREATE TABLE jobs(
 id INTEGER PRIMARY KEY,
 owner TEXT NOT NULL,
 actor TEXT NOT NULL,
 key TEXT NOT NULL,
 lease TEXT UNIQUE NOT NULL,
 digest TEXT NOT NULL,
 needs TEXT NOT NULL,
 state TEXT NOT NULL,
 worker TEXT,
 created INTEGER NOT NULL,
 metrics TEXT NOT NULL DEFAULT '{}',
 reason TEXT,
 UNIQUE(owner,key)
);
CREATE INDEX jobs_queue ON jobs(state,id);
PRAGMA user_version=1;
