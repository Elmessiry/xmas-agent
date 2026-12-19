"""Step log: one JSON line per event in logs/run-<time>.jsonl."""
import json
import os
import time


class StepLog:
    def __init__(self, folder):
        os.makedirs(folder, exist_ok=True)
        self.path = os.path.join(folder, time.strftime("run-%Y%m%d-%H%M%S.jsonl"))

    def write(self, kind, **data):
        line = {"t": round(time.time(), 2), "kind": kind, **data}
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(json.dumps(line, ensure_ascii=False, default=str) + "\n")
