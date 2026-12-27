"""Verify release source, publish immutable images and deploy a verified manifest."""

import argparse
import ast
import hashlib
import json
import os
import re
import subprocess
import sys
import tomllib
from contextlib import ExitStack, contextmanager
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

VERSION = re.compile(r"v(0|[1-9]\d{0,5})\.(0|[1-9]\d{0,5})\.(0|[1-9]\d{0,5})")
COMMIT = re.compile(r"[a-f0-9]{40}")
DIGEST = re.compile(r"sha256:[a-f0-9]{64}")
REPOSITORY = re.compile(r"[a-z0-9][a-z0-9_.-]*/[a-z0-9][a-z0-9_.-]*")
BOILERPLATE_TAG_TITLE = re.compile(
    r"^(?:Release\s+)?(?:Siderfolio|AstroAgent)\s+v\d+\.\d+\.\d+(?:\s*\([^)]*\))?\.?$",
    re.IGNORECASE,
)
SIGNATURE_BLOCK = re.compile(
    r"-----BEGIN [A-Z0-9 ]+SIGNATURE-----.*?-----END [A-Z0-9 ]+SIGNATURE-----",
    re.DOTALL,
)
GIT_TRAILER = re.compile(
    r"^(?:Signed-off-by|Co-authored-by|Reviewed-by|Acked-by|Tested-by|Change-Id):\s+\S",
    re.IGNORECASE,
)
BAKE = "containers/release/docker-bake.hcl"
APP_INPUTS = (
    ".dockerignore",
    "pyproject.toml",
    "README.md",
    "src",
    "containers/application/Dockerfile",
    "containers/application/requirements-runtime.lock",
)
GCP_DOCKERFILE = "containers/gcp/Dockerfile"
COMPONENTS = {
    "backend": APP_INPUTS,
    "frontend": (".dockerignore", "frontend", "containers/frontend/Dockerfile"),
    "ingress": (".dockerignore", GCP_DOCKERFILE, "containers/gcp/Caddyfile"),
    "postgres": (".dockerignore", GCP_DOCKERFILE, "containers/gcp/10-application.sh"),
    "compute-worker": (*APP_INPUTS, "containers/application/requirements-compute.lock"),
    "latex-compiler": (
        "containers/latex/Dockerfile",
        "containers/latex/texmf.cnf",
        "src/astroagent/latex_diagnostics.py",
        "src/astroagent/latex_worker.py",
    ),
    "plot-executor": APP_INPUTS,
    "sandbox": ("containers/sandbox",),
    "plot-python": (
        "containers/plotting/python.Dockerfile",
        "containers/plotting/matplotlibrc",
        "containers/plotting/plot_worker.py",
    ),
    "plot-gnuplot": (
        "containers/plotting/gnuplot.Dockerfile",
        "containers/plotting/plot_worker.py",
    ),
}


def capture(command):
    return subprocess.check_output(command, encoding="utf-8", timeout=120).strip()


def validate_version(version):
    match = VERSION.fullmatch(version)
    if not match:
        raise ValueError("Expected a stable vMAJOR.MINOR.PATCH release tag.")
    return tuple(map(int, match.groups()))


def image_repository(repository, component):
    if not REPOSITORY.fullmatch(repository) or component not in COMPONENTS:
        raise ValueError("Invalid repository or component.")
    return f"ghcr.io/{repository}-{component}"


def _verify_tag_commit_and_versions(tag, git=("git",)):
    validate_version(tag)
    ref = f"refs/tags/{tag}"
    sha = capture([*git, "rev-parse", f"{ref}^{{commit}}"])
    if not COMMIT.fullmatch(sha):
        raise ValueError("The version tag must resolve to a valid commit.")
    subprocess.run(
        [*git, "merge-base", "--is-ancestor", sha, "refs/remotes/origin/main"],
        check=True,
        timeout=30,
    )
    version_file = ast.parse(capture([*git, "show", f"{sha}:src/astroagent/__init__.py"]))
    runtime_versions = [
        ast.literal_eval(node.value)
        for node in version_file.body
        if isinstance(node, ast.Assign)
        and any(
            isinstance(target, ast.Name) and target.id == "__version__" for target in node.targets
        )
    ]
    versions = (
        tomllib.loads(capture([*git, "show", f"{sha}:pyproject.toml"]))["project"]["version"],
        json.loads(capture([*git, "show", f"{sha}:frontend/package.json"]))["version"],
        json.loads(capture([*git, "show", f"{sha}:frontend/package-lock.json"]))["version"],
    )
    if runtime_versions != [tag[1:]] or any(version != tag[1:] for version in versions):
        raise ValueError("The tag must match the committed Python, frontend and lock versions.")
    return sha


def verified_tag(tag, signers, git=("git",)):
    validate_version(tag)
    ref = f"refs/tags/{tag}"
    sha = capture([*git, "rev-parse", f"{ref}^{{commit}}"])
    document = capture([*git, "cat-file", "tag", ref])
    if (
        not COMMIT.fullmatch(sha)
        or document.splitlines()[:3] != [f"object {sha}", "type commit", f"tag {tag}"]
        or "-----BEGIN SSH SIGNATURE-----" not in document
    ):
        raise ValueError("The version must be an annotated SSH-signed tag pointing at a commit.")
    subprocess.run(
        [
            *git,
            "-c",
            "gpg.format=ssh",
            "-c",
            f"gpg.ssh.allowedSignersFile={signers}",
            "verify-tag",
            ref,
        ],
        check=True,
        timeout=30,
    )
    return _verify_tag_commit_and_versions(tag, git=git)


