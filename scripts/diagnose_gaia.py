"""Opt-in independent read-only network diagnosis for the fixed Gaia TAP endpoints."""

import argparse
import json
import os
import platform
import socket
import ssl
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit

ENDPOINTS = {
    "esa": "https://gea.esac.esa.int/tap-server/tap/sync",
    "aip": "https://gaia.aip.de/tap/sync",
}
STAGES = ("dns", "direct_tls", "capabilities", "cone_query")
# Each child probes just one endpoint. The process cannot consume the fallback
# endpoint's independent time budget, even when DNS or a streaming read stalls.
STAGE_TIMEOUT = 50


def stage(name, endpoint_name):
    started = time.monotonic()
    endpoint = ENDPOINTS[endpoint_name]
    result = {
        "stage": name,
        "endpoint": endpoint,
        "started_at": datetime.now(UTC).isoformat(),
    }
    try:
        host = urlsplit(endpoint).hostname
        if name == "dns":
            result["addresses"] = sorted(
                {item[4][0] for item in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)}
            )
        elif name == "direct_tls":
            with socket.create_connection((host, 443), timeout=10) as connection:
                with ssl.create_default_context().wrap_socket(
                    connection, server_hostname=host
                ) as tls:
                    result["tls_version"] = tls.version()
            result["path"] = "direct socket; not the requests proxy path"
        elif name == "capabilities":
            import requests

            with requests.get(
                endpoint.rsplit("/", 1)[0] + "/capabilities",
                timeout=(5, 15),
                stream=True,
                allow_redirects=False,
            ) as response:
                result["http_status"] = response.status_code
            result["note"] = "Capabilities status is not a successful scientific query"
        else:
            from astroagent.gaia import GaiaService
            from astroagent.schemas import GaiaQuery

            query = (
                GaiaQuery(mode="source_id", release="DR4", source_id="65225851555715328")
                if name == "source_query"
                else GaiaQuery(
                    mode="cone",
                    release="DR4",
                    ra_deg=56.75,
                    dec_deg=24.12,
                    radius_arcmin=2,
                    limit=3,
                )
            )
            attempts = []
            value = GaiaService(timeout=15, only_endpoint=endpoint).query(
                query, attempt_observer=attempts.append
            )
            result.update(
                adql=value.adql,
                table=value.table,
                rows=value.returned_count if value.status != "error" else None,
                query=query.model_dump(mode="json"),
                query_status=value.status,
                error_code=value.error.code if value.error else None,
                actual_source=value.source.model_dump(mode="json"),
                attempts=attempts,
            )
        result["completed"] = True
    except Exception as exc:
        result.update(completed=False, exception_type=type(exc).__name__)
    result["seconds"] = time.monotonic() - started
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", action="store_true")
    parser.add_argument("--stage", choices=(*STAGES, "source_query"), help=argparse.SUPPRESS)
    parser.add_argument("--endpoint", choices=tuple(ENDPOINTS), default="esa")
    args = parser.parse_args()
    if not args.run:
        parser.error("仅在明确授权联网后使用--run。")
    if args.stage:
        print(json.dumps(stage(args.stage, args.endpoint), ensure_ascii=False))
        return
    from astroagent import __version__

    report = {
        "version": __version__,
        "kind": "gaia_layered_diagnosis",
        "platform": platform.platform(),
        "started_at": datetime.now(UTC).isoformat(),
        "proxy_configured": any(
            os.getenv(key) for key in ("HTTPS_PROXY", "https_proxy", "ALL_PROXY", "all_proxy")
        ),
        "root_cause": "undetermined",
        "stages": [],
    }
    for endpoint_name, endpoint in ENDPOINTS.items():
        for name in STAGES:
            started = time.monotonic()
            try:
                result = subprocess.run(
                    [
                        sys.executable,
                        str(Path(__file__).resolve()),
                        "--run",
                        "--stage",
                        name,
                        "--endpoint",
                        endpoint_name,
                    ],
                    capture_output=True,
                    timeout=STAGE_TIMEOUT,
                    encoding="utf-8",
                    check=False,
                    creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
                )
                if result.returncode or len(result.stdout) > 65536:
                    raise ValueError("No bounded result")
                report["stages"].append(json.loads(result.stdout))
            except Exception as exc:
                report["stages"].append(
                    {
                        "stage": name,
                        "endpoint": endpoint,
                        "completed": False,
                        "exception_type": type(exc).__name__,
                        "seconds": time.monotonic() - started,
                    }
                )
    report["validated_query_endpoints"] = [
        item["endpoint"]
        for item in report["stages"]
        if item["stage"] == "cone_query" and item.get("query_status") == "success"
    ]
    root = (
        Path(__file__).resolve().parents[1]
        / f"docs/test-records/v{__version__}/gaia-diagnosis"
        / datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    )
    root.mkdir(parents=True)
    (root / "report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(root)
    # A working same-release endpoint establishes service availability, not
    # health of the other endpoint or of a different deployment environment.
    return 0 if report["validated_query_endpoints"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
