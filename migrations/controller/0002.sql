CREATE TABLE build_claims(
 owner TEXT NOT NULL,
 actor TEXT NOT NULL,
 key TEXT NOT NULL,
 spec TEXT NOT NULL,
 worker TEXT NOT NULL,
 state TEXT NOT NULL,
 PRIMARY KEY(owner,key)
);
PRAGMA user_version=2;