def verified_unsigned_tag(tag, git=("git",)):
    return _verify_tag_commit_and_versions(tag, git=git)


def registry_digest(reference, *, unpublished=False):
    result = subprocess.run(
        ["docker", "buildx", "imagetools", "inspect", reference],
        capture_output=True,
        text=True,
        timeout=120,
    )
    if result.returncode:
        if unpublished and re.search(
            r"not found|manifest unknown|name unknown|no such manifest",
            result.stderr,
            re.IGNORECASE,
        ):
            return ""
        raise ValueError(f"Cannot inspect registry reference: {reference}")
    digest = re.search(r"^Digest:\s+(sha256:[a-f0-9]{64})\s*$", result.stdout, re.MULTILINE)
    if not digest:
        raise ValueError(f"Cannot identify the registry digest: {reference}")
    return digest[1]


def publish(component, release, sha, repository, output):
    validate_version(release)
    if not COMMIT.fullmatch(sha) or capture(["git", "rev-parse", "HEAD"]) != sha:
        raise ValueError("Publishing requires the exact CI-tested source checkout.")
    repository_name = image_repository(repository, component)
    tree = capture(["git", "ls-tree", "-r", sha, "--", BAKE, *COMPONENTS[component]])
    inputs = hashlib.sha256(tree.encode()).hexdigest()
    reusable = f"{repository_name}:inputs-{inputs}"
    digest = registry_digest(reusable, unpublished=True)
    if not digest:
        subprocess.run(
            [
                "docker",
                "buildx",
                "bake",
                "-f",
                BAKE,
                "--push",
                "--set",
                f"{component}.tags={reusable}",
                "--set",
                # Do not automatically inherit write access from a linked GitHub repository.
                f"{component}.labels.io.astroagent.source=https://github.com/{repository}",
                "--set",
                f"{component}.labels.org.opencontainers.image.revision={sha}",
                "--set",
                f"{component}.labels.io.astroagent.inputs={inputs}",
                "--set",
                f"{component}.cache-from=type=registry,ref={repository_name}:build-cache",
                "--set",
                f"{component}.cache-to=type=registry,ref={repository_name}:build-cache,mode=max",
                component,
            ],
            check=True,
            timeout=3600,
        )
        digest = registry_digest(reusable)
    pinned = f"{repository_name}@{digest}"
    for alias in (release, f"sha-{sha}"):
        tag = f"{repository_name}:{alias}"
        existing = registry_digest(tag, unpublished=True)
        if not existing:
            subprocess.run(
                [
                    "docker",
                    "buildx",
                    "imagetools",
                    "create",
                    "--prefer-index=false",
                    "--tag",
                    tag,
                    pinned,
                ],
                check=True,
                timeout=120,
            )
            existing = registry_digest(tag)
        if existing != digest:
            raise ValueError(f"Release alias already identifies another digest: {tag}")
    output.write_text(json.dumps({"component": component, "image": pinned}) + "\n", "utf-8")


def validate_manifest(manifest, repository):
    if set(manifest) != {"format", "version", "commit", "repository", "images"}:
        raise ValueError("Unexpected release manifest fields.")
    if manifest["format"] != 1 or manifest["repository"] != repository:
        raise ValueError("Incorrect release manifest version or repository.")
    version = validate_version(manifest["version"])
    if not COMMIT.fullmatch(manifest["commit"]):
        raise ValueError("Invalid release commit SHA.")
    expected_images = set(COMPONENTS)
    if version < (2, 5, 0):
        expected_images.remove("latex-compiler")
    if set(manifest["images"]) != expected_images:
        raise ValueError("Release requires every expected image.")
    for component, reference in manifest["images"].items():
        name, _, digest = reference.partition("@")
        if name != image_repository(repository, component) or not DIGEST.fullmatch(digest):
            raise ValueError(f"Invalid image digest for {component}.")


def assemble(version, sha, repository, inputs, output):
    images = {}
    for part in sorted(inputs.glob("image-*.json")):
        record = json.loads(part.read_text("utf-8"))
        name = record["component"]
        if name in images:
            raise ValueError(f"Duplicate image component: {name}")
        images[name] = record["image"]
    manifest = {
        "format": 1,
        "version": version,
        "commit": sha,
        "repository": repository,
        "images": images,
    }
    validate_manifest(manifest, repository)
    output.write_text(json.dumps(manifest, sort_keys=True, indent=2) + "\n", "utf-8")


