"""Offline checks for the image-based institute deployment guard."""

import copy

import pytest

from containers.college import live_preflight as guard


def digest(char):
    return "sha256:" + char * 64


def fixture():
    workers = dict(zip(guard.WORKERS, (digest("a"), digest("b")), strict=True))
    return {
        "services": {
            "backend": {
                "image": digest("c"),
                "environment": {
                    "ASTROAGENT_PLOT_EXECUTION_ENABLED": "true",
                    "ASTROAGENT_PLOT_EXECUTOR_BOUNDARY": guard.BOUNDARY,
                    "ASTROAGENT_PLOT_EXECUTOR_TOKEN": "a" * 64,
                    "ADS_API_TOKEN": "synthetic-ads-secret",
                    **workers,
                },
                "networks": {"database": None, "execution": None},
                "volumes": [
                    {"type": "volume", "source": "app_data", "target": "/var/lib/astroagent"}
                ],
            },
            "frontend": {"image": digest("d")},
            "postgres": {"image": "persistent-pg"},
            "ingress": {"image": "persistent-caddy"},
            "latex-compiler": {"image": "persistent-latex"},
            "plot-executor": {
                "image": digest("e"),
                "environment": {
                    "ASTROAGENT_EXECUTOR_DAEMON_BOUNDARY": guard.BOUNDARY,
                    guard.SANDBOX: digest("f"),
                    **workers,
                },
                "read_only": True,
                "cap_drop": ["ALL"],
                "security_opt": ["no-new-privileges:true"],
                "user": "10001:10001",
                "networks": {"execution": None},
                "volumes": [
                    {
                        "type": "bind",
                        "source": guard.RUNTIME_DIRECTORY,
                        "target": "/run/plot-engine",
                        "read_only": True,
                    },
                    {
                        "type": "bind",
                        "source": "/private/token",
                        "target": "/run/secrets/executor_token",
                        "read_only": True,
                    },
                    {
                        "type": "volume",
                        "source": "executor_ledger",
                        "target": "/var/lib/astroagent-executor",
                    },
                ],
            },
        },
        "networks": {"database": {"internal": True}, "execution": {"internal": True}},
    }


def test_release_image_change_preserves_all_private_deployment_settings():
    old = fixture()
    fingerprint = guard.contract_fingerprint(old)
    new = copy.deepcopy(old)
    for name in ("backend", "frontend", "plot-executor"):
        new["services"][name]["image"] = digest("1")
    for name in ("backend", "plot-executor"):
        for key in guard.WORKERS:
            new["services"][name]["environment"][key] = digest("2")
    new["services"]["plot-executor"]["environment"][guard.SANDBOX] = digest("3")
    guard.ensure_preserved(new, fingerprint)
    assert old["services"]["backend"]["environment"]["ADS_API_TOKEN"] == "synthetic-ads-secret"
    assert fingerprint != "synthetic-ads-secret"


@pytest.mark.parametrize("field", ["ADS_API_TOKEN", "ASTROAGENT_PLOT_EXECUTOR_TOKEN"])
def test_lost_credential_or_overlay_stops_update_without_logging_value(field):
    baseline = fixture()
    edited = copy.deepcopy(baseline)
    edited["services"]["backend"]["environment"][field] = "b" * 64
    with pytest.raises(guard.ContractError, match="Non-image deployment settings changed") as exc:
        guard.ensure_preserved(edited, guard.contract_fingerprint(baseline))
    assert "synthetic-ads-secret" not in str(exc.value)
    assert "b" * 64 not in str(exc.value)


@pytest.mark.parametrize(
    "mutate",
    [
        lambda c: c["services"].pop("plot-executor"),
        lambda c: c["services"]["backend"]["environment"].update(
            ASTROAGENT_PLOT_EXECUTION_ENABLED="false"
        ),
        lambda c: c["services"]["plot-executor"]["environment"].pop(guard.SANDBOX),
        lambda c: c["services"]["plot-executor"].update(privileged=True),
        lambda c: c["services"]["plot-executor"].update(ports=["0.0.0.0:8090:8090"]),
        lambda c: c["services"]["plot-executor"]["volumes"][0].update(source="/var/run"),
        lambda c: c["services"]["backend"]["volumes"].append(
            {"type": "bind", "source": "/var/run/docker.sock", "target": "/var/run/docker.sock"}
        ),
        lambda c: c["networks"]["execution"].update(internal=False),
        lambda c: c["services"]["frontend"].update(networks={"execution": None}),
        lambda c: c["services"]["plot-executor"].update(read_only=False),
        lambda c: c["services"]["plot-executor"]["environment"].update(
            ASTROAGENT_PLOT_PYTHON_IMAGE=digest("9")
        ),
    ],
)
def test_incomplete_or_unsafe_deployment_fails_before_worker_probe(mutate):
    config = fixture()
    mutate(config)
    with pytest.raises(guard.ContractError):
        guard.contract_fingerprint(config)


