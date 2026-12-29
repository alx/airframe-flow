"""Compare two verified Toulouse event snapshots. Emit one JSON change per line."""
import json
import sys
from pathlib import Path


def changes(before, after):
    for key in sorted(before.keys() | after.keys()):
        if before.get(key) != after.get(key):
            action = "add" if key not in before else "remove" if key not in after else "revise"
            yield dict(id=key, action=action, before=before.get(key), after=after.get(key))


if __name__ == "__main__":
    old, new = sys.argv[1:]
    for change in changes(json.loads(Path(old).read_text()), json.loads(Path(new).read_text())):
        print(json.dumps(change, sort_keys=True))