def preserve_local_titles(compose, override):
    backend = capture([*compose, "ps", "--all", "-q", "backend"])
    if not backend:
        return
    info = json.loads(capture(["docker", "inspect", backend]))[0]
    environment = dict(entry.split("=", 1) for entry in info["Config"]["Env"])
    enabled = environment.get("ASTROAGENT_LOCAL_MODEL_ENABLED", "").lower()
    if enabled not in {"true", "1", "on", "yes", "t", "y"}:
        return

    network_name = "astroagent-gcp_models"
    network = json.loads(capture(["docker", "network", "inspect", network_name]))[0]
    ollama = "astroagent-gcp-ollama-1"
    members = network.get("Containers") or {}
    health = capture(["docker", "inspect", "--format", "{{.State.Health.Status}}", ollama])
    if (
        not network["Internal"]
        or (network.get("Labels") or {}).get("com.docker.compose.project") != "astroagent-gcp"
        or network_name not in info["NetworkSettings"]["Networks"]
        or not any(peer["Name"] == ollama for peer in members.values())
        or environment.get("ASTROAGENT_LOCAL_MODEL_URL") != "http://ollama:11434"
        or health != "healthy"
    ):
        raise ValueError("The local title model must remain on its healthy internal network.")

    model_settings = {
        key: environment[key]
        for key in (
            "ASTROAGENT_LOCAL_MODEL_ENABLED",
            "ASTROAGENT_LOCAL_MODEL_NAME",
            "ASTROAGENT_LOCAL_MODEL_DIGEST",
            "ASTROAGENT_LOCAL_MODEL_THREADS",
            "ASTROAGENT_LOCAL_MODEL_QUEUE_SIZE",
            "ASTROAGENT_LOCAL_MODEL_TIMEOUT_SECONDS",
        )
        if key in environment
    }
    override["services"]["backend"].update(environment=model_settings, networks=["models"])
    override["networks"] = {"models": {"external": True, "name": network_name}}


def sandbox_broker_compose(repo_root):
    """Reuse the existing single-service broker and refuse any unexpected deployment shape."""
    service = "plot-executor"
    project = "siderfolio-plot-broker"
    ids = capture(
        [
            "docker",
            "ps",
            "--format",
            "{{.ID}}",
            "--filter",
            f"label=com.docker.compose.project={project}",
            "--filter",
            f"label=com.docker.compose.service={service}",
        ]
    ).splitlines()
    if len(ids) != 1 or not re.fullmatch(r"[0-9a-f]{12,64}", ids[0]):
        raise ValueError("Expected exactly one existing isolated plotting broker.")
    container = ids[0]
    labels = json.loads(
        capture(["docker", "inspect", "--format", "{{json .Config.Labels}}", container])
    )
    workdir = Path(labels.get("com.docker.compose.project.working_dir", "")).resolve()
    base = workdir / "broker.compose.yml"
    expected_root = repo_root / ".astroagent" / "gcp"
    configs = labels.get("com.docker.compose.project.config_files", "").split(",")
    override = workdir / "broker-v27.override.json"
    if (
        workdir.parent != expected_root
        or not workdir.name.startswith("research-")
        or not base.is_file()
        or base.is_symlink()
        or override.is_symlink()
        or configs not in ([str(base)], [str(base), str(override)])
        or (len(configs) == 2 and not override.is_file())
    ):
        raise ValueError("The existing broker Compose path must pass the release preflight.")
    args = [
        "docker",
        "compose",
        "--project-directory",
        str(workdir),
        "-p",
        project,
        "-f",
        str(base),
    ]
    spec = json.loads(capture([*args, "config", "--format", "json"])).get("services", {})
    settings = spec.get(service, {})
    volumes = settings.get("volumes", [])
    targets = {item.get("target") for item in volumes}
    if (
        set(spec) != {service}
        or settings.get("privileged")
        or settings.get("ports")
        or settings.get("network_mode")
        or not settings.get("read_only")
        or not re.fullmatch(r"[1-9][0-9]*:[1-9][0-9]*", settings.get("user", ""))
        or set(settings.get("networks", {})) != {"plotting"}
        or targets
        != {"/run/plot-engine", "/run/secrets/executor_token", "/var/lib/astroagent-executor"}
        or len(volumes) != 3
        or any("no-new-privileges" not in item for item in settings.get("security_opt", []))
        or not settings.get("security_opt")
    ):
        raise ValueError(
            "The existing broker does not match the isolated production configuration."
        )
    return container, args, override


