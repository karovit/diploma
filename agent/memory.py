"""Transactional local conversations. Older JSON files stay readable and untouched."""
from contextlib import closing
import json
from pathlib import Path
import re
import sqlite3


def encode(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


class Memory:
    def __init__(self, folder: Path):
        self.folder = folder
        self.path = folder/"memory.sqlite3"

    def connect(self):
        self.folder.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.path)
        db.executescript("""
            CREATE TABLE IF NOT EXISTS conversations (
                id TEXT PRIMARY KEY, asset TEXT, updated TEXT, metadata TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS turns (
                conversation TEXT NOT NULL, position INTEGER NOT NULL, data TEXT NOT NULL,
                PRIMARY KEY(conversation, position)
            );
            CREATE INDEX IF NOT EXISTS by_asset ON conversations(asset, updated);
        """)
        return db

    def read(self, key):
        if not re.fullmatch("[a-f0-9]{32}", key):
            raise ValueError("Неверный идентификатор чата.")
        if self.path.exists():
            with closing(self.connect()) as db:
                db.execute("BEGIN")
                row = db.execute("SELECT metadata FROM conversations WHERE id=?", (key,)).fetchone()
                if row:
                    turns = db.execute("SELECT data FROM turns WHERE conversation=? ORDER BY position", (key,))
                    return json.loads(row[0]) | {"turns": [json.loads(t[0]) for t in turns]}
        path = self.folder/f"{key}.json"
        if path.exists():
            return json.loads(path.read_text())
        return {"id": key, "turns": [], "recent": []}

    def save(self, state):
        key, turns = state["id"], state["turns"]
        meta = {k: v for k, v in state.items() if k != "turns"}
        with closing(self.connect()) as db, db:
            db.execute("INSERT OR REPLACE INTO conversations VALUES (?,?,?,?)",
                       (key, state.get("asset"), turns[-1].get("created") if turns else None, encode(meta)))
            # Completed turns are immutable. Also persist a previous interrupted turn on restart.
            count = db.execute("SELECT count(*) FROM turns WHERE conversation=?", (key,)).fetchone()[0]
            start = max(0, count-1)
            db.executemany("INSERT OR REPLACE INTO turns VALUES (?,?,?)",
                           ((key, i, encode(turns[i])) for i in range(start, len(turns))))

    def chats(self, asset):
        if not self.path.exists():
            return []
        with closing(self.connect()) as db:
            rows = db.execute("""SELECT c.id, t.data FROM conversations c JOIN turns t
                                 ON c.id=t.conversation AND t.position=0
                                 WHERE c.asset=? ORDER BY c.updated DESC""", (asset,))
            return [{"id": key, "title": json.loads(raw)["text"][:60]} for key, raw in rows]
