"""Format 6 plotting history; import never runs code or calls a model."""

import base64
import json

from astroagent.plot_store import ready


def empty():
    return {"datasets": [], "operations": [], "outputs": []}


def read(db, project_id):
    if not ready(db):
        return empty()
    datasets = [
        {
            "info": json.loads(r[0]),
            "data": base64.b64encode(r[1]).decode(),
            "original": base64.b64encode(r[2]).decode(),
        }
        for r in db.execute(
            "SELECT record,data,original FROM plot_datasets WHERE project_id=? ORDER BY id",
            (project_id,),
        )
    ]
    operations = [
        json.loads(r[0])
        for r in db.execute(
            "SELECT record FROM plot_operations WHERE project_id=? ORDER BY id", (project_id,)
        )
    ]
    outputs = [
        {"run_id": r[0], "name": r[1], "content": base64.b64encode(r[2]).decode()}
        for r in db.execute(
            "SELECT o.run_id,o.name,o.content FROM plot_outputs o "
            "JOIN plot_operations p ON p.id=o.run_id "
            "WHERE p.project_id=? ORDER BY o.run_id,o.name",
            (project_id,),
        )
    ]
    return {"datasets": datasets, "operations": operations, "outputs": outputs}