def prepare_sandbox_broker(images, registry_env, application_compose, repo_root):
    """Move a pinned sandbox image into the existing rootless engine, then verify the broker."""
    container, compose, override = sandbox_broker_compose(repo_root)
    engine = [
        "docker",
        "exec",
        container,
        "docker",
        "--host",
        "unix:///run/plot-engine/docker.sock",
    ]
    info = json.loads(capture([*engine, "info", "--format", "{{json .}}"]))
    if (
        not any("rootless" in item for item in info.get("SecurityOptions", []))
        or not all(
            info.get(key) for key in ("MemoryLimit", "PidsLimit", "CpuCfsQuota", "SwapLimit")
        )
        or capture([*engine, "ps", "-q"])
    ):
        raise ValueError("Wait for the idle rootless broker with resource isolation.")
    for component in ("plot-executor", "sandbox"):
        subprocess.run(
            ["docker", "pull", images[component]], env=registry_env, check=True, timeout=900
        )
    image_id = capture(["docker", "image", "inspect", "--format", "{{.Id}}", images["sandbox"]])
    if not DIGEST.fullmatch(image_id):
        raise ValueError("Unrecognized verified sandbox image identity.")
    loaded = subprocess.run(
        [*engine, "image", "inspect", image_id], capture_output=True, timeout=20
    )
    if loaded.returncode:
        # Copy image data through the existing broker socket. No credential enters the broker.
        with subprocess.Popen(["docker", "save", image_id], stdout=subprocess.PIPE) as saved:
            subprocess.run(
                ["docker", "exec", "-i", *engine[2:], "load"],
                stdin=saved.stdout,
                capture_output=True,
                check=True,
                timeout=300,
            )
            if saved.wait(timeout=30):
                raise ValueError("Sandbox image export failed.")
    if capture([*engine, "image", "inspect", "--format", "{{.Id}}", image_id]) != image_id:
        raise ValueError("Rootless sandbox image identity differs from the release image.")
    if capture([*engine, "ps", "-q"]):
        raise ValueError("A research job is active; rerun the same release after it finishes.")

    before = override.read_bytes() if override.exists() else None
    if before is not None and len(before) > 4096:
        raise ValueError("Existing sandbox broker override is unexpectedly large.")
    candidate = {
        "services": {
            "plot-executor": {
                "image": images["plot-executor"],
                "environment": {"ASTROAGENT_SANDBOX_IMAGE": image_id},
            }
        }
    }
    tmp = override.with_suffix(".tmp")
    if tmp.exists() or tmp.is_symlink():
        raise ValueError("An unfinished sandbox broker preparation already exists.")
    with tmp.open("x", encoding="utf-8") as fp:
        json.dump(candidate, fp)
    tmp.replace(override)
    run = [
        "up",
        "-d",
        "--no-deps",
        "--no-build",
        "--pull",
        "never",
        "--wait",
        "--wait-timeout",
        "90",
        "plot-executor",
    ]
    try:
        subprocess.run([*compose, "-f", str(override), *run], check=True, timeout=120)
        check = (
            "from astroagent.config import LocalSettings; "
            "from astroagent.plot_executor_client import ExecutorClient; "
            "c=ExecutorClient(LocalSettings()); c.probe(); "
            "v=c.request('/v1/sandbox/status', timeout=22); "
            "assert v.get('ready') and v.get('isolation') == 'linux-rootless-v1' "
            "and {'python','r','gfortran'} <= set(v.get('versions', {})) "
            "and v.get('image_id') == " + repr(image_id)
        )
        subprocess.run(
            [*application_compose, "exec", "-T", "backend", "python", "-c", check],
            capture_output=True,
            check=True,
            timeout=40,
        )
    except Exception:
        if before is None:
            override.unlink()
            rollback = compose
        else:
            with tmp.open("xb") as fp:
                fp.write(before)
            tmp.replace(override)
            rollback = [*compose, "-f", str(override)]
        subprocess.run([*rollback, *run], check=True, timeout=120)
        raise ValueError(
            "Candidate sandbox failed readiness; the prior broker was restored."
        ) from None
    print(f"Verified isolated sandbox {images['sandbox']} and the existing plotting boundary.")


def backup_library_database(pg, sha, backup_dir, version):
    """Create and decode a private backup before any library schema change."""
    backup_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    if backup_dir.is_symlink() or backup_dir.stat().st_mode & 0o077:
        raise ValueError("Library backup directory must be private.")
    # A retry preserves prior backups instead of overwriting them.
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    backup = backup_dir / f"before-library-{version}-{sha[:12]}-{stamp}.dump"
    descriptor = os.open(backup, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "wb") as stream:
        subprocess.run(
            [*pg, "pg_dump", "-U", "postgres", "-d", "astroagent", "-Fc"],
            stdout=stream,
            stderr=subprocess.PIPE,
            check=True,
            timeout=900,
        )
        stream.flush()
        os.fsync(stream.fileno())
    with backup.open("rb") as stream:
        if stream.read(5) != b"PGDMP":
            raise ValueError("Library backup format is invalid; migration stopped.")
        stream.seek(0)
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    with backup.open("rb") as stream:
        subprocess.run(
            [*pg, "pg_restore", "--file=/dev/null"],
            stdin=stream,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            check=True,
            timeout=900,
        )
    print(f"Verified private PostgreSQL backup: {backup.stat().st_size} bytes, SHA256 {digest}")


