"""Synthetic model, real Agent loop, tenant services, queue, persisted events and CSRF."""

import json
import time
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from langchain_core.messages import AIMessage, ToolMessage
from test_identity_postgres import ORIGIN, account, post, synthetic_admin
from test_identity_postgres import identity_client as _identity_client
from test_v3_literature_identity import synthetic_pdf
from test_v28_library import upload

from astroagent.agent_schema import install_v27_control_plane
from astroagent.catalog_store import install_catalog_schema
from astroagent.system_capabilities import REGISTRY, Context, execute, visible
from astroagent.tool_catalog import build_turn_tool_catalog

identity_client = _identity_client


def test_capability_scope_and_size():
    catalog = build_turn_tool_catalog(
        include_agent_tools=True,
        include_shared_catalogs=True,
        include_paper_collab=True,
        include_literature_save=True,
        system_admin=False,
    )
    initial = visible(catalog, "full", [])
    assert initial.get("system_load") and not initial.get("system_project_create")
    assert not visible(catalog, "full", ["catalog_admin"]).get("system_catalog_group")
    browse = visible(catalog, "discovery", ["catalog_browse"])
    advanced = visible(catalog, "discovery", ["catalogs"])
    assert browse.get("system_catalog_directory") and browse.get("get_database_overview")
    assert not browse.get("query_database_catalogs")
    assert not browse.get("prepare_shared_catalog_action")
    assert not browse.get("system_catalog_copy")
    assert advanced.get("query_database_catalogs") and advanced.get("prepare_shared_catalog_action")
    assert advanced.get("get_database_overview")
    assert len(json.dumps(browse.model_tool_definitions(), ensure_ascii=False)) < (
        len(json.dumps(advanced.model_tool_definitions(), ensure_ascii=False)) / 2
    )

    assert visible(catalog, "full", ["projects"]).get("system_project_create")
    assert not build_turn_tool_catalog(system_admin=True, skill_allowed_tools=["query_gaia"]).get(
        "system_load"
    )
    sizes = [
        len(json.dumps(view.model_tool_definitions(), ensure_ascii=False).encode())
        for view in (initial, visible(catalog, "full", ["projects"]), catalog)
    ]
    print("Tool definition UTF-8 bytes (initial, projects, full)", sizes)
    assert sizes[0] < sizes[1] < sizes[2] * 0.5


def scripted(client, monkeypatch):
    with client.store.connect() as db:
        install_v27_control_plane(db)
    monkeypatch.setattr("astroagent.agent_planner.LivePlan.should_plan", lambda *a: False)
    monkeypatch.setattr(
        "astroagent.memory_service.MemoryService.process_completed_turn", lambda *a, **kw: None
    )
    script = []
    outputs = []
    exposed = []

    def factory(settings, *, tool_catalog, **kwargs):
        def invoke(messages):
            exposed.append(tool_catalog.tool_ids)
            if isinstance(messages[-1], ToolMessage):
                outputs.append(json.loads(messages[-1].content))
            if script:
                name, args = script.pop(0)
                return AIMessage(
                    content="", tool_calls=[{"name": name, "args": args, "id": str(uuid4())}]
                )
            return AIMessage(content="操作已完成")

        return SimpleNamespace(invoke=invoke)

    monkeypatch.setattr("astroagent.agent.create_model", factory)

    def run(message, group, actions, ok=True, *, direct=False, attachments=None):
        before = len(exposed)
        script.extend(actions if direct else [("system_load", {"groups": [group]}), *actions])
        cid = post(client, "conversations", {"title": "Synthetic"}).json()["id"]
        body = {"client_request_id": str(uuid4()), "message": message, "mode": "agent"}
        if attachments:
            body["attachments"] = attachments
        submitted = post(client, f"conversations/{cid}/runs", body)
        assert submitted.status_code == 201, submitted.text
        rid = submitted.json()["id"]
        deadline = time.monotonic() + 30
        acked = set()
        while time.monotonic() < deadline:
            result = client.get("/api/v1/runs/" + rid).json()
            for event in result["events"]:
                if event["type"] != "browser.request" or event["seq"] in acked:
                    continue
                acked.add(event["seq"])
                assert "completion_language" not in event["payload"]["args"]
                ack = {"action_id": event["payload"]["action_id"], "seq": event["seq"], "ok": ok}
                route = f"runs/{rid}/browser-receipts"
                assert post(client, route, {**ack, "action_id": str(uuid4())}).status_code == 409
                if event["payload"]["kind"] == "default_model":
                    saved = post(client, "model-providers/default", event["payload"]["args"])
                    assert saved.status_code == 200, saved.text
                receipt = post(client, route, ack)
                assert receipt.status_code == 200, receipt.text
                assert post(client, route, ack).status_code == 409
            if result["finished_at"]:
                break
            time.sleep(0.1)
        assert result["state"] in ("succeeded", "partial"), (
            result["error_code"],
            result["error_message"],
            outputs,
        )
        assert not script and not result["approvals"], outputs
        assert actions[0][0] in exposed[-1]
        assert post(client, f"conversations/{cid}/runs", body).json()["id"] == rid
        if direct:
            assert len(exposed) == before + 1, exposed[before:]
            assert "已切换为深色主题" in result["answer_text"]
        elif ok and actions[-1][0].startswith("system_"):
            assert outputs[-1]["status"] == "success", outputs
        return result

    return run, outputs


