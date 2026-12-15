"""Sandbox release handoff with non-networked subprocess doubles."""

import json
import subprocess

import pytest

from scripts import release_assets as release


@pytest.mark.parametrize("fail_probe", [False, True])
def test_broker_upgrade_preserves_existing_deployment_inputs(tmp_path, monkeypatch, fail_probe):
    override = tmp_path / "broker-v27.override.json"
    compose = ["docker", "compose", "-p", "test-broker"]
    application = ["docker", "compose", "-p", "test-app"]
    image_id = "sha256:" + "a" * 64
    images = {
        "sandbox": "ghcr.io/example/fixture-sandbox@sha256:" + "b" * 64,
        "plot-executor": "ghcr.io/example/fixture-plot-executor@sha256:" + "c" * 64,
    }
    monkeypatch.setattr(
        release, "sandbox_broker_compose", lambda root: ("a" * 12, compose, override)
    )

    def capture(args):
        if "info" in args:
            return json.dumps(
                {
                    "SecurityOptions": ["name=rootless"],
                    **dict.fromkeys(("MemoryLimit", "PidsLimit", "CpuCfsQuota", "SwapLimit"), True),
                }
            )
        if "ps" in args:
            return ""
        if "inspect" in args:
            return image_id
        raise AssertionError(args)

    operations = []

    def run(args, **kwargs):
        operations.append(args)
        if args[: len(compose)] == compose and "up" in args and "-f" in args:
            assert json.loads(override.read_text(encoding="utf-8")) == {
                "services": {
                    "plot-executor": {
                        "image": images["plot-executor"],
                        "environment": {"ASTROAGENT_SANDBOX_IMAGE": image_id},
                    }
                }
            }
        if args[: len(application)] == application:
            assert "sandbox/status" in args[-1]
            if fail_probe:
                raise subprocess.CalledProcessError(1, args)
        return subprocess.CompletedProcess(args, 0)

    monkeypatch.setattr(release, "capture", capture)
    monkeypatch.setattr(release.subprocess, "run", run)
    if fail_probe:
        with pytest.raises(ValueError, match="prior broker was restored"):
            release.prepare_sandbox_broker(images, {}, application, tmp_path)
        assert not override.exists()
        assert operations[-1][: len(compose)] == compose
        assert "-f" not in operations[-1]
    else:
        release.prepare_sandbox_broker(images, {}, application, tmp_path)
        assert override.is_file()
