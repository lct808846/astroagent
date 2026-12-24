import datetime as dt
import runpy
from pathlib import Path

audit = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/check_pillow_audit.py"))


def test_narrow_pillow_exception():
    today = dt.date(2026, 12, 24)
    check = audit["eligible"]
    issue = {"id": audit["CVE"], "fix_versions": []}
    dep = {"name": "pillow", "version": "13.0.0", "vulns": [issue]}
    report = {"dependencies": [dep]}
    assert check(report, today)
    assert not check(report, audit["END"])
    assert not check({"dependencies": [dep, dep]}, today)
    for change in (
        {"name": "other"},
        {"version": "13.0.1"},
        {"vulns": [dict(issue, id="other")]},
        {"vulns": [dict(issue, fix_versions=["13.0.1"])]},
    ):
        assert not check({"dependencies": [dep | change]}, today)