@pytest.mark.identity
@pytest.mark.postgres
def test_real_run_and_browser_ack(identity_client, monkeypatch):
    client = identity_client
    account(client, "system@example.org")
    run, outputs = scripted(client, monkeypatch)
    run(
        "调成夜间配色",
        "appearance",
        [("system_appearance", {"theme": "obsidian", "completion_language": "zh-CN"})],
        direct=True,
    )
    run(
        "帮我创建一个名为“双星团研究”的项目。",
        "projects",
        [("system_project_create", {"name": "双星团研究"})] * 2,
    )
    assert outputs[-1]["reused_this_turn"]
    assert [p["name"] for p in client.get("/api/v1/projects").json()] == ["双星团研究"]
    run("查询当前任务及完成状态。", "tasks", [("system_tasks", {})])
    assert {"running", "succeeded"} <= {row["state"] for row in outputs[-1]["data"]["items"]}
    run(
        "把主题切换为浅色，关闭动画效果。",
        "appearance",
        [("system_appearance", {"theme": "emerald", "reducedMotion": True})],
    )
    assert outputs[-1]["data"]["acknowledged"]
    run(
        "把界面语言切换为英文，再恢复中文。",
        "appearance",
        [("system_appearance", {"locale": lang}) for lang in ("en", "zh-CN")],
    )
    assert [r["data"]["locale"] for r in outputs[-2:]] == ["en", "zh-CN"]
    failed = run(
        "切换英文",
        "appearance",
        [("system_appearance", {"locale": "en", "completion_language": "en"})],
        False,
    )
    assert "操作已完成" not in failed["answer_text"] and outputs[-1]["code"] == "browser_failed"

    provider = post(
        client,
        "model-providers",
        {
            "revision": 0,
            "id": "fixture",
            "name": "Fixture",
            "base_url": "https://models.example.org/v1",
            "api_key": "synthetic-never-return-to-agent",
            "models": [{"id": "local-test", "label": "Fixture"}],
        },
        "PUT",
    )
    assert provider.status_code == 200, provider.text
    state = provider.json()
    selected = state["providers"][0]["models"][0]["selection_id"]
    run(
        "将个人默认模型切换成 Fixture",
        "settings",
        [
            ("system_model_list", {}),
            ("system_default_model", {"model": selected, "revision": state["revision"]}),
        ],
    )
    assert client.get("/api/v1/models").json()["default_model"] == selected
    assert "synthetic-never-return-to-agent" not in str(outputs)
    assert "api_key" not in str(outputs)


