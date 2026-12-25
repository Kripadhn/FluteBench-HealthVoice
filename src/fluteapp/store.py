"""Jobs and decisions, kept in one SQLite file so nothing is lost when a process stops.

A worker holds a job for a limited time. If it dies, the hold runs out and another worker takes
the job. A finished job is written once, however many workers tried it.
"""

import hashlib
import json
import sqlite3
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

SCHEMA = """
create table if not exists jobs (
  id text primary key, case_id text not null, request_key text not null unique,
  state text not null, attempts integer not null default 0, worker text, held_until real,
  created real not null, finished real, result text, error text
);
create index if not exists jobs_state on jobs (state, created);
create table if not exists history (
  n integer primary key autoincrement, at real not null, job_id text not null,
  who text not null, action text not null, detail text not null,
  previous text not null, digest text not null
);
create trigger if not exists history_is_append_only_1 before update on history
  begin select raise(abort, 'history cannot be changed'); end;
create trigger if not exists history_is_append_only_2 before delete on history
  begin select raise(abort, 'history cannot be changed'); end;
"""
MAX_ATTEMPTS = 3


class QueueFull(Exception):
    pass


def _digest(previous: str, at: float, job_id: str, who: str, action: str, detail: str) -> str:
    entry = json.dumps([previous, at, job_id, who, action, detail])
    return hashlib.sha256(entry.encode()).hexdigest()


class Store:
    def __init__(self, path: Path, hold_seconds: float = 30, max_waiting: int = 500):
        self.path, self.hold, self.max_waiting = Path(path), hold_seconds, max_waiting
        self.path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.path, timeout=30)
        try:
            db.execute("pragma journal_mode = wal")
            db.executescript(SCHEMA)
        finally:
            db.close()

    @contextmanager
    def _open(self, write: bool = False) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self.path, timeout=30, isolation_level=None)
        db.row_factory = sqlite3.Row
        try:
            db.execute("pragma synchronous = normal")
            db.execute("begin immediate" if write else "begin")
            yield db
            db.execute("commit")
        except BaseException:
            if db.in_transaction:
                db.execute("rollback")
            raise
        finally:
            db.close()

    # Jobs

    def add(self, case_id: str, request_key: str) -> str:
        """Queue a case. The same request key always returns the same job."""
        with self._open(write=True) as db:
            row = db.execute("select id from jobs where request_key = ?", (request_key,)).fetchone()
            if row:
                return row["id"]
            waiting = db.execute("select count(*) from jobs where state = 'waiting'").fetchone()[0]
            if waiting >= self.max_waiting:
                raise QueueFull
            job_id = uuid.uuid4().hex
            db.execute(
                "insert into jobs (id, case_id, request_key, state, created) values (?,?,?,?,?)",
                (job_id, case_id, request_key, "waiting", time.time()),
            )
            return job_id

    def take(self, worker: str) -> sqlite3.Row | None:
        """Give one job to a worker, including a job whose last worker stopped answering."""
        now = time.time()
        with self._open(write=True) as db:
            db.execute(
                "update jobs set state = 'failed', error = 'WorkerStopped', finished = ? "
                "where state = 'working' and held_until < ? and attempts >= ?",
                (now, now, MAX_ATTEMPTS),
            )
            return db.execute(
                "update jobs set state = 'working', worker = ?, held_until = ?, "
                "attempts = attempts + 1 where id = (select id from jobs where state = 'waiting' "
                "or (state = 'working' and held_until < ?) order by created limit 1) returning *",
                (worker, now + self.hold, now),
            ).fetchone()

    def finish(self, job_id: str, worker: str, result: dict) -> bool:
        """Save a result. A worker that lost its hold is refused, so no job finishes twice."""
        with self._open(write=True) as db:
            done = db.execute(
                "update jobs set state = 'done', result = ?, finished = ?, error = null "
                "where id = ? and worker = ? and state = 'working'",
                (json.dumps(result), time.time(), job_id, worker),
            ).rowcount
            if done:
                self._note(db, job_id, "system", "drafted", {"action": result["action"]})
            return bool(done)

    def fail(self, job_id: str, worker: str, error: str) -> None:
        """Try again later, or give up after the last attempt. Only the error type is kept."""
        with self._open(write=True) as db:
            db.execute(
                "update jobs set state = case when attempts >= ? then 'failed' else 'waiting' end, "
                "error = ?, finished = ? where id = ? and worker = ? and state = 'working'",
                (MAX_ATTEMPTS, error, time.time(), job_id, worker),
            )

    def job(self, job_id: str) -> dict | None:
        with self._open() as db:
            row = db.execute("select * from jobs where id = ?", (job_id,)).fetchone()
        if not row:
            return None
        return dict(row) | {"result": json.loads(row["result"]) if row["result"] else None}

    def jobs(self) -> list[dict]:
        with self._open() as db:
            rows = db.execute(
                "select id, case_id, state, attempts, created, finished, error, "
                "json_extract(result, '$.action') as action, "
                "json_extract(result, '$.title') as title, "
                "json_extract(result, '$.closed') as closed "
                "from jobs order by created limit 200"
            ).fetchall()
        return [dict(r) for r in rows]

    def counts(self) -> dict[str, int]:
        with self._open() as db:
            return dict(db.execute("select state, count(*) from jobs group by state").fetchall())

    # Decisions

    def decide(self, job_id: str, who: str, action: str, detail: dict, make) -> None:
        """Save what a person did, and the document as it now stands, together or not at all.

        `make` gets the latest document under a lock, so two reviewers cannot undo each other.
        """
        with self._open(write=True) as db:
            row = db.execute("select result from jobs where id = ?", (job_id,)).fetchone()
            result = make(json.loads(row["result"]))
            db.execute("update jobs set result = ? where id = ?", (json.dumps(result), job_id))
            self._note(db, job_id, who, action, detail)

    def _note(self, db, job_id: str, who: str, action: str, detail: dict) -> None:
        last = db.execute("select digest from history order by n desc limit 1").fetchone()
        previous = last["digest"] if last else ""
        at, text = time.time(), json.dumps(detail, sort_keys=True)
        db.execute(
            "insert into history (at, job_id, who, action, detail, previous, digest) "
            "values (?,?,?,?,?,?,?)",
            (at, job_id, who, action, text, previous,
             _digest(previous, at, job_id, who, action, text)),
        )  # fmt: skip

    def history(self, job_id: str) -> list[dict]:
        with self._open() as db:
            rows = db.execute(
                "select at, who, action, detail from history where job_id = ? order by n", (job_id,)
            ).fetchall()
        return [dict(r) | {"detail": json.loads(r["detail"])} for r in rows]

    def history_is_intact(self) -> bool:
        """Each entry carries the digest of the one before, so a changed entry breaks the chain."""
        previous = ""
        with self._open() as db:
            for r in db.execute("select * from history order by n"):
                want = _digest(previous, r["at"], r["job_id"], r["who"], r["action"], r["detail"])
                if r["previous"] != previous or r["digest"] != want:
                    return False
                previous = r["digest"]
        return True

    def backup(self, to: Path) -> None:
        """A complete copy, taken safely while the service runs."""
        source, target = sqlite3.connect(self.path), sqlite3.connect(to)
        try:
            source.backup(target)
        finally:
            source.close()
            target.close()