def migrate_library_v280(compose, sha, migration, backup_dir):
    """The explicitly approved, additive v2.8.0 migration; never drop existing data."""
    pg = [*compose, "exec", "-T", "postgres"]
    psql = [*pg, "psql", "-X", "-U", "postgres", "-d", "astroagent", "-v", "ON_ERROR_STOP=1"]

    def query(statement):
        return capture([*psql, "-Atq", "-c", statement])

    complete = (
        "SELECT to_regclass('research_library.works') IS NOT NULL "
        "AND to_regclass('research_library.editions') IS NOT NULL "
        "AND to_regclass('research_library.submissions') IS NOT NULL "
        "AND to_regclass('research_library.files') IS NOT NULL "
        "AND to_regclass('research_library.events') IS NOT NULL "
        "AND to_regclass('research_library.published') IS NOT NULL "
        "AND to_regprocedure('research_library.prepare_private()') IS NOT NULL"
    )
    if (
        query(
            "SELECT current_database()='astroagent' "
            "AND pg_get_userbyid(datdba)='astroagent' FROM pg_database "
            "WHERE datname=current_database()"
        )
        != "t"
        or query("SELECT to_regclass('public.auth_users') IS NOT NULL") != "t"
    ):
        raise ValueError("Library migration requires the existing application-owned database.")
    if query(complete) == "t":
        if (
            query(
                "SELECT pg_get_userbyid(nspowner)='astroagent' FROM pg_namespace "
                "WHERE nspname='research_library'"
            )
            != "t"
        ):
            raise ValueError("Existing library schema ownership requires manual review.")
        print("v2.8 library schema already installed; no migration performed.")
        return
    if query("SELECT to_regnamespace('research_library') IS NULL") != "t":
        raise ValueError("Existing partial library schema requires manual review.")
    backup_library_database(pg, sha, backup_dir, "v2.8.0")
    # Run as the application schema owner, not the PostgreSQL superuser.
    subprocess.run(
        psql,
        input="SET ROLE astroagent;\n" + migration.read_text(encoding="utf-8"),
        text=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        check=True,
        timeout=180,
    )
    if query(complete) != "t":
        raise ValueError("Library schema did not pass post-migration validation.")
    print("v2.8.0 additive library migration verified; existing tables preserved.")


def library_format_constraint(psql):
    """Read the validated check constraint on the application-owned library file table."""
    return capture(
        [
            *psql,
            "-Atq",
            "-c",
            "SELECT pg_get_constraintdef(c.oid) FROM pg_constraint c "
            "WHERE c.conrelid=to_regclass('research_library.files') "
            "AND c.conname='files_format_check' AND c.contype='c' AND c.convalidated",
        ]
    )


def library_format_definition(formats):
    values = ", ".join(f"'{value}'::text" for value in formats)
    return f"CHECK ((format = ANY (ARRAY[{values}])))"


def migrate_library_formats_v284(compose, sha, migration, backup_dir):
    """Approved, additive format expansion, under the existing deployment drain."""
    pg = [*compose, "exec", "-T", "postgres"]
    psql = [*pg, "psql", "-X", "-U", "postgres", "-d", "astroagent", "-v", "ON_ERROR_STOP=1"]
    ownership = (
        "SELECT current_database()='astroagent' AND pg_get_userbyid(datdba)='astroagent' "
        "AND EXISTS (SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace "
        "WHERE n.nspname='research_library' AND c.relname='files' "
        "AND pg_get_userbyid(c.relowner)='astroagent' "
        "AND pg_get_userbyid(n.nspowner)='astroagent') "
        "AND to_regclass('public.auth_users') IS NOT NULL "
        "AND to_regclass('public.agent_run_queue') IS NOT NULL "
        "AND to_regclass('public.agent_schedule_index') IS NOT NULL "
        "FROM pg_database WHERE datname=current_database()"
    )
    if capture([*psql, "-Atq", "-c", ownership]) != "t":
        raise ValueError("Existing library and V2.7 control-plane schema require operator review.")
    old = library_format_definition(("pdf", "epub"))
    new = library_format_definition(("pdf", "epub", "docx", "txt", "md", "tex", "html"))
    observed = library_format_constraint(psql)
    if observed == new:
        print("Library formats already expanded; no migration performed.")
        return
    if observed != old:
        raise ValueError("Unexpected library file format constraint; migration stopped.")
    backup_library_database(pg, sha, backup_dir, "v2.8.4")
    subprocess.run(
        psql,
        input="SET ROLE astroagent;\n" + migration.read_text(encoding="utf-8"),
        text=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        check=True,
        timeout=180,
    )
    if library_format_constraint(psql) != new:
        raise ValueError("Library file format expansion failed validation.")
    print("v2.8.4 library format expansion verified; existing records preserved.")


def authenticator_legacy_state(compose):
    """Preflight old MFA storage without disclosing accounts or credential values."""
    pg = [*compose, "exec", "-T", "postgres"]
    psql = [*pg, "psql", "-X", "-U", "postgres", "-d", "astroagent", "-v", "ON_ERROR_STOP=1"]

    def query(statement):
        return capture([*psql, "-Atq", "-c", statement])

    ownership = (
        "SELECT current_database()='astroagent' AND pg_get_userbyid(datdba)='astroagent' "
        "AND (SELECT count(*)=2 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace "
        "WHERE n.nspname='public' AND c.relname IN ('auth_users','auth_sessions') "
        "AND c.relkind='r' AND pg_get_userbyid(c.relowner)='astroagent') "
        "FROM pg_database WHERE datname=current_database()"
    )
    if query(ownership) != "t":
        raise ValueError(
            "Authenticator retirement requires the existing application-owned identity database."
        )
    columns = query(
        "SELECT count(*) FROM information_schema.columns WHERE table_schema='public' AND "
        "((table_name='auth_users' AND column_name IN "
        "('totp_secret','totp_pending','totp_pending_until','totp_step')) "
        "OR (table_name='auth_sessions' AND column_name='mfa_at'))"
    )
    recovery = query("SELECT to_regclass('public.auth_recovery') IS NOT NULL")
    if columns == "0" and recovery == "f":
        return False
    if columns != "5" or recovery != "t":
        raise ValueError(
            "Partial authenticator schema requires operator review; no migration performed."
        )
    if (
        query(
            "SELECT pg_get_userbyid(relowner)='astroagent' AND relkind='r' "
            "FROM pg_class WHERE oid=to_regclass('public.auth_recovery')"
        )
        != "t"
    ):
        raise ValueError("Unexpected authenticator recovery table ownership.")
    if (
        query("SELECT NOT EXISTS(SELECT 1 FROM public.auth_users WHERE totp_secret IS NOT NULL)")
        != "t"
    ):
        raise ValueError("Authenticator retirement blocked: enrolled accounts still exist.")
    if query("SELECT NOT EXISTS(SELECT 1 FROM public.auth_recovery)") != "t":
        raise ValueError("Authenticator retirement blocked: recovery records still exist.")
    return True