@pytest.mark.identity
@pytest.mark.postgres
def test_private_library_projects_and_catalogs(identity_client, monkeypatch):
    admin = identity_client
    with admin.store.connect() as db:
        install_catalog_schema(db)
        db.execute(Path("migrations/0002_library.sql").read_text())
    synthetic_admin(admin)
    with admin.store.connect() as db:
        actor = dict(db.execute("SELECT * FROM public.auth_users WHERE admin").fetchone())
    service = admin.identity.tenants.for_user(actor)
    req = SimpleNamespace(app=admin.app, state=SimpleNamespace(principal=actor))
    ctx = Context(service, req, None)
    admin_tool = REGISTRY["system_catalog_group"]
    result = execute(
        ctx,
        "system_catalog_group",
        admin_tool.args.model_validate({"group": {"name": "Synthetic"}}),
    )
    assert result["status"] == "success" and result["data"]["name"] == "Synthetic", result
    group_id = result["data"]["id"]
    edited = execute(
        ctx,
        "system_catalog_group",
        admin_tool.args.model_validate({"group_id": group_id, "group": {"name": "Renamed"}}),
    )
    assert edited["data"]["name"] == "Renamed", edited
    assert any(
        x["id"] == group_id
        for x in execute(ctx, "system_catalog_groups", REGISTRY["system_catalog_groups"].args())[
            "data"
        ]["groups"]
    )
    sample = Path("docs/development/v2.4.0/samples/meridian_a.csv").read_bytes()
    meta = {
        "key": "meridian_a",
        "name": "Meridian A",
        "description": "Synthetic",
        "institution": "Test",
        "source_table": "meridian_a",
        "citation": "Synthetic",
        "collected_on": "2026-11-29",
        "coverage": "synthetic",
        "source_id_column": "source_id",
        "coordinates": {"longitude": "ra", "latitude": "dec", "frame": "icrs"},
        "expected_sha256": sha256(sample).hexdigest(),
    }
    published = admin.post(
        "/api/v1/catalogs/publish",
        data={"metadata": json.dumps(meta)},
        files={"file": ("meridian_a.csv", sample, "text/csv")},
        headers={
            "Origin": ORIGIN,
            "X-CSRF-Token": admin.get("/api/v1/auth/csrf").json()["csrf_token"],
        },
    )
    assert published.status_code == 200, published.text
    with closing(admin.fresh()) as user:
        user.store = admin.store
        account(user, "reader@example.org")
        with admin.store.connect() as db:
            principal = dict(
                db.execute(
                    "SELECT * FROM public.auth_users WHERE email_key=%s", ("reader@example.org",)
                ).fetchone()
            )
        service = admin.identity.tenants.for_user(principal)
        req = SimpleNamespace(app=admin.app, state=SimpleNamespace(principal=principal))
        ctx = Context(service, req, None)

        def invoke(name, /, **kwargs):
            key = "system_" + name
            result = execute(ctx, key, REGISTRY[key].args.model_validate(kwargs))
            assert result["status"] == "success", (name, result)
            return result["data"]

        run, outputs = scripted(user, monkeypatch)
        run(
            "数据库中有哪些数据？列出可用星表及实际记录数量。",
            "catalogs",
            [("query_database_catalogs", {"request": {"action": "find", "asset_type": "catalog"}})],
        )
        assert "Meridian A" in str(outputs[-1]) and "'row_count': 3" in str(outputs[-1])
        # The lightweight route is model-selectable and reads the same
        # permission-filtered catalog without exposing the large query union.
        run(
            "数据库目录有哪些星表和行数？",
            "catalog_browse",
            [("system_catalog_directory", {"asset_type": "catalog", "page": 1})],
        )
        listing = outputs[-1]["data"]
        assert listing["page"] == 1 and listing["has_more"] is False
        assert [(r["name"], r["row_count"]) for r in listing["catalogs"]] == [("Meridian A", 3)]

        run(
            "站内有哪些星表？随机读三条，不联网，不改数据。",
            "catalog_browse",
            [("system_catalog_directory", {"asset_type": "catalog", "random_sample": 3})],
        )
        sample_result = outputs[-1]["data"]["sample"]
        assert len(sample_result["rows"]) == 3
        assert sample_result["source"]["path"] == "/catalogs/" + published.json()["entry"]["id"]

        from astroagent.database_schemas import CatalogReadTool

        rows, _ = service.catalog_agent.run(
            "query_database_catalogs",
            CatalogReadTool.model_validate(
                {"request": {"action": "find", "asset_type": "catalog"}}
            ),
            [],
        )
        assert [(r["name"], r["row_count"]) for r in rows["catalogs"]] == [("Meridian A", 3)]
        catalog_id = published.json()["entry"]["id"]
        assert post(
            admin,
            f"catalogs/{catalog_id}/policy",
            {"allow_model_summary": True, "allow_model_rows": False},
            "PUT",
        ).is_success
        denied = invoke("catalog_directory", random_sample=3)
        assert denied["sample"] == {"status": "no_authorized_catalog_on_page"}
        assert denied["catalogs"][0]["allow_model_rows"] is False
        run(
            "核实星表目录和记录数",
            "catalog_browse",
            [("system_catalog_directory", {"asset_type": "catalog"})] * 2,
        )
        assert outputs[-1]["previous_tool_call_id"] and "data" not in outputs[-1]
        raw = synthetic_pdf()
        info = upload(user, "library/inspect", raw)
        book = {**info["book"], "title": "Synthetic cluster study", "kind": "article"}
        item = upload(user, "literature/files", raw, book)
        iid, fid = item["item_id"], item["file_id"]
        submission = post(
            user,
            f"library/submissions/from-private/{fid}",
            {"book": book, "rights": "synthetic", "confirmed": True, "sha256": info["sha256"]},
        )
        assert submission.status_code == 200, submission.text
        decision = post(
            admin,
            f"admin/library/submissions/{submission.json()['id']}/decision",
            {"action": "publish", "revision": 1, "sha256": info["sha256"]},
        )
        assert decision.is_success, decision.text
        run(
            "我的文献库和公共图书馆分别有哪些文献？",
            "library",
            [("system_personal_library", {}), ("system_public_library", {})],
        )
        assert [r["data"]["total"] for r in outputs[-2:]] == [1, 1]
        assert invoke("personal_library")["items"][0]["id"] == iid
        edition = invoke("public_library")["items"][0]["edition_id"]
        assert invoke("edition", edition_id=edition)["book"]["title"] == book["title"]
        assert (
            "Synthetic cluster" in invoke("read_literature", file_id=fid, scope="private")["text"]
        )
        assert invoke("literature_detail", item_id=iid)["files"][0]["id"] == fid
        assert invoke("personal_library", q="no such title")["total"] == 0
        pid = invoke("project_create", name="双星团研究")["id"]
        run(
            "把指定文献 Synthetic cluster study 加入双星团研究项目。",
            "projects",
            [
                ("system_projects_list", {"q": "双星团研究"}),
                ("system_load", {"groups": ["library", "reading"]}),
                ("system_personal_library", {"q": "Synthetic cluster study"}),
                ("system_literature_detail", {"item_id": iid}),
                (
                    "system_literature_to_project",
                    {"item_id": iid, "file_id": fid, "project_id": pid},
                ),
            ],
        )
        assert (
            user.get(f"/api/v1/literature/items/{iid}/knowledge-links").json()["links"][0][
                "project_id"
            ]
            == pid
        )
        assert invoke("project_detail", project_id=pid)["document_count"] == 1
        other = post(admin, "projects", {"name": "Other"}).json()["id"]
        for group, name, args in [
            ("catalogs", "system_load", {"groups": ["catalog_admin"]}),
            ("projects", "system_project_detail", {"project_id": other}),
            (
                "library",
                "system_literature_to_project",
                {"project_id": other, "item_id": iid, "file_id": fid},
            ),
        ]:
            failed = run("尝试管理共享分类或访问其他账号项目", group, [(name, args)], False)
            assert outputs[-1]["status"] == "error"
            assert "操作已完成" not in failed["answer_text"]
        for key, kwargs in [
            ("catalog_group", {"group": {"name": "Forbidden"}}),
            ("project_detail", {"project_id": other}),
            ("literature_to_project", {"project_id": other, "item_id": iid, "file_id": fid}),
        ]:
            spec = REGISTRY["system_" + key]
            result = execute(ctx, "system_" + key, spec.args.model_validate(kwargs))
            assert result.get("category") in ("forbidden", "not_found"), result
        assert admin.get(f"/api/v1/projects/{other}").json()["document_count"] == 0
        prefs = invoke("memory_read")
        invoke(
            "memory_update",
            auto_extract=False,
            cross_session_injection=False,
            history_retrieval=False,
            expected_revision=prefs["revision"],
        )
        assert not user.get("/api/v1/memories/preferences").json()["auto_extract"]
        assert invoke("alerts_update", topics=["compute"], minutes=60)["minutes"] == 60
        assert invoke("alerts")["mail"]["topics"] == ["compute"]
        assert invoke("alerts_update", minutes=360)["topics"] == ["compute"]
        assert invoke("model_list")["models"]
        assert invoke("skill_list")["skills"]
        assert invoke("feedback_list")["items"] == []
        assert invoke("title_settings")
        conversation = invoke("conversation_create", title="归属测试", project_id=pid)
        cid = conversation["id"]
        invoke("conversation_rename", conversation_id=cid, change={"title": "新标题"})
        move = dict(project_id=pid, conversation_id=cid)
        preview = invoke("move_preview", **move, remove=True)
        assert preview["blocking_reasons"]
        assert invoke("submissions")["total"] == 1
        assert invoke("documents", project_id=pid)["total"] == 1
        assert invoke("datasets", project_id=pid)["datasets"] == []
        assert invoke("snapshots", project_id=pid)["total"] == 0
        assert invoke("plot_history", project_id=pid, kind="operations")["total"] == 0
        assert invoke("schedule_list", project_id=pid)["total"] == 0
        assert invoke("conversation_turns", conversation_id=cid)["total"] == 0
        assert invoke("conversations_list", q="新标题")["items"][0]["project_id"] == pid
        invoke("conversation_archive", conversation_id=cid, archived=True)
        assert invoke("conversations_list", archived=True)["items"][0]["id"] == cid
        invoke("conversation_archive", conversation_id=cid, archived=False)
        project = invoke("project_detail", project_id=pid)
        renamed = invoke(
            "project_rename", project_id=pid, name="新项目名", expected_revision=project["revision"]
        )
        assert renamed["name"] == "新项目名"
        invoke(
            "project_archive", project_id=pid, archived=True, expected_revision=renamed["revision"]
        )
        assert invoke("projects_list", archived=True)["items"][0]["id"] == pid
        seed_pages(service, book, edition)
        for tool, field in [("personal_library", "id"), ("public_library", "edition_id")]:
            first, second = invoke(tool), invoke(tool, page=2)
            assert first["total"] == second["total"] == 22
            assert first["has_more"] and not second["has_more"]
            assert len({r[field] for r in first["items"] + second["items"]}) == 22


