"""Pull only the tested main tip. Never run repository scripts on the host."""
import json
import os
import pathlib
import re
import shutil
import subprocess
import tarfile
import tempfile
import urllib.request

ROOT = pathlib.Path("/opt/firmament")
REPO = "lct808846/astroagent"
API = "https://api.github.com/repos/" + REPO
PINNED = ("frontend/package.json", "frontend/package-lock.json",
          "containers/application/requirements-runtime.lock", "pyproject.toml")


def get(path):
    with urllib.request.urlopen(API + path, timeout=30) as response:
        return json.load(response)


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
    url = f"https://codeload.github.com/{REPO}/tar.gz/{sha}"
    with urllib.request.urlopen(url, timeout=90) as response, tarfile.open(fileobj=response, mode="r|gz") as tar:
        for member in tar:
            prefix, _, name = member.name.partition("/")
            if (prefix != "astroagent-" + sha or not member.isfile()
                    or not (name.startswith(("src/", "frontend/")) or name in PINNED)):
                continue
            if ".." in name.split("/") or name.startswith("/"):
                raise ValueError("Invalid source path")
            dest = target / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            with tar.extractfile(member) as src, dest.open("xb") as dst:
                shutil.copyfileobj(src, dst)
    for name in PINNED:
        if (target / name).read_bytes() != (ROOT / "releases/initial" / name).read_bytes():
            raise RuntimeError("Refresh offline dependencies before deploying " + name)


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