def migrate_authenticator_v285(compose, migration):
    """Apply only after new code is healthy, under the same verified backup and admission gate."""
    if not authenticator_legacy_state(compose):
        print("Authenticator storage already retired; no migration performed.")
        return
    pg = [*compose, "exec", "-T", "postgres"]
    psql = [*pg, "psql", "-X", "-U", "postgres", "-d", "astroagent", "-v", "ON_ERROR_STOP=1"]
    subprocess.run(
        psql,
        input="SET ROLE astroagent;\n" + migration.read_text(encoding="utf-8"),
        text=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        check=True,
        timeout=180,
    )
    if authenticator_legacy_state(compose):
        raise ValueError("Authenticator retirement did not pass post-migration verification.")
    print("v2.8.5 authenticator storage retired; accounts, sessions and business data preserved.")


@contextmanager
def deployment_admission(compose):
    """Fence existing running backend before replacing application or sandbox images."""
    owner = uuid4().hex
    command = [
        *compose,
        "exec",
        "-T",
        "backend",
        "python",
        "-m",
        "astroagent.deployment_gate",
    ]
    print("Checking deployment admission; no task will be cancelled.", flush=True)
    subprocess.run([*command, "begin", owner], check=True, timeout=90)
    try:
        yield
    except BaseException:
        print(
            f"Admission remains fenced pending verified recovery (owner={owner}).",
            flush=True,
        )
        raise
    else:
        subprocess.run([*command, "end", owner], check=True, timeout=90)