def seed_pages(service, book, edition):
    from astroagent.library import Book, private_item

    repo = service.repository
    with repo.connection() as db, repo.transaction(db):
        for i in range(21):
            row = {**book, "title": f"合成书目 {i:02}"}
            private_item(db, Book.model_validate(row), separate=True)
            key = str(uuid4())
            db.execute("INSERT INTO research_library.works VALUES (?,?)", (key, row["title"]))
            db.execute(
                "INSERT INTO research_library.editions(id,work_id,book) VALUES (?,?,?::jsonb)",
                (key, key, json.dumps(row)),
            )
            db.execute(
                "INSERT INTO research_library.submissions(id,book,rights,status) "
                "VALUES (?,?::jsonb,'synthetic','published')",
                (key, json.dumps(row)),
            )
            db.execute(
                "INSERT INTO research_library.files(id,edition_id,format,identifier,sha256,"
                "content,analysis,published) SELECT ?,?,format,identifier,?,content,analysis,true "
                "FROM research_library.files WHERE edition_id=?",
                (key, key, sha256(key.encode()).hexdigest(), edition),
            )


def test_policy_and_browser_input_boundaries():
    from pydantic import ValidationError

    from astroagent.agent_runtime_hooks import AgentRunHooks
    from astroagent.browser_actions import Appearance, SetPreference
    from astroagent.system_capabilities import sanitize

    for schema, body in [
        (Appearance, {}),
        (Appearance, {"theme": "raw"}),
        (Appearance, {"api_key": "blocked"}),
        (SetPreference, {"key": "externalConfirm", "value": "off"}),
    ]:
        with pytest.raises(ValidationError):
            schema.model_validate(body)
    assert sanitize({"password": "hidden", "nested": ["api_key=hidden"]}) == {
        "nested": ["[redacted]"]
    }
    for mode, allowed in [("agent", True), ("chat", True), ("plan", False)]:
        hooks = AgentRunHooks(
            run_id="test", conversation_id="test", project_id=None, mode=mode, goal="创建项目"
        )
        ok, _ = hooks.check_tool_allowed(
            step_id="1",
            tool_name="system_project_create",
            tool_source="builtin",
            tool_version="",
            arguments={"name": "Synthetic"},
        )
        assert ok is allowed


