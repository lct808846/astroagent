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


@pytest.mark.parametrize("state", ["old", "new", "unknown", "backup_error"])
def test_library_format_release_gate(tmp_path, monkeypatch, state):
    migration = tmp_path / "0003_library_formats.sql"
    migration.write_text("BEGIN; SELECT 1; COMMIT;", encoding="utf-8")
    backups = tmp_path / "backups"
    old = release.library_format_definition(("pdf", "epub"))
    new = release.library_format_definition(("pdf", "epub", "docx", "txt", "md", "tex", "html"))
    events = []

    def capture(command):
        if "pg_get_constraintdef" in command[-1]:
            return (
                new
                if state == "new" or "apply" in events
                else ("CHECK (false)" if state == "unknown" else old)
            )
        return "t"

    def run(command, **kwargs):
        if "pg_dump" in command:
            events.append("dump")
            kwargs["stdout"].write(b"PGDMPfixture")
        elif "pg_restore" in command:
            events.append("verify")
            if state == "backup_error":
                raise subprocess.CalledProcessError(1, command)
        elif "psql" in command:
            events.append("apply")
            assert kwargs["input"].startswith("SET ROLE astroagent;\nBEGIN;")
        else:
            raise AssertionError(command)
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(release, "capture", capture)
    monkeypatch.setattr(release.subprocess, "run", run)
    if state in ("unknown", "backup_error"):
        with pytest.raises((ValueError, subprocess.CalledProcessError)):
            release.migrate_library_formats_v284(
                ["docker", "compose"], "b" * 40, migration, backups
            )
        assert events == ([] if state == "unknown" else ["dump", "verify"])
    else:
        release.migrate_library_formats_v284(["docker", "compose"], "b" * 40, migration, backups)
        assert events == ([] if state == "new" else ["dump", "verify", "apply"])


@pytest.mark.parametrize("backup_ok", [True, False])
def test_usage_ledger_release_backup_is_private_and_decoded(tmp_path, monkeypatch, backup_ok):
    """The v2.8.7 full dump includes every tenant schema before lazy backfill."""
    events = []

    def run(command, **kwargs):
        if "pg_dump" in command:
            events.append("dump")
            assert "-d" in command and "astroagent" in command
            assert "--schema" not in command and "-n" not in command
            kwargs["stdout"].write(b"PGDMPfull-database")
        elif "pg_restore" in command:
            events.append("decode")
            assert kwargs["stdin"].read() == b"PGDMPfull-database"
            if not backup_ok:
                raise subprocess.CalledProcessError(1, command)
        else:
            raise AssertionError(command)
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(release.subprocess, "run", run)
    backups = tmp_path / "backups"
    if backup_ok:
        release.backup_library_database(
            ["docker", "compose"], "a" * 40, backups, "v2.8.7-usage-ledger"
        )
    else:
        with pytest.raises(subprocess.CalledProcessError):
            release.backup_library_database(
                ["docker", "compose"], "a" * 40, backups, "v2.8.7-usage-ledger"
            )
    assert events == ["dump", "decode"]
    archive = next(backups.glob("*v2.8.7-usage-ledger*.dump"))
    assert archive.stat().st_mode & 0o777 == 0o600
