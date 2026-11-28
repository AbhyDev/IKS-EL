import hashlib
import json
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path


def canonical(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def digest(value) -> str:
    return hashlib.sha256(canonical(value).encode("utf-8")).hexdigest()


class Registry:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        with closing(self.connect()) as db, db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("""CREATE TABLE IF NOT EXISTS versions (
                kind TEXT NOT NULL, record_id TEXT NOT NULL, version INTEGER NOT NULL,
                created_at TEXT NOT NULL, payload TEXT NOT NULL, previous_hash TEXT,
                hash TEXT NOT NULL, PRIMARY KEY (kind, record_id, version)
            )""")

    def connect(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        return db

    @staticmethod
    def unpack(row):
        record = dict(row)
        record["payload"] = json.loads(record["payload"])
        return record

    def append(self, kind: str, record_id: str, payload: dict) -> dict:
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            previous = db.execute("""SELECT * FROM versions WHERE kind=? AND record_id=?
                ORDER BY version DESC LIMIT 1""", (kind, record_id)).fetchone()
            encoded = canonical(payload)
            if previous and previous["payload"] == encoded:
                return self.unpack(previous)
            record = {
                "kind": kind, "record_id": record_id,
                "version": previous["version"] + 1 if previous else 1,
                "created_at": datetime.now(timezone.utc).isoformat(timespec="microseconds"),
                "payload": payload, "previous_hash": previous["hash"] if previous else None,
            }
            record["hash"] = digest(record)
            db.execute("""INSERT INTO versions VALUES (
                :kind, :record_id, :version, :created_at, :payload, :previous_hash, :hash
            )""", {**record, "payload": encoded})
            return record

    def list(self, kind: str, query: str = "", limit: int = 100) -> list[dict]:
        with closing(self.connect()) as db:
            rows = db.execute("""SELECT v.* FROM versions v WHERE v.kind=? AND NOT EXISTS (
                SELECT 1 FROM versions n WHERE n.kind=v.kind AND n.record_id=v.record_id AND n.version>v.version
            ) AND instr(lower(v.record_id || ' ' || v.payload), lower(?))>0
            ORDER BY v.created_at DESC LIMIT ?""", (kind, query, limit))
            return [self.unpack(row) for row in rows]

    def history(self, kind: str, record_id: str) -> dict:
        with closing(self.connect()) as db:
            rows = db.execute("""SELECT * FROM versions WHERE kind=? AND record_id=?
                ORDER BY version""", (kind, record_id))
            records = [self.unpack(row) for row in rows]
        previous = None
        valid = bool(records)
        for version, record in enumerate(records, start=1):
            content = {key: value for key, value in record.items() if key != "hash"}
            valid = valid and record["version"] == version and record["previous_hash"] == previous
            valid = valid and digest(content) == record["hash"]
            previous = record["hash"]
        return {"integrity_ok": valid, "versions": records[::-1]}
