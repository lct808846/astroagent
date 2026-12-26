"""Output must be collected before container tmpfs is destroyed."""

import io
import json
import struct
import subprocess
import tarfile
from types import SimpleNamespace
from uuid import uuid4

import pytest

from astroagent.errors import ServiceError
from astroagent.plot_sandbox import Sandbox


def output_archive(*, link=False):
    png = b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR" + struct.pack(">II", 2, 2)
    items = {
        "status.json": b'{"exit_code": 0}',
        "runtime.json": b'{"engine":"python"}',
        "figure.png": png,
        "figure.pdf": b"%PDF-synthetic",
    }
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as archive:
        for name, content in items.items():
            entry = tarfile.TarInfo(name)
            if name == "figure.png" and link:
                entry.type = tarfile.SYMTYPE
                entry.linkname = "/etc/passwd"
                archive.addfile(entry)
            else:
                entry.size = len(content)
                archive.addfile(entry, io.BytesIO(content))
    return buffer.getvalue()


@pytest.mark.parametrize("malicious", [False, True])
def test_streamed_container_output_and_cleanup(tmp_path, monkeypatch, malicious):
    runner = Sandbox(SimpleNamespace(data_dir=tmp_path, plot_timeout_seconds=30))
    actions = []
    details = [
        {
            "Image": "image-id",
            "Config": {"User": "65532:65532"},
            "HostConfig": {
                "NetworkMode": "none",
                "Privileged": False,
                "CapDrop": ["ALL"],
                "SecurityOpt": ["no-new-privileges=true"],
                "ReadonlyRootfs": True,
                "Memory": 256 * 1024**2,
                "MemorySwap": 256 * 1024**2,
                "PidsLimit": 32,
                "NanoCpus": 1000000000,
            },
            "Mounts": [{"Type": "bind", "RW": False, "Destination": "/input"}],
        }
    ]

    def call(*args, timeout=10):
        actions.append(args)
        if args[0] == "inspect":
            return json.dumps(details).encode()
        if args[:2] == ("start", "--attach"):
            return output_archive(link=malicious)
        return b""

    monkeypatch.setattr(runner, "call", call)
    args = (
        {"engine": "python", "script": "pass"},
        b"x\n1\n",
        str(uuid4()),
        ("image-id", "image-id"),
    )
    if malicious:
        with pytest.raises(ServiceError) as exc:
            runner.run(*args)
        assert exc.value.error.code == "plot_output_invalid"
    else:
        files, _ = runner.run(*args)
        assert files["figure.png"].startswith(b"\x89PNG")
        assert files["figure.pdf"].startswith(b"%PDF-")
    assert any(action[:2] == ("start", "--attach") for action in actions)
    assert actions[-1][:2] == ("rm", "--force")


@pytest.mark.parametrize(
    "owner, status, removed",
    [
        ("qa-owner", "created", True),
        ("other-owner", "created", False),
        ("qa-owner", "running", False),
    ],
)
def test_timed_out_create_cleans_only_exact_owned_unstarted_container(
    tmp_path, monkeypatch, owner, status, removed
):
    runner = Sandbox(
        SimpleNamespace(data_dir=tmp_path, plot_timeout_seconds=30, plot_executor_owner="qa-owner")
    )
    identifier = str(uuid4())
    name = "astroagent-plot-" + identifier
    docker_id = "a" * 64
    actions = []

    def call(*args, timeout=10):
        actions.append(args)
        if args[0] == "create":
            raise subprocess.TimeoutExpired("docker create", timeout)
        if args[0] == "inspect":
            return json.dumps(
                [
                    {
                        "Name": "/" + name,
                        "Id": docker_id,
                        "Config": {
                            "Labels": {
                                "org.astroagent.plot-job": "1",
                                "org.astroagent.executor-owner": owner,
                            }
                        },
                        "State": {"Status": status},
                    }
                ]
            ).encode()
        return b""

    monkeypatch.setattr(runner, "call", call)
    with pytest.raises(ServiceError) as exc:
        runner.run(
            {"engine": "python", "script": "pass"}, b"x\n1\n", identifier, ("image-id", "image-id")
        )
    assert exc.value.error.code == "plot_execution_timeout"
    assert ("inspect", name) in actions
    assert (("rm", docker_id) in actions) == removed
    assert not any(action[:2] == ("rm", "--force") for action in actions)
