-- One isolated database per warehouse. No client-selectable tenant.
BEGIN IMMEDIATE;
CREATE TABLE IF NOT EXISTS users(
 id TEXT PRIMARY KEY, login TEXT NOT NULL UNIQUE, password TEXT NOT NULL,
 role TEXT NOT NULL CHECK(role IN ('lead','owner','seller','approve','dispatch')),
 enabled INTEGER NOT NULL DEFAULT 1, temporary INTEGER NOT NULL DEFAULT 1,
 expires INTEGER, profile TEXT NOT NULL, shops TEXT NOT NULL, flags TEXT NOT NULL DEFAULT '[]',
 consent TEXT NOT NULL DEFAULT ''
);
CREATE UNIQUE INDEX IF NOT EXISTS single_lead ON users(role) WHERE role='lead';
CREATE TABLE IF NOT EXISTS sessions(
 digest TEXT PRIMARY KEY, uid TEXT NOT NULL REFERENCES users, expires INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS failures(subject TEXT, stamp INTEGER);
CREATE INDEX IF NOT EXISTS failure_window ON failures(stamp);
CREATE TABLE IF NOT EXISTS journal(
 seq INTEGER PRIMARY KEY, uid TEXT NOT NULL REFERENCES users, stamp INTEGER NOT NULL,
 action TEXT NOT NULL, target TEXT, details TEXT NOT NULL,
 nonce TEXT, fingerprint TEXT, UNIQUE(uid,nonce)
);
CREATE TABLE IF NOT EXISTS records(
 id TEXT PRIMARY KEY, kind TEXT NOT NULL, data TEXT NOT NULL CHECK(json_valid(data))
);
CREATE INDEX IF NOT EXISTS by_kind ON records(kind);
-- External identity survives changes of local user or warehouse assignment.
CREATE UNIQUE INDEX IF NOT EXISTS unique_fbs_receipt ON records(
 json_extract(data,'$.market'), json_extract(data,'$.seller'),
 json_extract(data,'$.mode'), json_extract(data,'$.reference')
) WHERE kind='receipt' AND json_extract(data,'$.mode')='fbs';
CREATE TABLE IF NOT EXISTS photos(
 id TEXT PRIMARY KEY, batch TEXT NOT NULL REFERENCES records(id), data BLOB NOT NULL
);
-- Additive extension of v1. Keep users.consent for historical evidence only.
CREATE TABLE IF NOT EXISTS editions(
 id INTEGER PRIMARY KEY, kind TEXT NOT NULL, version INTEGER NOT NULL,
 title TEXT NOT NULL, body TEXT NOT NULL, fingerprint TEXT NOT NULL, stamp INTEGER NOT NULL,
 UNIQUE(kind,version)
);
CREATE TABLE IF NOT EXISTS decisions(
 seq INTEGER PRIMARY KEY, uid TEXT NOT NULL REFERENCES users(id),
 edition INTEGER NOT NULL REFERENCES editions(id), stamp INTEGER NOT NULL,
 status TEXT NOT NULL CHECK(status IN ('accepted','acknowledged','granted','declined','revoked'))
);
CREATE INDEX IF NOT EXISTS decisions_latest ON decisions(uid,edition,seq);
CREATE TABLE IF NOT EXISTS avatars(
 uid TEXT PRIMARY KEY REFERENCES users(id), data BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS shop_bindings(
 uid TEXT NOT NULL REFERENCES users(id), market TEXT NOT NULL, seller TEXT NOT NULL,
 PRIMARY KEY(uid,market), UNIQUE(market,seller)
);
CREATE TABLE IF NOT EXISTS migrations(
 version INTEGER PRIMARY KEY, records_version INTEGER NOT NULL,
 min_reader INTEGER NOT NULL, checksum TEXT NOT NULL, applied_at INTEGER NOT NULL
);
PRAGMA user_version=2;
COMMIT;
