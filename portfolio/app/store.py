"""Portfolio state only. A separate connection per operation supports worker threads."""
from contextlib import closing
import json
import sqlite3


class Runs:
    def __init__(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        with closing(self.connect()) as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("""CREATE TABLE IF NOT EXISTS runs (
                id TEXT PRIMARY KEY, case_id TEXT NOT NULL, created TEXT NOT NULL,
                verdict TEXT NOT NULL, body TEXT NOT NULL)""")
            db.execute("CREATE INDEX IF NOT EXISTS by_created ON runs(created DESC)")

    def connect(self):
        return sqlite3.connect(self.path, timeout=5)

    def save(self, result):
        with closing(self.connect()) as db, db:
            db.execute("INSERT INTO runs VALUES (?,?,?,?,?)",
                       (result["run_id"], result["case_id"], result["created_at"],
                        result["verdict"], json.dumps(result,allow_nan=False)))

    def get(self, run_id):
        with closing(self.connect()) as db:
            row = db.execute("SELECT body FROM runs WHERE id=?", (run_id,)).fetchone()
        return json.loads(row[0]) if row else None

    def summary(self):
        with closing(self.connect()) as db:
            db.execute("BEGIN")
            total, cases = db.execute("SELECT count(*),count(DISTINCT case_id) FROM runs").fetchone()
            verdicts = dict(db.execute("SELECT verdict,count(*) FROM runs GROUP BY verdict"))
            recent = db.execute("SELECT id,case_id,created FROM runs ORDER BY created DESC LIMIT 10").fetchall()
        return dict(runs=total, evaluated_cases=cases, verdicts=verdicts,
                    recent=[dict(run_id=i,case_id=c,created_at=t) for i,c,t in recent])
