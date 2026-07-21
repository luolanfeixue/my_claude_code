import json, time, pathlib

class Trace:
    def __init__(self, path="trace.jsonl"):
        self.path = pathlib.Path(path)

    def log(self, kind, payload):
        with self.path.open("a") as f:
            f.write(json.dumps({"t": time.time(), "kind": kind, "data": payload}, default=str) + "\n")

    def clear(self):
        if self.path.exists():
            self.path.unlink()
