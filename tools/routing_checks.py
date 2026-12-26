"""Independent Python placement oracle plus owned three-Redis routing checks."""
import bisect
import hashlib
import json
from pathlib import Path
import sys

from cache_checks import main


def placement(config):
    points = sorted((hashlib.sha256(f"node:{m['id']}:{i}".encode()).digest(), m["id"])
                    for m in config["members"] for i in range(128))
    positions = [p for p, _ in points]
    def owner(digest):
        return points[bisect.bisect_left(positions, bytes.fromhex(digest)) % len(points)][1]

    return owner


def oracle():
    config = json.loads((Path(__file__).resolve().parents[1] / "config/gateway.json").read_text())
    owner = placement(config)
    owners = {value: owner(hashlib.sha256(value.encode()).hexdigest()) for value in ["", "hello", "world"]}
    assert owners == {"": "cache-a", "hello": "cache-b", "world": "cache-c"}, owners
    canonical = {key: config[key] for key in ["schema_version", "algorithm_version", "membership_version"]}
    canonical["virtual_nodes"] = 128
    canonical["members"] = sorted(config["members"], key=lambda m: m["id"])
    fingerprint = hashlib.sha256(json.dumps(canonical, separators=(",", ":")).encode()).hexdigest()
    print(json.dumps({"independent_python_owners": owners, "sample_config_fingerprint": fingerprint}), flush=True)


if __name__ == "__main__":
    if sys.argv[1:] not in ([], ["--focused"], ["--oracle"]):
        raise SystemExit("usage: python tools/routing_checks.py [--focused|--oracle]")
    oracle()
    if sys.argv[1:] != ["--oracle"]:
        main(routing=True, full=sys.argv[1:] != ["--focused"])
