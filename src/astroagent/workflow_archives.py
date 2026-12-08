"""归档schema2的流程与产物关系；所有校验在本地进行，不启动流程。"""

import base64
import json

from astroagent.errors import ServiceError


def read_workflows(db, project_id):
    # Estimate base64 overhead before collecting a potentially large member in memory.
    estimate = db.execute(
        "SELECT coalesce(sum(length(record)),0) FROM workflows WHERE project_id=?", (project_id,)
    ).fetchone()[0]
    estimate += db.execute(
        "SELECT coalesce(sum(length(o.record)+(length(o.content)+2)/3*4),0) "
        "FROM workflow_outputs o JOIN workflows w ON w.id=o.run_id WHERE w.project_id=?",
        (project_id,),
    ).fetchone()[0]
    if estimate > 64 * 1024**2:
        raise ServiceError(413, "project_archive_too_large", "完整流程与产物超过归档单成员上限。")
    run_ids = [
        row[0]
        for row in db.execute(
            "SELECT id FROM workflows WHERE project_id=? ORDER BY id", (project_id,)
        )
    ]
    values = {"runs": [], "operations": [], "outputs": [], "snapshot_refs": []}
    for run_id in run_ids:
        values["runs"].append(
            json.loads(
                db.execute("SELECT record FROM workflows WHERE id=?", (run_id,)).fetchone()[0]
            )
        )
        values["operations"].extend(
            json.loads(row[0])
            for row in db.execute(
                "SELECT record FROM workflow_operations WHERE run_id=? ORDER BY id", (run_id,)
            )
        )
        values["outputs"].extend(
            {"info": json.loads(row[0]), "content_base64": base64.b64encode(row[1]).decode("ascii")}
            for row in db.execute(
                "SELECT record,content FROM workflow_outputs WHERE run_id=? ORDER BY id", (run_id,)
            )
        )
        values["snapshot_refs"].extend(
            {"run_id": run_id, "snapshot_id": row[0]}
            for row in db.execute(
                "SELECT snapshot_id FROM workflow_snapshot_refs "
                "WHERE run_id=? ORDER BY snapshot_id",
                (run_id,),
            )
        )
    return values
