"""Temporary, fail-closed handling for one unfixed Pillow advisory."""

import datetime as dt
import json
import sys
import urllib.request
from pathlib import Path

END = dt.date(2027, 1, 22)
CVE = "CVE-2026-137940"
GHSA = "GHSA-rr9w-vmjp-9cg9"


def eligible(report, today):
    if not dt.date(2026, 12, 24) <= today < END:
        return False
    issues = []
    for dep in report["dependencies"]:
        if "skip_reason" in dep:
            if dep["name"].lower() != "astroagent":
                return False
            continue
        for vuln in dep["vulns"]:
            issues.append((dep, vuln))
    if len(issues) != 1:
        return False
    dep, vuln = issues[0]
    return (
        dep["name"].lower() == "pillow"
        and dep["version"] == "13.0.0"
        and vuln["id"] in {CVE, GHSA}
        and vuln["fix_versions"] == []
    )


def main():
    report = json.loads(Path(sys.argv[1]).read_text())
    today = dt.datetime.now(dt.UTC).date()
    if not eligible(report, today):
        raise SystemExit("Python audit failed outside the temporary exception")
    with urllib.request.urlopen("https://pypi.org/pypi/pillow/13.0.0/json", timeout=20) as resp:
        advisories = json.load(resp)["vulnerabilities"]
    if len(advisories) != 1 or advisories[0]["id"] != GHSA or advisories[0]["fixed_in"] != []:
        raise SystemExit("Pillow advisory changed; refresh the runtime image and dependency lock")
    with urllib.request.urlopen("https://pypi.org/pypi/pillow/json", timeout=20) as resp:
        latest = json.load(resp)["info"]["version"]
    if latest != "13.0.0":
        raise SystemExit("New Pillow release available; review before deploying")
    print(f"::warning::Pillow 13.0.0 {CVE} remains unfixed. Exception expires {END} UTC.")


if __name__ == "__main__":
    main()
