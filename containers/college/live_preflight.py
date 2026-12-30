"""Root-owned release guard for the image-based research-institute instance.

Only read the effective Compose model and the already-installed rootless runtime.
Never install dependencies, change AppArmor, print credentials or replace services.
The trusted host updater must invoke the guard under its existing deployment lock
and task admission fence; a passing probe does not itself authorize a deployment.
"""

import argparse
import copy
import hashlib
import json
import os
import re
import stat
import subprocess
import sys
from pathlib import Path

ROOT = Path("/opt/firmament-live")
PROJECT = "firmament-live"
BOUNDARY = "linux-rootless-v1"
RUNTIME_DIRECTORY = "/var/lib/firmament-socket"
DIGEST = re.compile(r"sha256:[0-9a-f]{64}")
IMAGE = re.compile(r"(?:[a-zA-Z0-9./_:-]+@)?sha256:[0-9a-f]{64}")
RELEASE_VERSION = re.compile(r"v[0-9]+\.[0-9]+\.[0-9]+")
TOKEN = re.compile(r"[0-9a-f]{64}")
REQUIRED_SERVICES = {
    "backend",
    "frontend",
    "postgres",
    "ingress",
    "latex-compiler",
    "plot-executor",
}
WORKERS = ("ASTROAGENT_PLOT_PYTHON_IMAGE", "ASTROAGENT_PLOT_GNUPLOT_IMAGE")
SANDBOX = "ASTROAGENT_SANDBOX_IMAGE"
SOLID_TRUE = {"1", "true", "yes", "on"}


class ContractError(RuntimeError):
    """An actionable, intentionally credential-free deployment error."""


def require(condition, message):
    if not condition:
        raise ContractError(message)


def enabled(value):
    return str(value).lower() in SOLID_TRUE


def check_immutable(ref):
    return isinstance(ref, str) and IMAGE.fullmatch(ref)


def validate_contract(config):
    """Fail closed for missing/unsafe execution services, independent of version."""
    services = config.get("services", {})
    require(REQUIRED_SERVICES <= services.keys(), "Required institute service is missing.")
    backend, broker = (services[service] for service in ("backend", "plot-executor"))
    env, broker_env = backend.get("environment", {}), broker.get("environment", {})
    require(enabled(env.get("ASTROAGENT_PLOT_EXECUTION_ENABLED")), "Plot execution is disabled.")
    require(
        env.get("ASTROAGENT_PLOT_EXECUTOR_BOUNDARY") == BOUNDARY
        and broker_env.get("ASTROAGENT_EXECUTOR_DAEMON_BOUNDARY") == BOUNDARY,
        "The independent rootless executor boundary is not configured.",
    )
    require(
        isinstance(env.get("ASTROAGENT_PLOT_EXECUTOR_TOKEN"), str)
        and TOKEN.fullmatch(env["ASTROAGENT_PLOT_EXECUTOR_TOKEN"]),
        "The executor credential is missing or malformed.",
    )
    for key in WORKERS:
        require(
            check_immutable(env.get(key)) and env[key] == broker_env.get(key),
            "Plot worker image identities must be pinned and agree.",
        )
    require(check_immutable(broker_env.get(SANDBOX)), "The pinned scientific sandbox is missing.")
    for name in ("backend", "frontend", "plot-executor"):
        require(check_immutable(services[name].get("image")), f"Unpinned {name} image.")
    require(
        not broker.get("privileged")
        and not broker.get("ports")
        and not broker.get("network_mode")
        and not broker.get("pid")
        and not broker.get("devices")
        and broker.get("read_only") is True
        and re.fullmatch(r"[1-9][0-9]*:[1-9][0-9]*", str(broker.get("user", "")))
        and "ALL" in broker.get("cap_drop", [])
        and any(
            option in {"no-new-privileges:true", "no-new-privileges=true"}
            for option in broker.get("security_opt", [])
        ),
        "The executor container does not match the non-root, private, read-only boundary.",
    )
    networks = set(broker.get("networks", {}))
    require(
        len(networks) == 1
        and networks <= set(backend.get("networks", {}))
        and all(
            config.get("networks", {}).get(net, {}).get("internal") is True for net in networks
        ),
        "The executor must share one internal network with the backend.",
    )
    require(
        all(
            not networks.intersection(service.get("networks", {}))
            for name, service in services.items()
            if name not in {"backend", "plot-executor"}
        ),
        "An unrelated service shares the isolated executor network.",
    )
    mounts = broker.get("volumes", [])
    require(
        len(mounts) == 3
        and {item.get("target") for item in mounts}
        == {"/run/plot-engine", "/run/secrets/executor_token", "/var/lib/astroagent-executor"},
        "Unexpected executor mount set.",
    )
    engine = next(item for item in mounts if item["target"] == "/run/plot-engine")
    require(
        engine.get("type") == "bind"
        and engine.get("source") == RUNTIME_DIRECTORY
        and engine.get("read_only") is True,
        "The executor must use the dedicated private engine directory, not the host Docker socket.",
    )
    token = next(item for item in mounts if item["target"] == "/run/secrets/executor_token")
    require(token.get("read_only") is True, "The executor credential must be mounted read-only.")
    require(
        not backend.get("privileged")
        and not backend.get("devices")
        and all(item.get("type") != "bind" for item in backend.get("volumes", [])),
        "The backend must not receive host bind mounts or host Docker access.",
    )


