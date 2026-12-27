"""Local transcript store. Writers replace complete snapshots atomically."""
import json
from pathlib import Path


class Memory:
    def __init__(self, folder: Path):
        self.folder = folder

    def read(self, key):
        path = self.folder/f"{key}.json"
        if not path.exists():
            return {"id": key, "turns": [], "recent": []}
        return json.loads(path.read_text())

    def save(self, state):
        self.folder.mkdir(parents=True, exist_ok=True)
        path = self.folder/(state["id"]+".json")
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, ensure_ascii=False, allow_nan=False, indent=2))
        tmp.replace(path)