def deploy_ssh(version, sha, repository, registry_user):
    token = sys.stdin.readline(4096).rstrip("\r\n")
    manifest = json.load(sys.stdin)
    validate_manifest(manifest, repository)
    if (manifest["version"], manifest["commit"]) != (version, sha) or not token:
        raise ValueError("The deployment requires the matching manifest and registry access.")

    directory = Path("containers/gcp").resolve()
    env_file = directory / ".env"
    if env_file.is_symlink() or not env_file.is_file() or env_file.stat().st_mode & 0o777 != 0o600:
        raise ValueError("Prepare the server's containers/gcp/.env with mode 600 before release.")
    compose = [
        "docker",
        "compose",
        "--project-name",
        "astroagent-gcp",
        "--project-directory",
        str(directory),
        "--env-file",
        str(env_file),
        "-f",
        str(directory / "docker-compose.yml"),
    ]

    def compose_config(*options):
        result = subprocess.run(
            [*compose, "config", *options], encoding="utf-8", capture_output=True, timeout=30
        )
        if result.returncode:
            raise ValueError("The server's Compose configuration could not be resolved.")
        return result.stdout

    settings = dict(
        line.split("=", 1) for line in compose_config("--environment").splitlines() if "=" in line
    )
    rag = bool(settings.get("EMBEDDING_MODEL_DIR") and settings.get("EMBEDDING_MODEL_SHA256"))
    if rag:
        compose.extend(("-f", str(directory / "docker-compose.rag.yml")))
    plotting = settings.get("PLOT_ENABLED", "0") == "1"
    if plotting:
        compose.extend(("-f", str(directory / "docker-compose.plot.yml")))
    site = subprocess.run(
        [sys.executable, str(directory / "deploy_env.py"), "verify"],
        input=compose_config("--format", "json"),
        encoding="utf-8",
        capture_output=True,
        check=False,
        timeout=30,
    )
    if site.returncode:
        raise ValueError("Server configuration did not pass deploy_env.py verification.")
    _, compute = site.stdout.split()
    services = ["backend", "frontend", "ingress"]
    if "latex-compiler" in manifest["images"]:
        services.append("latex-compiler")
    if compute == "1":
        compose.extend(("--profile", "compute"))
        services.append("compute-worker")

    sql = [
        *compose,
        "exec",
        "-T",
        "postgres",
        "psql",
        "-U",
        "postgres",
        "-d",
        "astroagent",
        "-Atq",
        "-v",
        "ON_ERROR_STOP=1",
        "-c",
    ]
    if (
        not capture([*compose, "ps", "--status", "running", "-q", "postgres"])
        or capture([*sql, "SELECT to_regclass('public.auth_meta') IS NOT NULL"]) != "t"
    ):
        raise ValueError("The server's existing PostgreSQL identity database must be initialized.")

    if (
        "sandbox" in manifest["images"]
        and capture(
            [
                *sql,
                "SELECT to_regclass('public.agent_run_queue') IS NOT NULL "
                "AND to_regclass('public.agent_schedule_index') IS NOT NULL",
            ]
        )
        != "t"
    ):
        raise ValueError("Back up the database and install the v2.7 schema before deploying.")

    images = manifest["images"]
    if "sandbox" in images and not plotting:
        raise ValueError("Enable the isolated research executor before deploying this release.")
    service_override = {"services": {name: {"image": images[name]} for name in services}}
    preserve_local_titles(compose, service_override)

    with TemporaryDirectory(prefix="siderfolio-release-") as temporary, ExitStack() as gate_stack:
        private = Path(temporary)
        config = os.environ | {"DOCKER_CONFIG": str(private / "docker")}
        login = subprocess.run(
            ["docker", "login", "ghcr.io", "-u", registry_user, "--password-stdin"],
            input=token + "\n",
            text=True,
            capture_output=True,
            check=False,
            timeout=30,
            env=config,
        )
        del token
        if login.returncode:
            raise ValueError("GHCR login failed. Check this repository's package read access.")
        override = private / "images.json"
        override.write_text(json.dumps(service_override), "utf-8")
        pull = [*compose, "-f", str(override)]
        subprocess.run([*pull, "pull", *services], check=True, timeout=900, env=config)
        # Refuse a bound account or unexpected schema before closing task admission.
        retire_authenticator = version == "v2.8.5" and authenticator_legacy_state(compose)
        gate_stack.enter_context(deployment_admission(compose))
        if version == "v2.8.7":
            # Tenant-local usage ledgers initialize and backfill on first access.
            # Verify a full private database backup before new code can run.
            backup_library_database(
                [*compose, "exec", "-T", "postgres"],
                sha,
                Path.home() / ".astroagent-release-backups",
                "v2.8.7-usage-ledger",
            )
        if retire_authenticator:
            if authenticator_legacy_state(compose):
                backup_library_database(
                    [*compose, "exec", "-T", "postgres"],
                    sha,
                    Path.home() / ".astroagent-release-backups",
                    "v2.8.5-authenticator",
                )
            else:
                retire_authenticator = False
        has_compute = capture([*sql, "SELECT to_regclass('public.compute_tasks') IS NOT NULL"])
        if compute == "1" and has_compute != "t":
            raise ValueError("Initialize the optional compute schema on the server first.")
        if (
            has_compute == "t"
            and capture(
                [
                    *sql,
                    "SELECT count(*) FROM public.compute_tasks "
                    "WHERE state IN ('running','cancelling')",
                ]
            )
            != "0"
        ):
            raise ValueError("Wait for active compute tasks before replacing the backend.")
        if version == "v2.8.0":
            migrate_library_v280(
                compose,
                sha,
                directory.parent.parent / "migrations" / "0002_library.sql",
                Path.home() / ".astroagent-release-backups",
            )
        if version == "v2.8.4":
            migrate_library_formats_v284(
                compose,
                sha,
                directory.parent.parent / "migrations" / "0003_library_formats.sql",
                Path.home() / ".astroagent-release-backups",
            )
        if "sandbox" in images:
            prepare_sandbox_broker(images, config, compose, directory.parent.parent)
        runtime = os.environ | {"COMPOSE_REMOVE_ORPHANS": "false"}
        if compute == "1":
            runtime["COMPUTE_IMAGE_ID"] = capture(
                [
                    "docker",
                    "image",
                    "inspect",
                    "--format",
                    "{{.Id}}",
                    images["compute-worker"],
                ]
            )
        subprocess.run(
            [
                *pull,
                "up",
                "-d",
                "--no-deps",
                "--no-build",
                "--pull",
                "never",
                "--wait",
                "--wait-timeout",
                "240",
                *services,
            ],
            check=True,
            timeout=300,
            env=runtime,
        )
        verify = ["bash", str(directory / "deploy.sh")]
        if rag:
            verify.append("--rag")
        subprocess.run([*verify, "verify"], check=True, timeout=240, env=runtime)
        if plotting:
            subprocess.run(
                [
                    *pull,
                    "exec",
                    "-T",
                    "backend",
                    "python",
                    "-c",
                    "from astroagent.config import LocalSettings; "
                    "from astroagent.plot_executor_client import ExecutorClient; "
                    "ExecutorClient(LocalSettings()).probe()",
                ],
                check=True,
                timeout=30,
            )

        if retire_authenticator:
            # Only drop fields after old services have been replaced and candidate health verified.
            # This keeps the unchanged old schema available if image startup fails.
            migrate_authenticator_v285(
                compose, directory.parent.parent / "migrations" / "0004_retire_authenticator.sql"
            )
            subprocess.run([*verify, "verify"], check=True, timeout=240, env=runtime)


def _strip_signature_blocks(text):
    return SIGNATURE_BLOCK.sub("", text).replace("\r\n", "\n").strip()