def contract_fingerprint(config):
    """Compare the entire effective deployment, except approved image replacements.

    The hash is compared internally; do not store or publish the full Compose model,
    which contains server-only settings (including ADS credentials).
    """
    validate_contract(config)
    protected = copy.deepcopy(config)
    services = protected["services"]
    for name in ("backend", "frontend", "plot-executor"):
        del services[name]["image"]
    for name in ("backend", "plot-executor"):
        for key in WORKERS:
            del services[name]["environment"][key]
    del services["plot-executor"]["environment"][SANDBOX]
    return hashlib.sha256(json.dumps(protected, sort_keys=True).encode()).hexdigest()


def ensure_preserved(config, fingerprint):
    require(
        contract_fingerprint(config) == fingerprint,
        "Non-image deployment settings changed; preserve the runtime, ADS and private overlays.",
    )


def validate_daemon(info):
    """Match application admission: do not substitute a rootful daemon or disable security."""
    options = info.get("SecurityOptions", [])
    require(
        info.get("OSType") == "linux"
        and "name=rootless" in options
        and any("seccomp" in item for item in options)
        and not any("unconfined" in item for item in options)
        and info.get("CgroupDriver") == "systemd"
        and str(info.get("CgroupVersion")) == "2"
        and all(info.get(key) for key in ("MemoryLimit", "PidsLimit", "CpuCfsQuota", "SwapLimit"))
        and not info.get("Warnings"),
        "Rootless Linux Docker with Seccomp and cgroup v2 resource controls is required.",
    )


def require_private_file(path):
    metadata = path.stat()
    require(
        path.resolve() == path
        and stat.S_ISREG(metadata.st_mode)
        and metadata.st_uid == 0
        and not metadata.st_mode & 0o022,
        "Research institute deployment files must be root-owned regular files.",
    )


def capture(command, label, timeout=30):
    try:
        result = subprocess.run(command, cwd=ROOT, check=True, capture_output=True, timeout=timeout)
        return result.stdout.decode()
    except (OSError, subprocess.SubprocessError, UnicodeError):
        raise ContractError(label + " failed; inspect the trusted host's local logs.") from None


def compose_command():
    # The paths are established by the installed v2.8.12 single-instance repair.
    # The private research overlay is mandatory and never downloaded from GitHub.
    files = ("site.env", "release.env", "compose.yml", "live.yml", "research.json")
    for directory in (ROOT, *ROOT.parents):
        metadata = directory.stat()
        require(
            directory.resolve() == directory
            and stat.S_ISDIR(metadata.st_mode)
            and metadata.st_uid == 0
            and not metadata.st_mode & 0o022,
            "Research institute deployment directory must be controlled by root.",
        )
    for filename in files:
        require_private_file(ROOT / filename)
    return [
        "docker",
        "--host",
        "unix:///var/run/docker.sock",
        "compose",
        "-p",
        PROJECT,
        "--env-file",
        "site.env",
        "--env-file",
        "release.env",
        "-f",
        "compose.yml",
        "-f",
        "live.yml",
        "-f",
        "research.json",
    ]


