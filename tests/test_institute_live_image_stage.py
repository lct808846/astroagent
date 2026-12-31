"""Offline tests of retry-only, digest-pinned image staging before service changes."""

import json
import subprocess
from unittest.mock import Mock

import pytest

from containers.college import live_image_stage as stage


def ref(component, char="a", namespace="siderfolio"):
    return f"ghcr.io/lct808846/{namespace}-{component}@sha256:{char * 64}"


class FakeDocker:
    def __init__(self):
        self.present = set()
        self.calls = []
        self.failures = {}
        self.now = 0
        self.sleep = Mock(side_effect=self.advance)
        self.log = Mock()
        self.verify = True

    def advance(self, seconds):
        self.now += seconds

    def run(self, cmd, **kwargs):
        assert cmd[:3] == list(stage.DOCKER)
        assert kwargs["timeout"] > 0
        image = cmd[-1]
        if cmd[3] == "image":
            self.calls.append(("inspect", image))
            return subprocess.CompletedProcess(
                cmd,
                0 if image in self.present else 1,
                json.dumps([image] if image in self.present else []),
                "",
            )
        assert cmd[3] == "pull"
        self.calls.append(("pull", image))
        failures = self.failures.get(image, [])
        if failures:
            error = failures.pop(0)
            if error == "timeout":
                self.advance(kwargs["timeout"])
                raise subprocess.TimeoutExpired(cmd, kwargs["timeout"])
            if error == "timeout-complete":
                self.present.add(image)
                self.advance(kwargs["timeout"])
                raise subprocess.TimeoutExpired(cmd, kwargs["timeout"])
            return subprocess.CompletedProcess(cmd, 1, "", error)
        if self.verify:
            self.present.add(image)
        return subprocess.CompletedProcess(cmd, 0, "", "")

    def stage(self, images, **kwargs):
        stage.stage_images(
            images, run=self.run, clock=lambda: self.now, sleep=self.sleep, log=self.log, **kwargs
        )

    @property
    def pulls(self):
        return [image for call, image in self.calls if call == "pull"]


def test_digest_reuse_and_sequential_retry():
    backend, frontend, worker = ref("backend"), ref("frontend"), ref("plot-python")
    docker = FakeDocker()
    docker.present.add(backend)
    docker.failures[frontend] = ["timeout", "unexpected EOF"]
    docker.stage([backend, frontend, worker], per_attempt=100, budget=500)
    assert docker.pulls == [frontend, frontend, frontend, worker]
    assert docker.sleep.call_count == 2
    assert docker.present == {backend, frontend, worker}
    docker.stage([backend, frontend, worker])
    assert docker.pulls == [frontend, frontend, frontend, worker]


def test_interrupted_client_does_not_repull_image_that_completed():
    image = ref("frontend")
    docker = FakeDocker()
    docker.failures[image] = ["timeout-complete"]
    docker.stage([image], per_attempt=100)
    assert docker.pulls == [image]


def test_global_budget_prevents_unbounded_retry():
    docker = FakeDocker()
    image = ref("frontend")
    docker.failures[image] = ["timeout", "timeout"]
    with pytest.raises(stage.StageError, match="budget exhausted"):
        docker.stage([image, ref("backend")], per_attempt=100, budget=120)
    assert docker.pulls == [image, image]
    assert docker.now == 120


def test_failing_image_stops_later_images_and_preserves_cache():
    docker = FakeDocker()
    backend, frontend, worker = ref("backend"), ref("frontend"), ref("sandbox")
    docker.failures[frontend] = ["unexpected EOF"] * 3
    with pytest.raises(stage.StageError, match="retries exhausted"):
        docker.stage([backend, frontend, worker])
    assert docker.pulls == [backend, frontend, frontend, frontend]
    assert docker.present == {backend}
    docker.stage([backend, frontend, worker])
    assert docker.pulls[-2:] == [frontend, worker]


@pytest.mark.parametrize("message", ["unauthorized", "manifest unknown", "no space left on device"])
def test_permanent_failure_is_not_retried_or_logged_raw(message):
    docker = FakeDocker()
    image = ref("frontend")
    docker.failures[image] = [f"{message}: synthetic-sensitive-registry-error"]
    with pytest.raises(stage.StageError, match="administrator review") as error:
        docker.stage([image, ref("backend")])
    assert "synthetic-sensitive" not in str(error.value)
    assert "synthetic-sensitive" not in str(docker.log.call_args_list)
    assert docker.pulls == [image]
    docker.sleep.assert_not_called()


def test_zero_exit_without_exact_digest_is_not_success():
    docker = FakeDocker()
    docker.verify = False
    with pytest.raises(stage.StageError, match="digest could not be verified"):
        docker.stage([ref("frontend")])


@pytest.mark.parametrize(
    "invalid",
    [
        ["ghcr.io/lct808846/astroagent-backend:latest"],
        ["ghcr.io/other/astroagent-backend@sha256:" + "a" * 64],
        [ref("postgres")],
        [ref("latex-compiler")],
        [ref("ingress")],
        [ref("backend"), ref("backend", "b")],
        ["--all-tags"],
        [],
    ],
)
def test_invalid_or_protected_image_stops_before_docker(invalid):
    docker = FakeDocker()
    with pytest.raises(stage.StageError):
        docker.stage(invalid)
    assert docker.calls == []


def test_current_and_legacy_package_names_are_accepted():
    docker = FakeDocker()
    docker.stage([ref("backend", namespace="astroagent"), ref("frontend")])
    assert len(docker.pulls) == 2
