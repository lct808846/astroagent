"""Import the AstroDB catalog CSVs and their field dictionary into local development."""

import argparse
import csv
import gzip
import io
import json
import os
import re
import tarfile
from pathlib import Path
from urllib.parse import urlsplit

from astroagent.auth_config import AuthSettings
from astroagent.auth_store import AuthStore
from astroagent.catalog_schemas import CatalogPolicy, CatalogPublish
from astroagent.catalog_service import prepare_version
from astroagent.catalog_store import CatalogStore
from astroagent.config import LocalSettings
from astroagent.table_io import ParsedTable, sha256_hex
from astroagent.table_schemas import TableColumnMeta

LOCK = 1_576_066_371
PREFIX = "media/catalog_archives/"
IDENTIFIERS = {
    "allwise_pleiades": ("allwise",),
    "bright_star_catalog": ("hr",),
    "tycho2_pleiades": ("tyc1", "tyc2", "tyc3"),
    "sdss_dr17_stars": (),
}
COPY_ESCAPES = {"t": "\t", "n": "\n", "r": "\r", "\\": "\\"}


def catalog_metadata(path):
    """Read just the archive_catalog COPY block emitted by pg_restore."""
    with path.open(encoding="utf-8") as stream:
        header = next(line for line in stream if line.startswith("COPY public.archive_catalog ("))
        fields = header.partition("(")[2].partition(")")[0].split(", ")
        for line in stream:
            if line.rstrip("\n") == r"\.":
                break
            values = [
                re.sub(r"\\([tnr\\])", lambda m: COPY_ESCAPES[m[1]], value)
                for value in line.rstrip("\n").split("\t")
            ]
            entry = dict(zip(fields, values, strict=True))
            if entry["is_public"] != "t":
                raise ValueError(f"{entry['table_name']} is unpublished in the source")
            yield entry


def table_from_csv(raw, entry):
    fields = json.loads(entry["columns"])
    reader = csv.reader(io.StringIO(raw.decode("utf-8"), newline=""), strict=True)
    names = next(reader)
    if names != [column["name"] for column in fields]:
        raise ValueError(f"{entry['table_name']} has a different CSV header")
    rows = [[value or None for value in row] for row in reader]
    if len(rows) != int(entry["row_count"]) or any(len(row) != len(names) for row in rows):
        raise ValueError(f"{entry['table_name']} has inconsistent rows")
    columns = [
        TableColumnMeta(
            name=column["name"],
            kind=(
                "integer"
                if column["type"] in {"smallint", "integer", "bigint"}
                else "number"
                if column["numeric"]
                else "text"
            ),
            dtype=column["type"],
            unit=column["unit"] or None,
            description=column["description"][:500] or None,
            ucd=column["ucd"] or None,
            missing=sum(row[index] is None for row in rows),
        )
        for index, column in enumerate(fields)
    ]
    key = entry["table_name"]
    warnings = []
    id_fields = IDENTIFIERS.get(key, (entry["id_col"],))
    if len(id_fields) == 1:
        identifier = id_fields[0]
    else:
        identifier = "handoff_source_id" if id_fields else "handoff_row_id"
        indices = [names.index(name) for name in id_fields]
        columns.append(TableColumnMeta(name=identifier, kind="identifier"))
        for ordinal, row in enumerate(rows, 1):
            row.append("-".join(row[index] for index in indices) if indices else str(ordinal))
        if not id_fields:
            warnings.append("交接样本缺少原始源编号。handoff_row_id 为归档行号。")
        else:
            warnings.append("handoff_source_id 由原表的 Tycho-2 三段编号组成。")
    return ParsedTable(columns, rows, "csv", None, None, warnings=warnings), identifier


