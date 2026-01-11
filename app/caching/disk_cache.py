import json
import os
import time


class DiskCache:
    def __init__(self, path: str, ttl_hours: float):
        self.path = path
        self.ttl = ttl_hours * 3600.0

    def get(self, key: str):
        data = self._load()
        item = data.get(key)
        if not item:
            return None
        if time.time() - item["ts"] > self.ttl:
            return None
        return item["value"]

    def set(self, key: str, value):
        data = self._load()
        data[key] = {"ts": time.time(), "value": value}
        self._save(data)

    def _load(self):
        if not os.path.exists(self.path):
            return {}
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}

    def _save(self, data):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(data, f)
