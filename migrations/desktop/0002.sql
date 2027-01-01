CREATE TABLE workspaces(
 owner TEXT NOT NULL, volume TEXT NOT NULL, resource TEXT NOT NULL UNIQUE,
 lease_key TEXT NOT NULL, PRIMARY KEY(owner,volume),
 FOREIGN KEY(owner,lease_key) REFERENCES desktops(owner,key)
);
INSERT INTO workspaces
 SELECT owner,json_extract(record,'$.volume'),json_extract(record,'$.name'),key FROM desktops
 WHERE state!='released' AND json_extract(record,'$.volume')!='';
PRAGMA user_version=2;