def daemon_info():
    return {
        "OSType": "linux",
        "SecurityOptions": ["name=seccomp,profile=builtin", "name=rootless"],
        "CgroupDriver": "systemd",
        "CgroupVersion": "2",
        "MemoryLimit": True,
        "PidsLimit": True,
        "CpuCfsQuota": True,
        "SwapLimit": True,
    }


def test_rootless_does_not_require_unsupported_per_container_apparmor():
    guard.validate_daemon(daemon_info())


@pytest.mark.parametrize(
    "change",
    [
        {"MemoryLimit": False},
        {"CgroupVersion": "1"},
        {"CgroupDriver": "cgroupfs"},
        {"SecurityOptions": ["name=seccomp,profile=builtin"]},
        {"SecurityOptions": ["name=rootless", "name=seccomp,profile=unconfined"]},
    ],
)
def test_docker_security_or_resource_regression_stops_update(change):
    with pytest.raises(guard.ContractError):
        guard.validate_daemon(daemon_info() | change)


def test_post_switch_probe_checks_both_executor_apis_and_no_credentials_in_command(monkeypatch):
    commands = []

    def capture(command, label, timeout=30):
        commands.append(command)
        return digest("f") if "inspect" in command else ""

    monkeypatch.setattr(guard, "capture", capture)
    guard.runtime_probe(["docker", "compose"], fixture(), "v2.8.13")
    assert commands[0][2] == "unix://" + guard.RUNTIME_DIRECTORY + "/docker.sock"
    script = commands[1][-1]
    assert "c.probe()" in script and "'/v1/sandbox/status'" in script
    assert "'2.8.13'" in script and digest("f") in script
    assert "Settings().ads_api_token" in script
    assert "synthetic-ads-secret" not in script


def test_cli_stops_on_lost_ads_before_any_runtime_call(monkeypatch, capsys):
    old = fixture()
    broken = copy.deepcopy(old)
    broken["services"]["backend"]["environment"].pop("ADS_API_TOKEN")
    monkeypatch.setattr(guard.os, "geteuid", lambda: 0)
    monkeypatch.setattr(guard, "compose_command", lambda: ["docker", "compose"])
    monkeypatch.setattr(guard, "capture", lambda *args, **kwargs: guard.json.dumps(broken))
    monkeypatch.setattr(guard, "check_host_daemon", lambda: pytest.fail("must stop before probe"))
    result = guard.main(["--contract-only", "--expect-contract", guard.contract_fingerprint(old)])
    captured = capsys.readouterr()
    assert result == 1 and not captured.out
    assert "Non-image deployment settings changed" in captured.err
    assert "synthetic-ads-secret" not in captured.err


def test_cli_staged_guard_then_runtime_probe_failure(monkeypatch, capsys):
    config = fixture()
    calls = []
    monkeypatch.setattr(guard.os, "geteuid", lambda: 0)
    monkeypatch.setattr(guard, "compose_command", lambda: ["docker", "compose"])

    def capture(command, label, timeout=30):
        calls.append(command)
        assert command == ["docker", "compose", "config", "--format", "json"]
        return guard.json.dumps(config)

    monkeypatch.setattr(guard, "capture", capture)
    monkeypatch.setattr(guard, "check_host_daemon", lambda: calls.append("daemon"))

    def probe(compose, config, version):
        assert version == "v2.8.13"
        calls.append("probe")
        raise guard.ContractError("Backend executor and credential readiness failed")

    monkeypatch.setattr(guard, "runtime_probe", probe)
    fingerprint = guard.contract_fingerprint(config)
    assert guard.main(["--contract-only", "--expect-contract", fingerprint]) == 0
    assert calls == [["docker", "compose", "config", "--format", "json"]]
    assert capsys.readouterr().out.strip() == fingerprint
    assert guard.main(["--expect-contract", fingerprint, "--version", "v2.8.13"]) == 1
    assert calls[-2:] == ["daemon", "probe"]
    result = capsys.readouterr()
    assert not result.out and "readiness failed" in result.err


def test_command_errors_never_leak_compose_credentials(monkeypatch):
    command = ["docker", "compose", "config", "--format", "json"]

    def fail(*args, **kwargs):
        assert kwargs["capture_output"] is True
        raise guard.subprocess.CalledProcessError(1, command, stderr=b"synthetic-ads-secret")

    monkeypatch.setattr(guard.subprocess, "run", fail)
    with pytest.raises(guard.ContractError, match="Effective Compose preflight failed") as exc:
        guard.capture(command, "Effective Compose preflight")
    assert "synthetic-ads-secret" not in str(exc.value)


def test_cli_tool_only_accepts_root_owned_effective_files(monkeypatch, capsys):
    monkeypatch.setattr(guard.os, "geteuid", lambda: 1000)
    monkeypatch.setattr(guard, "compose_command", lambda: pytest.fail("untrusted user must stop"))
    assert guard.main([]) == 1
    assert "trusted institute administrator" in capsys.readouterr().err
