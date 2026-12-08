"""Format5 RAG history. No previews, credentials, model files or vectors in a project ZIP."""

import json


def empty_rag():
    return {"answers": [], "requests": []}


def read_rag(db, project_id):
    if getattr(db, "dialect", None) != "postgresql":
        return empty_rag()
    return {
        key: [
            json.loads(row[0])
            for row in db.execute(
                f"SELECT record FROM {table} WHERE project_id=? ORDER BY id", (project_id,)
            )
        ]
        for key, table in (("answers", "rag_answers"), ("requests", "rag_answer_requests"))
    }
