"""Release migration backup order and fail-closed behaviour (no live database)."""

import subprocess

import pytest

from scripts import release_assets as release


@pytest.mark.parametrize("backup_ok", [False, True])
def test_library_release_backups_before_migration(tmp_path, monkeypatch, backup_ok):
    migration = tmp_path / "0002_library.sql"
    migration.write_text("BEGIN; CREATE SCHEMA research_library; COMMIT;", encoding="utf-8")
    backups = tmp_path / "backups"
    events = []

    def capture(command):
        query = command[-1]
        if "research_library.works" in query:
            return "t" if "apply" in events else "f"
        return "t"

    def run(command, **kwargs):
        if "pg_dump" in command:
            events.append("dump")
            kwargs["stdout"].write(b"PGDMPfixture")
        elif "pg_restore" in command:
            events.append("verify")
            assert kwargs["stdin"].read() == b"PGDMPfixture"
            if not backup_ok:
                raise subprocess.CalledProcessError(1, command)
        elif "psql" in command:
            events.append("apply")
            assert kwargs["input"].startswith("SET ROLE astroagent;\nBEGIN;")
        else:
            raise AssertionError(command)
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(release, "capture", capture)
    monkeypatch.setattr(release.subprocess, "run", run)
    if backup_ok:
        release.migrate_library_v280(["docker", "compose"], "a" * 40, migration, backups)
        assert events == ["dump", "verify", "apply"]
    else:
        with pytest.raises(subprocess.CalledProcessError):
            release.migrate_library_v280(["docker", "compose"], "a" * 40, migration, backups)
        assert events == ["dump", "verify"]
    archive = next(backups.glob("*.dump"))
    assert archive.stat().st_mode & 0o777 == 0o600