def publication(entry, identifier, digest, existing):
    source = entry["source"].strip() or "AstroDB"
    tags = [tag.strip()[:40] for tag in entry["tags"].split(",") if tag.strip()][:12]
    coverage = entry["origin_query"].strip() or entry["description"].strip()
    return CatalogPublish(
        group_id=existing["group_id"] if existing else None,
        key=entry["table_name"],
        name=(existing["name"] if existing else entry["title"])[:128],
        description=(existing["description"] if existing else entry["description"] or source)[
            :2000
        ],
        tags=existing["tags"] if existing else tags,
        institution=source[:128],
        source_table=entry["table_name"],
        citation=(entry["citation"].strip() or f"AstroDB v1.0-handoff · {source}")[:1000],
        source_url=entry["reference_url"] or None,
        collected_on=entry["created"][:10],
        coverage=(coverage or f"AstroDB v1.0-handoff · {entry['table_name']}")[:2000],
        source_id_column=identifier,
        expected_sha256=digest,
        coordinates={
            "longitude": entry["ra_col"],
            "latitude": entry["dec_col"],
            "frame": "icrs",
        },
        policy=CatalogPolicy(allow_download=True, allow_copy=True, allow_model_summary=True),
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("metadata", type=Path)
    parser.add_argument("media", type=Path)
    parser.add_argument("counts", type=Path)
    args = parser.parse_args()
    auth = AuthSettings()
    local = LocalSettings()
    location = urlsplit(os.environ.get("ASTROAGENT_DATABASE_URL", ""))
    if (
        os.environ.get("ASTROAGENT_DEV_STACK") != "astroagent-dev"
        or not auth.local_http
        or (location.hostname, location.path) != ("postgres", "/astroagent_dev")
    ):
        raise SystemExit("The handoff importer requires the local astroagent-dev stack.")

    entries = list(catalog_metadata(args.metadata))
    expected = {}
    for line in args.counts.read_text(encoding="utf-8").splitlines():
        name, _, count = line.partition("|")
        if name.startswith("cat.") and count.isdecimal() and int(count):
            expected[name.removeprefix("cat.")] = int(count)
    declared = {entry["table_name"]: int(entry["row_count"]) for entry in entries}
    if len(entries) != 22 or expected != declared or sum(declared.values()) != 934_627:
        raise SystemExit("The handoff table list does not match the catalog metadata.")

    store = CatalogStore(AuthStore(local, auth), local.data_dir)
    with store.auth.connect() as db:
        if db.execute("SELECT current_database() AS name").fetchone()["name"] != "astroagent_dev":
            raise SystemExit("Unexpected target database.")
        admins = db.execute(
            "SELECT id,generation,admin FROM public.auth_users "
            "WHERE admin AND active AND NOT disabled ORDER BY created_at,id LIMIT 2"
        ).fetchall()
        if not admins:
            raise SystemExit("An active local administrator is required.")
        actor = admins[0]
    with tarfile.open(args.media, "r:gz") as archive:
        files = {member.name: member for member in archive if member.isfile()}
        if {PREFIX + key + ".csv.gz" for key in declared} != set(files):
            raise SystemExit("The handoff media does not match the registered star tables.")
        for entry in entries:
            key = entry["table_name"]
            with archive.extractfile(files[PREFIX + key + ".csv.gz"]) as compressed:
                raw = gzip.decompress(compressed.read())
            table, identifier = table_from_csv(raw, entry)
            with store.access(actor, "astrodb_handoff_import") as db:
                db.execute("SET LOCAL statement_timeout='180s'")
                db.execute("SELECT pg_advisory_xact_lock(%s)", (LOCK,))
                existing = db.execute(
                    "SELECT group_id,name,description,tags FROM astronomy_catalog.datasets "
                    "WHERE key=%s AND NOT archived ORDER BY id LIMIT 2",
                    (key,),
                ).fetchall()
                if len(existing) > 1:
                    raise ValueError(f"Ambiguous destination for {key}")
                payload = publication(
                    entry, identifier, sha256_hex(raw), next(iter(existing), None)
                )
                metadata, table, coordinates = prepare_version(
                    payload, f"{key}.csv", raw, table=table
                )
                metadata["origin_query"] = entry["origin_query"] or None
                result = store.publish(
                    db, actor, payload, metadata, table=table, coordinates=coordinates, raw=raw
                )
                stored = db.execute(
                    "SELECT count(*) AS count FROM astronomy_catalog.rows "
                    "WHERE dataset_id=%s AND version=%s",
                    (result.entry.id, result.data.version),
                ).fetchone()["count"]
                if stored != declared[key]:
                    raise ValueError(
                        f"{key} was written with {stored} rows, expected {declared[key]}"
                    )
            print(f"{key} v{result.data.version}: {stored:,}", flush=True)


if __name__ == "__main__":
    main()