def check_host_daemon():
    engine_socket = Path(RUNTIME_DIRECTORY) / "docker.sock"
    socket_state = engine_socket.stat()
    require(
        stat.S_ISSOCK(socket_state.st_mode)
        and socket_state.st_uid != 0
        and engine_socket.resolve() != Path("/var/run/docker.sock").resolve(),
        "The configured executor socket is not a dedicated rootless socket.",
    )
    info = json.loads(
        capture(
            ["docker", "--host", "unix://" + str(engine_socket), "info", "--format", "{{json .}}"],
            "Rootless Docker preflight",
        )
    )
    validate_daemon(info)
    # Ubuntu's rootless Docker lacks per-container AppArmor. Do not disable host
    # AppArmor; verify the installed independent user's deny-all network slice.
    deny = set(
        capture(
            [
                "systemctl",
                "show",
                f"user-{socket_state.st_uid}.slice",
                "--property=IPAddressDeny",
                "--value",
            ],
            "Rootless network-isolation preflight",
        ).split()
    )
    require(
        "any" in deny or {"0.0.0.0/0", "::/0"} <= deny,
        "The rootless executor's network-deny slice is not active.",
    )
    require(
        Path("/sys/module/apparmor/parameters/enabled").read_text().strip() == "Y",
        "The institute host AppArmor policy must remain enabled.",
    )


def runtime_probe(compose, config, version=None):
    # This never executes user code or makes an ADS request. The existing broker's
    # /status verifies Python/Gnuplot; /sandbox/status starts its fixed capability
    # probe on a fresh broker and confirms the pinned sandbox languages and image.
    expected_ads = bool(config["services"]["backend"]["environment"].get("ADS_API_TOKEN"))
    sandbox = config["services"]["plot-executor"]["environment"][SANDBOX]
    # The overlay may use either immutable image ID or repository digest; compare
    # the resolved ID from the very same dedicated engine, not the rootful store.
    sandbox_id = capture(
        [
            "docker",
            "--host",
            "unix://" + RUNTIME_DIRECTORY + "/docker.sock",
            "image",
            "inspect",
            "--format",
            "{{.Id}}",
            sandbox,
        ],
        "Sandbox image inspection",
    ).strip()
    require(DIGEST.fullmatch(sandbox_id), "Unexpected sandbox image identity.")
    script = (
        "from astroagent.config import LocalSettings, Settings; "
        "from astroagent.plot_executor_client import ExecutorClient; "
        "import astroagent; "
        + (f"assert astroagent.__version__ == {version[1:]!r}; " if version else "")
        + f"assert bool(Settings().ads_api_token.get_secret_value()) == {expected_ads!r}; "
        "c=ExecutorClient(LocalSettings()); c.probe(); "
        "v=c.request('/v1/sandbox/status', timeout=22); "
        f"assert v.get('ready') is True and v.get('isolation') == {BOUNDARY!r} "
        f"and v.get('image_id') == {sandbox_id!r} "
        "and {'python','r','gfortran'} <= set(v.get('versions',{}))"
    )
    capture(
        [*compose, "exec", "-T", "backend", "python", "-c", script],
        "Backend executor and credential readiness",
        timeout=45,
    )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--expect-contract", help="Fingerprint from the pre-switch guard.")
    parser.add_argument("--version", help="Expected actual running app version, e.g. v2.8.12.")
    parser.add_argument(
        "--contract-only",
        action="store_true",
        help="Check staged effective settings, without probing the still-running old containers.",
    )
    args = parser.parse_args(argv)
    try:
        require(os.geteuid() == 0, "Run the guard only as the trusted institute administrator.")
        require(not args.version or RELEASE_VERSION.fullmatch(args.version), "Invalid version.")
        compose = compose_command()
        config = json.loads(
            capture([*compose, "config", "--format", "json"], "Effective Compose preflight")
        )
        fingerprint = contract_fingerprint(config)
        if args.expect_contract is not None:
            ensure_preserved(config, args.expect_contract)
        if args.contract_only:
            require(
                args.expect_contract and not args.version,
                "Staged contract check requires the original contract and no runtime version.",
            )
        else:
            check_host_daemon()
            runtime_probe(compose, config, args.version)
        print(fingerprint)
    except ContractError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        # Do not expose parsing exceptions, command arguments or Compose output,
        # which may contain credentials.
        print(
            "Research institute deployment preflight failed; inspect local configuration.",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
