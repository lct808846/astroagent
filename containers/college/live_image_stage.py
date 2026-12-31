"""Stage validated official image digests on the institute host before task drain.

This helper does not discover candidates, authorize releases, modify Compose or
copy images to the independent rootless executor. The trusted, locked updater
must first validate the release, CI, ancestry, migration and LaTeX protections.
"""

import argparse
import json
import os
import re
import subprocess
import sys
import time

DOCKER = ("docker", "--host", "unix:///var/run/docker.sock")
# The package namespace was retained when the repository was renamed. Neither
# mutable tags nor images from another registry/repository are accepted.
IMAGE = re.compile(
    r"ghcr\.io/lct808846/(?:astroagent|siderfolio)-"
    r"(backend|frontend|plot-executor|sandbox|plot-python|plot-gnuplot)"
    r"@sha256:[0-9a-f]{64}"
)
ATTEMPT_SECONDS = 2700
BUDGET_SECONDS = 5400
MAX_ATTEMPTS = 3
RETRY_SECONDS = (5, 15)
# Only classify errors; never log Docker stderr (which may contain private
# registry details). Unrecognized failure may be transient, but is bounded.
PERMANENT_ERRORS = (
    "unauthorized",
    "authentication required",
    "access denied",
    "denied:",
    "manifest unknown",
    "manifest not found",
    "no matching manifest",
    "invalid reference format",
    "no space left on device",
    "digest mismatch",
)


class StageError(RuntimeError):
    """A credential-free error; the caller must leave the old service running."""


def validate_refs(refs):
    if not refs or len(refs) > 6:
        raise StageError("Expected one to six approved institute image digests.")
    components = set()
    for ref in refs:
        match = IMAGE.fullmatch(ref)
        if not match or match[1] in components:
            raise StageError("Invalid or duplicate institute image digest.")
        components.add(match[1])


def remaining(deadline, clock, cap):
    seconds = min(deadline - clock(), cap)
    if seconds <= 0:
        raise StageError("Image staging budget exhausted; leave the old release running and retry.")
    return seconds


def cached(ref, deadline, *, run, clock):
    """A local tag or image ID alone does not prove the exact approved digest."""
    try:
        result = run(
            [*DOCKER, "image", "inspect", "--format", "{{json .RepoDigests}}", ref],
            check=False,
            capture_output=True,
            text=True,
            timeout=remaining(deadline, clock, 20),
        )
    except subprocess.TimeoutExpired:
        return False
    if result.returncode:
        return False
    try:
        digests = json.loads(result.stdout)
    except (TypeError, ValueError):
        return False
    return isinstance(digests, list) and ref in digests


def stage_images(
    refs,
    *,
    run=subprocess.run,
    clock=time.monotonic,
    sleep=time.sleep,
    log=print,
    budget=BUDGET_SECONDS,
    per_attempt=ATTEMPT_SECONDS,
):
    """Sequential bounded retries, with exact local digest reuse across runs.

    Docker retains already completed content-addressed layers. Interrupted layers
    may restart; never delete or prune images to force a new download. A successful
    pull is followed by an explicit exact-digest inspection before returning.
    """
    validate_refs(refs)
    deadline = clock() + budget
    for ref in refs:
        component = IMAGE.fullmatch(ref)[1]
        for attempt in range(MAX_ATTEMPTS):
            if cached(ref, deadline, run=run, clock=clock):
                log(f"{component}: approved image already present")
                break
            log(f"{component}: staging attempt {attempt + 1}/{MAX_ATTEMPTS}")
            try:
                result = run(
                    [*DOCKER, "pull", ref],
                    check=False,
                    capture_output=True,
                    text=True,
                    timeout=remaining(deadline, clock, per_attempt),
                )
            except subprocess.TimeoutExpired:
                log(f"{component}: staging timed out")
            else:
                if result.returncode == 0:
                    if not cached(ref, deadline, run=run, clock=clock):
                        raise StageError(f"{component}: staged image digest could not be verified.")
                    log(f"{component}: approved image verified")
                    break
                detail = (result.stderr or "").lower()
                if any(message in detail for message in PERMANENT_ERRORS):
                    raise StageError(f"{component}: staging requires administrator review.")
                log(f"{component}: staging interrupted")
            if attempt + 1 == MAX_ATTEMPTS:
                raise StageError(
                    f"{component}: staging retries exhausted; leave old release running."
                )
            # Check the exact digest again before the next pull (a previous
            # request may have finished locally despite an interrupted client).
            sleep(remaining(deadline, clock, RETRY_SECONDS[attempt]))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "images", nargs="+", help="Exact digests from the validated release manifest"
    )
    args = parser.parse_args(argv)
    try:
        if os.geteuid() != 0:
            raise StageError("Run only from the trusted institute host updater.")
        stage_images(args.images, log=lambda message: print(message, flush=True))
    except StageError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except (OSError, subprocess.SubprocessError, UnicodeError):
        print("Image staging command failed; leave the old release running.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
