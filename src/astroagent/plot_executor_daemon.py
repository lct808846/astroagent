"""Trusted plotting & V2.7 scientific sandbox brokers using isolated, temporary input volumes."""

import io
import json
import os
import re
import subprocess
import tarfile
import time
from contextlib import contextmanager

from astroagent.errors import ServiceError
from astroagent.plot_sandbox import IMAGE, Sandbox, unavailable

SANDBOX_LANGUAGES = {
    "python": "entrypoint.py",
    "jupyter": "notebook.ipynb",
    "r": "entrypoint.R",
    "c": "entrypoint.c",
    "cpp": "entrypoint.cpp",
    "fortran": "entrypoint.f90",
}
SAFE_INPUT_NAME = re.compile(r"^[A-Za-z0-9._\-\u4e00-\u9fff ()\[\]+]{1,120}$")
MAX_SANDBOX_OUTPUT_FILES = 32
MAX_SANDBOX_TOTAL_OUTPUT = 16 * 1024**2
MAX_SANDBOX_LOG = 192 * 1024


class DockerVolumeSandbox(Sandbox):
    """Use the broker's dedicated socket and never expose it to a job."""

    socket = "unix:///var/run/docker.sock"

    def __init__(self, settings, owner):
        Sandbox.__init__(self, settings)
        self.owner = owner
        self.settings.plot_executor_owner = owner
        self.deadline = None

    def call(self, *args, timeout=10, input=None):
        if not self.docker:
            raise unavailable()
        cleanup = args[0] == "rm" or args[:2] == ("volume", "rm")
        if self.deadline is not None and not cleanup:
            timeout = min(timeout, self.deadline - time.monotonic())
            if timeout <= 0:
                raise subprocess.TimeoutExpired("isolated-executor", 60)
        env = {key: os.environ[key] for key in ("PATH", "LANG") if key in os.environ}
        env["DOCKER_CONFIG"] = "/tmp/empty-docker-config"
        result = subprocess.run(
            [self.docker, "--host", self.socket, *args],
            input=input,
            capture_output=True,
            timeout=min(timeout, 3) if cleanup else timeout,
            env=env,
        )
        if result.returncode or len(result.stdout) > 20 * 1024**2:
            raise unavailable()
        return result.stdout

    def volume_name(self, run_id):
        return "astroagent-input-" + self.owner + "-" + run_id

    @contextmanager
    def inputs(self, proposal, data, run_id, image):
        volume = self.volume_name(run_id)
        seed = "astroagent-seed-" + run_id
        created = seeded = False
        try:
            # Refuse existing names; never adopt an unrelated volume or container.
            existing = self.call(
                "volume", "ls", "--filter", "name=^" + volume + "$", "--format", "{{.Name}}"
            )
            if existing.strip():
                raise unavailable()
            self.call(
                "volume", "create", "--label", "org.astroagent.executor-owner=" + self.owner, volume
            )
            created = True
            self.call(
                "create",
                "--name",
                seed,
                "--label",
                "org.astroagent.executor-owner=" + self.owner,
                "--pull",
                "never",
                "--network",
                "none",
                "--read-only",
                "--user",
                "65532:65532",
                "--cap-drop",
                "ALL",
                "--security-opt",
                "no-new-privileges=true",
                "--mount",
                "type=volume,src=" + volume + ",dst=/input,volume-nocopy",
                "--entrypoint",
                "/usr/local/bin/python3",
                image,
                "-V",
            )
            seeded = True
            stream = io.BytesIO()
            with tarfile.open(fileobj=stream, mode="w") as archive:
                suffix = "py" if proposal["engine"] == "python" else "plt"
                for name, raw in (
                    ("data.csv", data),
                    ("script." + suffix, proposal["script"].encode()),
                ):
                    member = tarfile.TarInfo(name)
                    member.size, member.mode, member.uid, member.gid = len(raw), 0o444, 65532, 65532
                    archive.addfile(member, io.BytesIO(raw))
            self.call("cp", "-a", "-", seed + ":/input", input=stream.getvalue())
            self.call("rm", "--force", seed)
            seeded = False
            yield "type=volume,src=" + volume + ",dst=/input,readonly,volume-nocopy"
        finally:
            try:
                if seeded:
                    self.call("rm", "--force", seed)
            finally:
                if created:
                    self.call("volume", "rm", volume)

    def valid_input_mount(self, mount, run_id):
        return mount.get("Type") == "volume" and mount.get("Name") == self.volume_name(run_id)

    def cleanup_owned(self, run_id):
        try:
            label = "label=org.astroagent.executor-owner=" + self.owner
            names = (
                self.call("ps", "-a", "--filter", label, "--format", "{{.Names}}")
                .decode()
                .splitlines()
            )
            for name in (
                "astroagent-plot-" + run_id,
                "astroagent-sandbox-" + run_id,
                "astroagent-seed-" + run_id,
            ):
                if name in names:
                    self.call("rm", "--force", name)
            volumes = (
                self.call("volume", "ls", "--filter", label, "--format", "{{.Name}}")
                .decode()
                .splitlines()
            )
            if self.volume_name(run_id) in volumes:
                self.call("volume", "rm", self.volume_name(run_id))
            return True
        except Exception:
            return False

    def _verify_daemon_boundary(self):
        info = json.loads(self.call("info", "--format", "{{json .}}"))
        if info.get("OSType") != "linux" or not any(
            "seccomp" in s for s in info.get("SecurityOptions", [])
        ):
            raise unavailable()
        if any("unconfined" in s for s in info.get("SecurityOptions", [])):
            raise unavailable()
        if any(info.get(key) for key in ("Warnings",)) or not all(
            info.get(key) for key in ("MemoryLimit", "PidsLimit", "CpuCfsQuota", "SwapLimit")
        ):
            raise unavailable()
        return info

    def admit_sandbox(self):
        image = getattr(self.settings, "sandbox_image", "") or ""
        if not self.docker or not IMAGE.fullmatch(image):
            raise unavailable()
        try:
            self._verify_daemon_boundary()
            detail = json.loads(self.call("image", "inspect", image))[0]
            config = detail.get("Config", {})
            if (
                detail.get("Os") != "linux"
                or config.get("Volumes")
                or config.get("Labels", {}).get("org.astroagent.sandbox-protocol") != "1"
            ):
                raise unavailable()
            return image, detail["Id"]
        except ServiceError:
            raise
        except Exception as exc:
            raise unavailable() from exc

    def probe_sandbox_versions(self, admitted):
        image, _ = admitted
        raw = self.call(
            "run",
            "--rm",
            "--pull",
            "never",
            "--network",
            "none",
            "--read-only",
            "--user",
            "65532:65532",
            "--cap-drop",
            "ALL",
            "--security-opt",
            "no-new-privileges=true",
            "--memory",
            "256m",
            "--memory-swap",
            "256m",
            "--cpus",
            "1",
            "--pids-limit",
            "32",
            "--tmpfs",
            "/tmp:rw,noexec,nosuid,nodev,size=16m,mode=1777",
            "--tmpfs",
            "/output:rw,noexec,nosuid,nodev,size=8m,mode=1777",
            "--entrypoint",
            "/usr/local/bin/python3",
            image,
            "-I",
            "/opt/sandbox_worker.py",
            "capabilities",
            timeout=15,
        )
        parsed = json.loads(raw.decode("utf-8"))
        versions = parsed.get("versions")
        if not isinstance(versions, dict):
            raise unavailable()
        return {str(k): str(v)[:120] for k, v in versions.items()}

    @contextmanager
    def sandbox_inputs(self, language, code_bytes, extra_files, run_id, image):
        entry_name = SANDBOX_LANGUAGES.get(language)
        if not entry_name:
            raise ValueError("Unsupported language")
        volume = self.volume_name(run_id)
        seed = "astroagent-seed-" + run_id
        created = seeded = False
        try:
            existing = self.call(
                "volume", "ls", "--filter", "name=^" + volume + "$", "--format", "{{.Name}}"
            )
            if existing.strip():
                raise unavailable()
            self.call(
                "volume", "create", "--label", "org.astroagent.executor-owner=" + self.owner, volume
            )
            created = True
            self.call(
                "create",
                "--name",
                seed,
                "--label",
                "org.astroagent.executor-owner=" + self.owner,
                "--pull",
                "never",
                "--network",
                "none",
                "--read-only",
                "--user",
                "65532:65532",
                "--cap-drop",
                "ALL",
                "--security-opt",
                "no-new-privileges=true",
                "--mount",
                "type=volume,src=" + volume + ",dst=/input,volume-nocopy",
                "--entrypoint",
                "/usr/local/bin/python3",
                image,
                "-V",
            )
            seeded = True
            stream = io.BytesIO()
            with tarfile.open(fileobj=stream, mode="w") as archive:
                items = [(entry_name, code_bytes)]
                for fname, raw in extra_files.items():
                    if (
                        not SAFE_INPUT_NAME.fullmatch(fname)
                        or len(fname.encode("utf-8")) > 255
                        or fname in (".", "..", entry_name)
                        or ".." in fname
                    ):
                        raise ValueError("Invalid input filename")
                    items.append((fname, raw))
                for name, raw in items:
                    member = tarfile.TarInfo(name)
                    member.size, member.mode, member.uid, member.gid = len(raw), 0o444, 65532, 65532
                    archive.addfile(member, io.BytesIO(raw))
            self.call("cp", "-a", "-", seed + ":/input", input=stream.getvalue())
            self.call("rm", "--force", seed)
            seeded = False
            yield "type=volume,src=" + volume + ",dst=/input,readonly,volume-nocopy"
        finally:
            try:
                if seeded:
                    self.call("rm", "--force", seed)
            finally:
                if created:
                    self.call("volume", "rm", volume)

    def run_sandbox(self, language, code_bytes, extra_files, run_id, admitted):
        image, image_id = admitted
        container = "astroagent-sandbox-" + run_id
        tmp_exec_opt = "exec" if language in ("c", "cpp", "fortran") else "noexec"
        with self.sandbox_inputs(language, code_bytes, extra_files, run_id, image) as input_mount:
            created = False
            try:
                self.call(
                    "create",
                    "--name",
                    container,
                    "--label",
                    "org.astroagent.sandbox-job=1",
                    "--label",
                    "org.astroagent.executor-owner=" + self.owner,
                    "--pull",
                    "never",
                    "--network",
                    "none",
                    "--read-only",
                    "--user",
                    "65532:65532",
                    "--cap-drop",
                    "ALL",
                    "--security-opt",
                    "no-new-privileges=true",
                    "--memory",
                    "512m",
                    "--memory-swap",
                    "512m",
                    "--cpus",
                    "1",
                    "--pids-limit",
                    "64",
                    "--ulimit",
                    "nofile=128:128",
                    "--ulimit",
                    "fsize=16777216:16777216",
                    "--log-driver",
                    "none",
                    "--no-healthcheck",
                    "--mount",
                    input_mount,
                    "--tmpfs",
                    "/output:rw,noexec,nosuid,nodev,size=128m,mode=1777",
                    "--tmpfs",
                    f"/tmp:rw,{tmp_exec_opt},nosuid,nodev,size=128m,mode=1777",
                    "--workdir",
                    "/output",
                    "--entrypoint",
                    "/usr/local/bin/python3",
                    image,
                    "-I",
                    "/opt/sandbox_worker.py",
                    language,
                )
                created = True
                details = json.loads(self.call("inspect", container))[0]
                host = details["HostConfig"]
                mounts = [m for m in details["Mounts"] if m.get("Type") != "tmpfs"]
                if (
                    details["Image"] != image_id
                    or host["NetworkMode"] != "none"
                    or host.get("Privileged")
                    or details["Config"].get("User") != "65532:65532"
                    or "ALL" not in host.get("CapDrop", [])
                    or not any(
                        "no-new-privileges" in value for value in host.get("SecurityOpt", [])
                    )
                    or not host["ReadonlyRootfs"]
                    or host["Memory"] != 512 * 1024**2
                    or host["MemorySwap"] != 512 * 1024**2
                    or host["PidsLimit"] != 64
                    or host["NanoCpus"] != 1000000000
                    or len(mounts) != 1
                    or mounts[0].get("RW")
                    or mounts[0].get("Destination") != "/input"
                    or not self.valid_input_mount(mounts[0], run_id)
                ):
                    raise unavailable()
                raw = self.call("start", "--attach", container, timeout=55)
                status = {}
                stdout_text = ""
                stderr_text = ""
                files: dict[str, bytes] = {}
                total_out = 0
                with tarfile.open(fileobj=io.BytesIO(raw)) as archive:
                    for member in archive.getmembers():
                        if not member.isfile():
                            continue
                        if member.name == "status.json" and member.size <= 64 * 1024:
                            status = json.loads(archive.extractfile(member).read().decode("utf-8"))
                        elif member.name == "stdout.log":
                            stdout_text = (
                                archive.extractfile(member)
                                .read(MAX_SANDBOX_LOG)
                                .decode("utf-8", errors="replace")
                            )
                        elif member.name == "stderr.log":
                            stderr_text = (
                                archive.extractfile(member)
                                .read(MAX_SANDBOX_LOG)
                                .decode("utf-8", errors="replace")
                            )
                        elif member.name.startswith("files/"):
                            rel = member.name[len("files/") :].strip("/")
                            parts = [p for p in rel.split("/") if p]
                            if (
                                not parts
                                or any(p in (".", "..") for p in parts)
                                or len(files) >= MAX_SANDBOX_OUTPUT_FILES
                                or total_out + member.size > MAX_SANDBOX_TOTAL_OUTPUT
                            ):
                                continue
                            data = archive.extractfile(member).read(member.size + 1)
                            files["/".join(parts)] = data
                            total_out += len(data)
                if not status:
                    raise ServiceError(422, "sandbox_output_invalid", "沙箱未返回有效状态。")
                return status, stdout_text, stderr_text, files, image_id
            except subprocess.TimeoutExpired as exc:
                raise ServiceError(
                    504,
                    "sandbox_execution_timeout",
                    "沙箱执行超时，容器已请求强制清理。",
                ) from exc
            finally:
                if created:
                    self.call("rm", "--force", container)


class DockerDesktopSandbox(DockerVolumeSandbox):
    def _verify_daemon_boundary(self):
        info = super()._verify_daemon_boundary()
        if "docker desktop" not in str(info.get("OperatingSystem", "")).lower():
            raise unavailable()
        return info

    def admit(self, engine):
        info = json.loads(self.call("info", "--format", "{{json .}}"))
        if "docker desktop" not in str(info.get("OperatingSystem", "")).lower():
            raise unavailable()
        return super().admit(engine)


class RootlessDockerSandbox(DockerVolumeSandbox):
    socket = "unix:///run/plot-engine/docker.sock"

    def _verify_daemon_boundary(self):
        info = super()._verify_daemon_boundary()
        if (
            "name=rootless" not in info.get("SecurityOptions", [])
            or info.get("CgroupDriver") != "systemd"
            or str(info.get("CgroupVersion")) != "2"
        ):
            raise unavailable()
        return info

    def admit(self, engine):
        info = json.loads(self.call("info", "--format", "{{json .}}"))
        if (
            "name=rootless" not in info.get("SecurityOptions", [])
            or info.get("CgroupDriver") != "systemd"
            or str(info.get("CgroupVersion")) != "2"
        ):
            raise unavailable()
        return super().admit(engine)
