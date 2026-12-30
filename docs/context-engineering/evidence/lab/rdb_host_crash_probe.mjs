// Host-side SQLite crash-consistency probe for the context kernel design.
// Not application code. Uses Node's built-in node:sqlite (SQLite 3.50.4).
// Evidence class: host SQLite semantics only; HarmonyOS RDB behavior still requires device verification.
import { DatabaseSync } from 'node:sqlite';
import { writeFileSync } from 'node:fs';

const mode = process.argv[2];
const dbPath = process.argv[3];
const flagPath = process.argv[4];

function openDb() {
  const db = new DatabaseSync(dbPath);
  db.exec('PRAGMA journal_mode=WAL');
  db.exec('PRAGMA synchronous=FULL');
  db.exec('PRAGMA busy_timeout=1000');
  db.exec('CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v INTEGER NOT NULL, version INTEGER NOT NULL)');
  return db;
}

if (mode === 'tx-hang') {
  const db = openDb();
  db.exec('BEGIN IMMEDIATE');
  db.exec("INSERT OR REPLACE INTO kv(k,v,version) VALUES ('crash', 1, 1)");
  writeFileSync(flagPath, 'ready');
  setInterval(() => {}, 100000);
} else if (mode === 'commit-hang') {
  const db = openDb();
  db.exec('BEGIN IMMEDIATE');
  db.exec("INSERT OR REPLACE INTO kv(k,v,version) VALUES ('crash', 2, 2)");
  db.exec('COMMIT');
  writeFileSync(flagPath, 'committed');
  setInterval(() => {}, 100000);
} else if (mode === 'read') {
  const db = new DatabaseSync(dbPath);
  db.exec('PRAGMA busy_timeout=1000');
  const row = db.prepare("SELECT k,v,version FROM kv WHERE k='crash'").get();
  const integrity = db.prepare('PRAGMA integrity_check').get();
  const jm = db.prepare('PRAGMA journal_mode').get();
  db.close();
  console.log(JSON.stringify({ row: row ? { ...row } : null, integrity, journalMode: jm }));
} else if (mode === 'cas') {
  const db = openDb();
  db.exec('CREATE TABLE IF NOT EXISTS cas (id TEXT PRIMARY KEY, version INTEGER NOT NULL)');
  db.exec("INSERT OR IGNORE INTO cas(id,version) VALUES ('x', 0)");
  db.exec('BEGIN IMMEDIATE');
  const u1 = db.prepare("UPDATE cas SET version=version+1 WHERE id='x' AND version=?").run(0);
  db.exec('COMMIT');
  const stale = db.prepare("UPDATE cas SET version=version+1 WHERE id='x' AND version=?").run(0);
  const cur = db.prepare("SELECT version FROM cas WHERE id='x'").get();
  console.log(JSON.stringify({ firstChanges: Number(u1.changes), staleChanges: Number(stale.changes), current: cur.version }));
  db.close();
} else if (mode === 'lock') {
  const a = openDb();
  const b = openDb();
  a.exec('BEGIN IMMEDIATE');
  a.exec("INSERT INTO kv(k,v,version) VALUES ('lock',1,1)");
  let immediate;
  try {
    b.exec('BEGIN IMMEDIATE');
    immediate = 'unexpectedly-acquired';
    b.exec('ROLLBACK');
  } catch (e) {
    immediate = String(e.code || e.message);
  }
  a.exec('ROLLBACK');
  // Wait behavior requires a separate process; report immediate contention only.
  console.log(JSON.stringify({ immediateContention: immediate }));
  a.close(); b.close();
}
