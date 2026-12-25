"""Account-only event summaries. No research content is sent by email."""

from datetime import UTC, datetime, timedelta

TOPICS = {
    "compute": "模拟完成",
    "failure": "计算失败",
    "invite": "论文邀请",
    "review": "论文批注",
    "agent_done": "研究任务完成",
    "agent_failed": "研究任务失败",
    "agent_approval": "任务等待授权",
}


def events(db, user, since, until):
    params = {"id": user["id"], "ns": user["namespace"], "start": since, "end": until}
    counts = {}
    if db.execute("SELECT to_regclass('public.compute_tasks') AS t").fetchone()["t"]:
        for row in db.execute(
            "SELECT state,count(*) AS n FROM public.compute_tasks WHERE account_id=%(id)s "
            "AND namespace=%(ns)s AND finished_at>%(start)s AND finished_at<=%(end)s "
            "AND state IN ('succeeded','failed') GROUP BY state",
            params,
        ).fetchall():
            counts["compute" if row["state"] == "succeeded" else "failure"] = row["n"]
    ns = str(user.get("namespace") or "")
    from psycopg import sql

    from astroagent.agent_schema import TENANT_NS_RE

    if TENANT_NS_RE.fullmatch(ns):
        exists = db.execute("SELECT to_regclass(%s) AS t", (f"{ns}.agent_runs",)).fetchone()
        if exists and exists["t"]:
            q = sql.SQL(
                "SELECT state, count(*) AS n FROM {}.agent_runs "
                "WHERE updated_at > %s AND updated_at <= %s "
                "AND state IN ('succeeded','partial','failed','waiting_approval') GROUP BY state"
            ).format(sql.Identifier(ns))
            for row in db.execute(q, (since.isoformat(), until.isoformat())).fetchall():
                st = row["state"]
                if st in ("succeeded", "partial"):
                    counts["agent_done"] = counts.get("agent_done", 0) + int(row["n"])
                elif st == "failed":
                    counts["agent_failed"] = int(row["n"])
                elif st == "waiting_approval":
                    counts["agent_approval"] = int(row["n"])
    if db.execute("SELECT to_regclass('paper_collab.invitations') AS t").fetchone()["t"]:
        counts["invite"] = db.execute(
            "SELECT count(*) AS n FROM paper_collab.invitations i "
            "JOIN paper_collab.papers p ON p.id=i.paper_id WHERE NOT p.archived "
            "AND i.invitee_id=%(id)s AND i.status='pending' "
            "AND i.created_at>%(start)s AND i.created_at<=%(end)s",
            params,
        ).fetchone()["n"]
        counts["review"] = db.execute(
            "SELECT count(*) AS n FROM paper_collab.comments c "
            "JOIN paper_collab.papers p ON p.id=c.paper_id WHERE NOT p.archived "
            "AND (p.owner_id=%(id)s OR EXISTS (SELECT 1 FROM paper_collab.members m "
            "WHERE m.paper_id=p.id AND m.user_id=%(id)s)) AND c.author_id<>%(id)s "
            "AND c.created_at>%(start)s AND c.created_at<=%(end)s",
            params,
        ).fetchone()["n"]
    return {k: v for k, v in counts.items() if v}


def dispatch_summaries(store):
    with store.connect() as db:
        if not db.execute("SELECT to_regclass('public.workspace_alerts') AS t").fetchone()["t"]:
            return
        users = db.execute(
            "SELECT u.id,u.namespace,u.email_display,a.topics,a.checked_at "
            "FROM public.workspace_alerts a JOIN public.auth_users u ON u.id=a.account_id "
            "WHERE u.active AND NOT u.disabled AND u.approval_status='approved' "
            "AND a.checked_at + a.minutes * interval '1 minute' <= now() "
            "ORDER BY a.checked_at LIMIT 20 FOR UPDATE OF a SKIP LOCKED"
        ).fetchall()
        now = datetime.now(UTC)
        for user in users:
            counts = events(db, user, max(user["checked_at"], now - timedelta(days=7)), now)
            items = [f"{TOPICS[k]} × {n}" for k, n in counts.items() if k in user["topics"]]
            if items:
                store.enqueue_mail_once(
                    db,
                    user["id"],
                    f"workspace:{user['id']}:{user['checked_at'].isoformat()}",
                    {
                        "purpose": "workspace_summary",
                        "email": user["email_display"],
                        "message": "、".join(items) + "。请登录苍穹数智系统查看详情。",
                    },
                )
            db.execute(
                "UPDATE public.workspace_alerts SET checked_at=%s WHERE account_id=%s",
                (now, user["id"]),
            )
