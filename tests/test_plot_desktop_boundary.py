"""Security checks for the Docker Desktop plotting broker."""

import http.client
import json
import subprocess
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from astroagent.errors import ServiceError
from astroagent.plot_executor_client import ExecutorClient
from astroagent.plot_executor_daemon import DockerDesktopSandbox, RootlessDockerSandbox
from astroagent.plot_executor_server import Executor, Handler
from astroagent.plot_sandbox import ROOTLESS_BOUNDARY, Sandbox


def test_socket_only_mounted_in_unpublished_internal_broker():
    root = Path(__file__).resolve().parents[1]
    legacy = root / "containers" / "legacy"
    base = yaml.safe_load((legacy / "compose.yaml").read_text(encoding="utf-8"))
    overlay = yaml.safe_load((legacy / "compose.plotting.yaml").read_text(encoding="utf-8"))
    broker = overlay["services"]["plot-executor"]
    assert "ports" not in broker and broker["networks"] == ["execution"]
    assert overlay["networks"]["execution"]["internal"] is True
    ingress = base["services"]["ingress"]
    assert ingress["ports"] == ["127.0.0.1:5173:5173"]
    assert "secrets" not in ingress and "docker.sock" not in str(ingress)
    assert "web" not in ingress["networks"] and "edge" in ingress["networks"]
    assert base["networks"]["edge"]["internal"] is True
    assert "ports" not in base["services"]["frontend"]
    mounts = broker["volumes"]
    socket = [
        m for m in mounts if isinstance(m, dict) and m.get("target") == "/var/run/docker.sock"
    ]
    assert len(socket) == 1 and socket[0]["source"] == "/var/run/docker.sock"
    assert all(
        "docker.sock" not in str(base["services"][name].get("volumes", []))
        for name in ("backend", "frontend")
    )
    assert all(
        "docker.sock" not in str(v) for v in overlay["services"]["backend"].get("volumes", [])
    )


def test_untrusted_request_cannot_supply_docker_parameters():
    executor = object.__new__(Executor)
    executor.slot = threading.BoundedSemaphore(1)
    executor.sandbox = SimpleNamespace()
    with pytest.raises(ValueError, match="Unexpected fields"):
        executor.run(
            "00000000-0000-4000-8000-000000000001",
            {
                "engine": "python",
                "script": "pass",
                "data_base64": "",
                "script_sha256": "",
                "data_sha256": "",
                "mount": "/:/host",
            },
        )


def test_broker_cli_does_not_inherit_model_or_database_secrets(monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "synthetic-secret")
    monkeypatch.setenv("ASTROAGENT_DATABASE_URL", "synthetic-database")
    monkeypatch.setattr("astroagent.plot_sandbox.shutil.which", lambda _: "/usr/bin/docker")
    calls = []

    def run(args, **kwargs):
        calls.append((args, kwargs))
        return SimpleNamespace(
            returncode=0, stdout=json.dumps({"OperatingSystem": "Docker Desktop"}).encode()
        )

    monkeypatch.setattr(subprocess, "run", run)
    broker = DockerDesktopSandbox(SimpleNamespace(), "owner")
    broker.call("info", "--format", "{{json .}}")
    args, kwargs = calls[0]
    assert args[:3] == ["/usr/bin/docker", "--host", "unix:///var/run/docker.sock"]
    assert "DEEPSEEK_API_KEY" not in kwargs["env"]
    assert "ASTROAGENT_DATABASE_URL" not in kwargs["env"]


def test_non_desktop_daemon_is_rejected(monkeypatch):
    broker = DockerDesktopSandbox(SimpleNamespace(), "owner")
    monkeypatch.setattr(broker, "call", lambda *args, **kwargs: b'{"OperatingSystem":"Ubuntu"}')
    with pytest.raises(ServiceError) as exc:
        broker.admit("python")
    assert exc.value.error.code == "plot_sandbox_unavailable"


@pytest.mark.parametrize(
    ("options", "driver", "version", "accepted"),
    [
        (["name=rootless"], "systemd", "2", True),
        ([], "systemd", "2", False),
        (["name=rootless"], "none", "2", False),
        (["name=rootless"], "systemd", "1", False),
    ],
)
def test_rootless_broker_requires_cgroups(monkeypatch, options, driver, version, accepted):
    broker = RootlessDockerSandbox(SimpleNamespace(), "owner")
    info = {"SecurityOptions": options, "CgroupDriver": driver, "CgroupVersion": version}
    monkeypatch.setattr(broker, "call", lambda *args: json.dumps(info).encode())
    monkeypatch.setattr(Sandbox, "admit", lambda _, engine: engine)
    if accepted:
        assert broker.admit("python") == "python"
    else:
        with pytest.raises(ServiceError) as exc:
            broker.admit("python")
        assert exc.value.error.code == "plot_sandbox_unavailable"


def test_rootless_client_requires_an_explicit_boundary_from_executor(monkeypatch):
    client = ExecutorClient(
        SimpleNamespace(plot_execution_enabled=False, plot_executor_boundary=ROOTLESS_BOUNDARY)
    )
    monkeypatch.setattr(client, "request", lambda *args, **kwargs: {"ready": True, "images": {}})
    with pytest.raises(ServiceError) as exc:
        client.probe()
    assert exc.value.error.code == "plot_sandbox_unavailable"


def test_client_reads_authenticated_status_from_internal_server(monkeypatch):
    token = "a" * 64
    python_id, gnuplot_id = "sha256:" + "b" * 64, "sha256:" + "c" * 64
    images = {
        "python": {"reference": python_id, "id": python_id},
        "gnuplot": {"reference": gnuplot_id, "id": gnuplot_id},
    }
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.executor = SimpleNamespace(token=token, status=lambda: {"ready": True, "images": images})
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    connection = http.client.HTTPConnection
    monkeypatch.setattr(
        "astroagent.plot_executor_client.http.client.HTTPConnection",
        lambda _host, _port, **kwargs: connection("127.0.0.1", server.server_port, **kwargs),
    )
    settings = SimpleNamespace(
        plot_execution_enabled=True,
        plot_python_image=python_id,
        plot_gnuplot_image=gnuplot_id,
        plot_executor_token=SimpleNamespace(get_secret_value=lambda: token),
        plot_executor_url="http://plot-executor:8090",
        plot_timeout_seconds=30,
    )
    try:
        assert ExecutorClient(settings).probe() == images
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


@pytest.mark.parametrize(
    "name,accepted",
    [
        ("QA_研究院星团 观测(一).pdf", True),
        ("../研究院星团.pdf", False),
        ("研究院星团..pdf", False),
        ("/研究院星团.pdf", False),
        ("星" * 90 + ".pdf", False),
        ("报告\n.pdf", False),
    ],
)
def test_broker_unicode_input_keeps_filename_guard(monkeypatch, name, accepted):
    import io
    import tarfile

    broker = DockerDesktopSandbox(SimpleNamespace(), "owner")
    seeded = []

    def call(*args, **kwargs):
        if args[:2] == ("cp", "-a"):
            with tarfile.open(fileobj=io.BytesIO(kwargs["input"])) as archive:
                seeded.extend(archive.getnames())
        return b""

    monkeypatch.setattr(broker, "call", call)
    if accepted:
        with broker.sandbox_inputs("python", b"pass", {name: b"pdf"}, "qa", "image"):
            assert name in seeded
    else:
        with pytest.raises(ValueError, match="Invalid input filename"):
            with broker.sandbox_inputs("python", b"pass", {name: b"pdf"}, "qa", "image"):
                pytest.fail("unsafe path admitted")
        assert seeded == []
