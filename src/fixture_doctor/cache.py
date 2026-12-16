import hashlib
import json
import os
import tempfile
from pathlib import Path

from . import __version__


def cache_key(parts):
    settings, script, suffix, parent, activity, content = parts
    digest = hashlib.sha256(content).hexdigest()
    return json.dumps([settings, script, suffix, parent, activity, digest], separators=(",", ":"), ensure_ascii=True)


def valid_entries(records):
    if not isinstance(records, list):
        return False
    return all(isinstance(item, list) and len(item) == 5 and type(item[0]) is int and item[0] > 0
               and isinstance(item[1], str) and type(item[2]) is bool and isinstance(item[3], str)
               and (item[4] is None or isinstance(item[4], str)) for item in records)


class Cache:
    def __init__(self, path, root, options):
        self.path = path
        self.header = {"format": "fixture-doctor-static-cache-v1", "tool_version": __version__,
                       "root": root.as_posix(), "options": options}
        self.previous = {}
        self.current = {}
        self.hits = 0
        self.misses = 0
        if path.is_symlink():
            raise ValueError("Use a cache path without redirection.")
        if path.is_file():
            data = json.loads(path.read_text(encoding="utf-8-sig"))
            actual = data.get("header", {}) if isinstance(data, dict) else {}
            if not isinstance(actual, dict) or actual.get("format") != self.header["format"]:
                raise ValueError("The chosen cache path contains an unrelated file.")
            if actual == self.header:
                payload = data.get("entries")
                if not isinstance(payload, dict) or any(not valid_entries(records) for records in payload.values()):
                    raise ValueError("The Fixture Doctor cache contains invalid declarations.")
                self.previous = payload
        elif path.exists() or path.is_symlink():
            raise ValueError("Use a regular file for the cache.")

    def __len__(self):
        return len(self.current)

    def __contains__(self, key):
        digest = cache_key(key)
        if digest in self.current or digest in self.previous:
            self.hits += 1
            return True
        self.misses += 1
        return False

    def __getitem__(self, key):
        digest = cache_key(key)
        if digest in self.current:
            return self.current[digest]
        value = self.previous[digest]
        if len(self.current) < 4096:
            self.current[digest] = value
        return value

    def __setitem__(self, key, value):
        self.current[cache_key(key)] = value

    def save(self):
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.path.parent, delete=False) as file:
                temporary = Path(file.name)
                json.dump({"header": self.header, "entries": self.current}, file, ensure_ascii=True)
            os.replace(temporary, self.path)
            temporary = None
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
