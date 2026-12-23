"""Pull only the tested main tip. Never run repository scripts on the host."""
import gzip
import http.client
import json
import time
import base64
import os
import pathlib
import re
import subprocess
import tempfile
import urllib.request
import urllib.parse

ROOT = pathlib.Path("/opt/firmament")
REPO = "lct808846/astroagent"
API = "https://api.github.com/repos/" + REPO
PINNED = ("frontend/package.json", "frontend/package-lock.json",
          "containers/application/requirements-runtime.lock", "pyproject.toml")


def get(path):
    req = urllib.request.Request(API + path, headers={"Accept-Encoding": "gzip"})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=40) as response:
                payload = response.read()
                if response.headers.get("Content-Encoding") == "gzip":
                    payload = gzip.decompress(payload)
                return json.loads(payload)
        except (OSError, EOFError, http.client.HTTPException, ValueError):
            if attempt == 2:
                raise
            time.sleep(3)


def ready(sha):
    runs = get("/actions/runs?branch=main&event=push&head_sha=" + sha)["workflow_runs"]
    for workflow in ("test.yml", "college.yml"):
        match = next((r for r in runs if r["path"] == ".github/workflows/" + workflow
                      and r["head_sha"] == sha and r["head_branch"] == "main"
                      and r["event"] == "push" and r["head_repository"]["full_name"] == REPO), None)
        if not match or match["conclusion"] != "success":
            return False
    return True


def download(sha, target):
    import hashlib
    tree = get("/git/trees/" + sha + "?recursive=1")
    if tree["truncated"]:
        raise ValueError("Incomplete Git tree")
    current = ROOT / "releases" / (ROOT / "current").read_text().strip()
    for item in tree["tree"]:
        name = item["path"]
        if item["type"] != "blob" or not (name.startswith(("src/", "frontend/")) or name in PINNED):
            continue
        if ".." in name.split("/") or name.startswith("/") or item["mode"] not in ("100644", "100755"):
            raise ValueError("Invalid source path")
        def matches(data):
            header = f"blob {len(data)}\0".encode()
            return hashlib.sha1(header + data).hexdigest() == item["sha"]
        local = ROOT / "baseline" / name if name in PINNED else current / name
        data = local.read_bytes() if local.is_file() else b""
        if not matches(data):
            if name in PINNED:
                raise RuntimeError("Refresh offline dependencies before deploying " + name)
            try:
                url = f"https://raw.githubusercontent.com/{REPO}/{sha}/{urllib.parse.quote(name)}"
                with urllib.request.urlopen(url, timeout=12) as response:
                    data = response.read()
            except (OSError, http.client.HTTPException):
                data = base64.b64decode(get("/git/blobs/" + item["sha"])["content"])
            if not matches(data):
                raise ValueError("Unexpected file content")
        dest = target / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
    for name in (*PINNED, "frontend/server.mjs", "src/astroagent/main.py"):
        if not (target / name).is_file():
            raise ValueError("Missing required file " + name)


def main():
    os.umask(0o022)
    os.chdir(ROOT)
    sha = get("/commits/main")["sha"]
    if not re.fullmatch("[0-9a-f]{40}", sha):
        raise ValueError("Invalid revision")
    if sha == (ROOT / "current").read_text().strip() or not ready(sha):
        print("No new approved main revision", sha)
        return
    release = ROOT / "releases" / sha
    if not release.exists():
        with tempfile.TemporaryDirectory(dir=ROOT) as folder:
            target = pathlib.Path(folder) / "source"
            download(sha, target)
            target.rename(release)
    if get("/commits/main")["sha"] == sha:
        subprocess.run(["bash", "apply.sh", sha], check=True)


if __name__ == "__main__":
    main()

