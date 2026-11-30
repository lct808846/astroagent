"""Shared catalog exports with masked values and exact source identifiers."""

import csv
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from astropy.io import ascii
from astropy.table import MaskedColumn, Table

from astroagent.errors import ServiceError
from astroagent.table_io import export_table_bytes
from astroagent.table_schemas import MAX_TABLE_ROWS


def as_astropy(table):
    result = Table(
        meta={
            "coordinate_frame": table.coordinate_frame or "",
            "reference_epoch": table.ref_epoch or "",
        }
    )
    for index, meta in enumerate(table.columns):
        raw = [row[index] for row in table.rows]
        mask = [value is None for value in raw]
        if meta.kind == "number":
            values = np.array([float(value) if value is not None else 0 for value in raw])
        elif meta.kind == "integer":
            ints = [int(value) if value is not None else 0 for value in raw]
            if all(-(2**63) <= value < 2**63 for value in ints):
                values = np.array(ints, dtype=np.int64)
            else:
                values = np.array([value or "" for value in raw], dtype=str)
        elif meta.kind == "boolean":
            values = np.array([value == "true" for value in raw], dtype=bool)
        else:
            values = np.array([value or "" for value in raw], dtype=str)
        result.add_column(
            MaskedColumn(
                values,
                name=meta.name,
                mask=mask,
                unit=meta.unit or None,
                description=meta.description,
            )
        )
    return result


def shared_export(table, fmt):
    if fmt in {"csv", "fits"} or (fmt == "ecsv" and len(table.rows) <= MAX_TABLE_ROWS):
        data, _, extension = export_table_bytes(table, fmt, allow_empty=True)
        return data, extension
    if fmt == "tsv":
        stream = io.StringIO(newline="")
        writer = csv.writer(stream, delimiter="\t", lineterminator="\n")
        writer.writerow([col.name for col in table.columns])
        writer.writerows(table.rows)
        return stream.getvalue().encode("utf-8"), "tsv"
    if fmt == "json":
        return json.dumps(
            {"columns": [col.model_dump(mode="json") for col in table.columns], "rows": table.rows},
            ensure_ascii=False,
        ).encode("utf-8"), "json"
    converted = as_astropy(table)
    if fmt == "ecsv":
        stream = io.StringIO(newline="")
        ascii.write(converted, stream, format="ecsv")
        return stream.getvalue().encode("utf-8"), "ecsv"
    extension = {"votable": "vot", "parquet": "parquet", "hdf5": "h5"}[fmt]
    try:
        with TemporaryDirectory() as temp:
            target = Path(temp) / f"result.{extension}"
            options = {"path": "data", "serialize_meta": True} if fmt == "hdf5" else {}
            converted.write(target, format=fmt, **options)
            return target.read_bytes(), extension
    except (ImportError, OSError, ValueError, TypeError) as exc:
        raise ServiceError(
            422, "catalog_export_format", "结果无法按指定格式导出，请检查字段或选择其他格式。"
        ) from exc