def test_cancel_keeps_other_approval_waiting(tmp_path):
    from threading import Event
    from unittest.mock import Mock

    from astroagent.agent_runs import AgentRunService
    from astroagent.agent_schemas import AgentRunControlRequest

    repository = SimpleNamespace(settings=SimpleNamespace(data_dir=tmp_path))
    runs = AgentRunService(SimpleNamespace(repository=repository))
    runs.store = Mock()
    runs.store.get_run.return_value = SimpleNamespace(state="waiting_approval")
    target, other = Event(), Event()
    runs._approval_waiters = {
        "first": (target, {"run_id": "one"}),
        "second": (other, {"run_id": "two"}),
    }
    runs.control_run("one", AgentRunControlRequest(control_request_id=uuid4(), action="cancel"))
    assert target.is_set() and not other.is_set()


def test_timeout_and_checkpoint_order(monkeypatch):
    from astroagent import browser_actions
    from astroagent.agent_inference import completed_writes
    from astroagent.errors import ServiceError

    now = iter([10, 36])
    monkeypatch.setattr(browser_actions, "time", SimpleNamespace(time=lambda: next(now)))
    store = SimpleNamespace(append_event=lambda *args, **kwargs: SimpleNamespace(seq=1))
    ctx = SimpleNamespace(
        service=SimpleNamespace(runs=SimpleNamespace(store=store)),
        hooks=SimpleNamespace(run_id="test"),
    )
    with pytest.raises(ServiceError, match=".*") as exc:
        browser_actions.request_action(ctx, "appearance", browser_actions.Appearance(locale="en"))
    assert exc.value.error.code == "browser_timeout"

    messages = []
    for locale in ["en", "zh-CN"]:
        key = str(uuid4())
        messages.extend(
            [
                AIMessage(
                    content="",
                    tool_calls=[
                        {"id": key, "name": "system_appearance", "args": {"locale": locale}}
                    ],
                ),
                ToolMessage(
                    name="system_appearance",
                    tool_call_id=key,
                    content=json.dumps(
                        {"status": "success", "data": {"acknowledged": True, "locale": locale}}
                    ),
                ),
            ]
        )
    assert [r["data"]["locale"] for r in completed_writes(messages, None).values()] == ["zh-CN"]
