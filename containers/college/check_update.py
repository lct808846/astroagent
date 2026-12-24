"""Offline checks for the candidate selector and dependency guard."""
from pathlib import Path
from unittest.mock import patch

import poll

sha = "a" * 40


def run(name, branch="main", result="success"):
    return dict(id=1, head_repository=dict(full_name=poll.REPO), event="push",
                head_sha=sha, head_branch=branch, conclusion=result,
                path=".github/workflows/" + name + ".yml")


def accepted(main, tags=()):
    with patch.object(poll, "get", side_effect=[dict(workflow_runs=main), dict(workflow_runs=tags)]):
        return poll.ready(sha)


gate = run("college")
assert accepted([gate, run("test")])
assert not accepted([gate, run("test", result="failure")])
assert not accepted([gate, run("test", result=None)])
assert not accepted([gate, dict(run("test"), head_sha="b" * 40)])
tags = [run("college", "v2.8.0"), run("release", "v2.8.0")]
assert accepted([], tags)
assert not accepted([gate, run("test", result="failure")], tags)
assert not accepted([], [tags[0], run("release", "v2.7.9")])
for name in poll.PINNED:
    data = Path(name).read_bytes()
    key = poll.dependency_key(name, data)
    if name.endswith(".json"):
        import json
        doc = json.loads(data)
        doc["version"] = "10.0.0"
        if "packages" in doc:
            doc["packages"][""]["version"] = "10.0.0"
        assert key == poll.dependency_key(name, json.dumps(doc).encode())
        doc["dependencies"] = {"different": "0"}
        assert key != poll.dependency_key(name, json.dumps(doc).encode())
    else:
        assert key != poll.dependency_key(name, data + b"newdep==2\n")