def _extract_release_notes_file(version, sha, git=("git",)):
    result = subprocess.run(
        [*git, "show", f"{sha}:docs/releases/{version}.md"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
        timeout=30,
    )
    if result.returncode != 0:
        return ""
    return result.stdout.lstrip("\ufeff").replace("\r\n", "\n").strip()


def _extract_tag_notes(version, git=("git",)):
    ref = f"refs/tags/{version}"
    obj_type = subprocess.run(
        [*git, "cat-file", "-t", ref],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
        timeout=30,
    )
    if obj_type.returncode != 0 or obj_type.stdout.strip() != "tag":
        return ""
    raw = capture([*git, "cat-file", "tag", ref])
    _, sep, message = raw.replace("\r\n", "\n").partition("\n\n")
    if not sep:
        return ""
    cleaned = _strip_signature_blocks(message)
    if not cleaned:
        return ""
    lines = cleaned.splitlines()
    if BOILERPLATE_TAG_TITLE.fullmatch(lines[0].strip()):
        lines = lines[1:]
        while lines and not lines[0].strip():
            lines = lines[1:]
    return "\n".join(lines).strip()


def _previous_stable_tag(version, sha, git=("git",)):
    target_tuple = validate_version(version)
    output = capture([*git, "tag", "--merged", sha])
    candidates = []
    for raw_tag in output.splitlines():
        tag = raw_tag.strip()
        if not tag or tag == version or not VERSION.fullmatch(tag):
            continue
        parsed = validate_version(tag)
        if parsed < target_tuple:
            candidates.append((parsed, tag))
    if not candidates:
        return ""
    candidates.sort()
    return candidates[-1][1]


def _format_commit_notes(prev_tag, sha, git=("git",)):
    rev_spec = f"{prev_tag}..{sha}" if prev_tag else sha
    command = [*git, "log"]
    if not prev_tag:
        command.extend(["-n", "1"])
    command.extend(["--no-merges", "--format=%H%x1f%s%x1f%b%x1e", rev_spec])
    raw = subprocess.check_output(command, encoding="utf-8", timeout=120)
    if not raw.strip() and prev_tag:
        raw = subprocess.check_output(
            [*git, "log", "-n", "1", "--format=%H%x1f%s%x1f%b%x1e", sha],
            encoding="utf-8",
            timeout=120,
        )
    entries = []
    for record in raw.split("\x1e"):
        record = record.strip("\n\r")
        if not record:
            continue
        parts = record.split("\x1f")
        if len(parts) < 2:
            continue
        commit_sha = parts[0].strip()[:7]
        subject = parts[1].strip()
        body = parts[2] if len(parts) > 2 else ""
        if not subject:
            continue
        item_lines = [f"- {subject} (`{commit_sha}`)"]
        for line in body.replace("\r\n", "\n").splitlines():
            stripped = line.strip()
            if not stripped or GIT_TRAILER.match(stripped):
                continue
            item_lines.append(f"  {stripped}")
        entries.append("\n".join(item_lines))
    if not entries:
        return f"## 更新内容\n\n- 发布提交 `{sha[:7]}`"
    return "## 更新内容\n\n" + "\n".join(entries)


def build_release_notes(version, sha, repository, git=("git",)):
    validate_version(version)
    if not COMMIT.fullmatch(sha) or not REPOSITORY.fullmatch(repository):
        raise ValueError("Invalid release commit SHA or repository.")
    prev_tag = _previous_stable_tag(version, sha, git=git)
    body = _extract_release_notes_file(version, sha, git=git)
    if not body:
        body = _extract_tag_notes(version, git=git)
    if not body:
        body = _format_commit_notes(prev_tag, sha, git=git)
    compare_prefix = f"https://github.com/{repository}/compare/"
    if prev_tag and compare_prefix.lower() not in body.lower():
        body = f"{body}\n\n**Full Changelog**: {compare_prefix}{prev_tag}...{version}"
    return body.rstrip() + "\n"


def write_release_notes(version, sha, repository, output, git=("git",)):
    notes = build_release_notes(version, sha, repository, git=git)
    output.write_text(notes, "utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    auth = actions.add_parser("authorize")
    auth.add_argument("version")
    auth.add_argument("signers", type=Path)
    auth_unsigned = actions.add_parser("authorize-unsigned")
    auth_unsigned.add_argument("version")
    deploy = actions.add_parser("deploy-ssh")
    for name in ("version", "sha", "repository", "registry_user"):
        deploy.add_argument(name)
    notes = actions.add_parser("notes")
    for name in ("version", "sha", "repository"):
        notes.add_argument(name)
    notes.add_argument("output", type=Path)
    image = actions.add_parser("publish")
    image.add_argument("component", choices=COMPONENTS)
    for action in (image, actions.add_parser("assemble")):
        action.add_argument("version")
        action.add_argument("sha")
        action.add_argument("repository")
        if action is not image:
            action.add_argument("inputs", type=Path)
        action.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.action in ("authorize", "authorize-unsigned"):
        sha = (
            verified_tag(args.version, args.signers)
            if args.action == "authorize"
            else verified_unsigned_tag(args.version)
        )
        if capture(["git", "rev-parse", "HEAD"]) != sha:
            raise ValueError("The release tag and checked-out commit disagree.")
        with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as result:
            result.write(f"version={args.version}\nsha={sha}\n")
    elif args.action == "publish":
        publish(args.component, args.version, args.sha, args.repository, args.output)
    elif args.action == "deploy-ssh":
        deploy_ssh(args.version, args.sha, args.repository, args.registry_user)
    elif args.action == "notes":
        write_release_notes(args.version, args.sha, args.repository, args.output)
    else:
        assemble(args.version, args.sha, args.repository, args.inputs, args.output)


if __name__ == "__main__":
    main()
