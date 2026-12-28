"""Print the capability matrix from the mounted app and live Python registrations."""

import argparse
import json
from collections import defaultdict
from inspect import signature

from astroagent.main import app
from astroagent.system_capabilities import NARROW_GROUPS, REGISTRY, group_for, in_groups, visible
from astroagent.tool_catalog import build_turn_tool_catalog


def catalog(admin):
    return build_turn_tool_catalog(
        include_agent_tools=True,
        include_shared_catalogs=True,
        include_paper_collab=True,
        include_literature_save=True,
        system_admin=admin,
    )


def definitions():
    ordinary = catalog(False)
    return {
        label: view.model_tool_definitions()
        for label, view in [
            ("initial", visible(ordinary, "discovery", [])),
            ("projects", visible(ordinary, "discovery", ["projects"])),
            ("library", visible(ordinary, "discovery", ["library"])),
            ("appearance", visible(ordinary, "discovery", ["appearance"])),
            ("translation", visible(ordinary, "discovery", ["translation"])),
            ("catalog_browse", visible(ordinary, "discovery", ["catalog_browse"])),
            ("catalogs", visible(ordinary, "discovery", ["catalogs"])),
            ("all", ordinary),
        ]
    }


def describe(entry):
    cap = REGISTRY.get(entry.tool_id)
    if cap:
        result = str(signature(cap.handler).return_annotation)
        if isinstance(signature(cap.handler).return_annotation, type):
            result = signature(cap.handler).return_annotation.__name__
        if result.startswith("dict["):
            result = "Record"
        return cap.scope, cap.risk, result
    return (
        entry.access_scope,
        entry.side_effect_level,
        "加载列表" if entry.tool_id == "system_load" else "原工具回执",
    )


# The same handler often has an account and a project route. Map operations,
# never paths, to avoid implying a model can call arbitrary HTTP endpoints.
COVERAGE = {
    "compute": {
        "list_tasks": "simulations",
        "detail": "simulation_detail",
        "cancel": "simulation_cancel",
        "compute_status": "compute_status",
        "copy": "simulation_copy",
        "result": "simulation_result",
        "save_task_to_project": "simulation_to_project",
        "create": "prepare_nbody_simulation",
    },
    "plotting": {
        "page": "plot_history",
        "retain_plot_dataset": "dataset_to_project",
        "run": "prepare_scientific_plot",
    },
    "tables": {
        "list_project_tables": "datasets",
        "retain_dataset": "dataset_to_project",
        "preview_dataset": "dataset_preview",
        "run_operator": "prepare_table_analysis",
        "vizier_query": "query_vizier",
    },
    "library": {
        "translation_profile": "translation_read",
        "save_translation_profile": "translation_update",
        "translation_csv": "translation_read",
        "edition": "edition",
        "editions": "public_library",
        "correct": "classify",
        "files": "literature_detail",
        "get_file": "read_literature",
        "link": "collect",
        "move_to_project": "edition_to_project",
        "mine": "submissions",
        "link_private_pdf": "literature_to_project",
        "fetch_private_pdf": "fetch_pdf",
    },
    "literature": {
        "list_items": "personal_library",
        "add_items": "save_literature",
        "get_item": "literature_detail",
        "get_item_knowledge_links": "literature_detail",
        "update_item": "literature_edit",
        "fetch_fulltext": "fetch_pdf",
        "get_item_relations": "explore_ads_citations",
    },
    "catalogs": {
        **dict.fromkeys(
            (
                "advanced_sql catalog catalog_index get_catalog_task list_catalog_tasks "
                "list_catalogs "
                "list_catalog_resources match match_multi position_match preview "
                "preview_match preview_match_multi "
                "preview_position_match preview_region "
                "preview_sql query regional_search run_catalog_plot_data"
            ).split(),
            "query_database_catalogs",
        ),
        "create_group": "catalog_group",
        "rename_group": "catalog_group",
        "copy": "catalog_copy",
        "reorder_catalog": "catalog_reorder",
        "publish_from_project_table": "catalog_publish",
    },
    "administration": {"create_group": "catalog_group"},
    "domains": {"list_domains": "get_database_overview"},
    "images": dict.fromkeys(("search", "detail", "cutout"), "query_image_library"),
    "conversations": {
        "create": "conversation_create",
        "rename": "conversation_rename",
        "archive": "conversation_archive",
        "unarchive": "conversation_archive",
        "list_conversations": "conversations_list",
        "list_archived_conversations": "conversations_list",
        "detail": "conversation_turns",
    },
    "projects": {
        "create": "project_create",
        "update": "project_rename",
        "list_projects": "projects_list",
        "list_archived_projects": "projects_list",
        "detail": "project_detail",
        "memberships": "conversations_list",
        "move_preview": "move_preview",
        "archive_project": "project_archive",
        "unarchive_project": "project_archive",
        "change_project_images": "project_image_change",
        "list_project_images": "project_images",
        "list_snapshots": "snapshots",
        "save_snapshot": "snapshot_save",
        "rename_snapshot": "snapshot_rename",
        "list_experiments": "experiments",
        "list_reruns": "reruns",
    },
    "knowledge": {"documents": "documents"},
    "papers": {
        "list_papers": "list_collaborative_papers",
        "get_paper_detail": "inspect_collaborative_paper",
        "create_paper_from_template": "paper_create",
        "list_comments": "paper_activity",
        "list_versions": "paper_activity",
        "list_compiles": "paper_activity",
        "create_version": "paper_version",
        "add_comment_reply": "paper_reply",
        "resolve_comment": "paper_resolve",
        "trigger_compile": "paper_compile",
        "apply_paper_handoff": "prepare_paper_handoff",
    },
    "runs": {
        "list_runs": "tasks",
        "get_run": "task_detail",
        "control_run": "task_control",
        "list_run_artifacts": "artifacts",
        "get_run_artifact_content": "artifact_read",
    },
    "schedules": {
        "list_project_schedules": "schedule_list",
        "pause_project_schedule": "schedule_pause",
        "resume_project_schedule": "schedule_resume",
        "preview_project_schedule": "propose_research_schedule",
    },
    "skills": {
        "list_skills": "skill_list",
        "update_skill_preferences": "skill_update",
        "list_user_tools": "load",
    },
    "feedback": {"list_feedback": "feedback_list"},
    "memory": {
        "read_memory_preferences": "memory_read",
        "update_memory_preferences": "memory_update",
        "read_memory_summary": "memory_summary",
        "create_memory": "remember",
    },
    "local-titles": {"status": "title_settings", "preferences": "title_update"},
    "models": {"catalog": "model_list"},
    "model providers": {"user_default_model": "default_model", "user_providers": "model_list"},
    "preferences": {
        "load_defaults": "preference_read",
        "patch_defaults": "preference",
        "read_alerts": "alerts",
        "save_alerts": "alerts_update",
    },
}


def coverage(tag, key, method):
    if tag == "workspace":
        op = key.removeprefix("project_").removeprefix("conversation_")
        if op == "workspace_copy_to_project":
            return "system_workspace_copy"
        return {
            "workspace_tree": "workspace_list_files",
            "workspace_search": "workspace_search_files",
            "workspace_get_file": "workspace_read_file",
            "workspace_write_file": "workspace_edit_file",
            "workspace_patch_file": "workspace_apply_patch",
            "workspace_diff_file": "workspace_file_diff",
            "workspace_restore_file": "workspace_restore_version",
        }.get(op, "页面")
    if tag == "sandbox" and not key.endswith("_runs"):
        return "sandbox_capabilities" if key == "sandbox_capabilities" else "sandbox_execute"
    op = COVERAGE.get(tag, {}).get(key)
    if op:
        return "system_" + op if "system_" + op in REGISTRY or op == "load" else op
    if tag == "projects" and key in ("assign", "unassign"):
        return "服务禁止迁移"
    if (
        tag in {"identity", "administration", "model providers", "account", "setup"}
        or method == "DELETE"
        or key
        in {
            "confirm",
            "decision",
            "maintain",
            "set_policy",
            "invite_member",
            "update_member",
            "review",
            "publish",
            "restore_version",
        }
        or "zotero" in key
    ):
        return "受控"
    if tag in {"chat", "runs", "health", "attachments"} or key in {
        "submit_stream",
        "submit",
        "stop_stream",
        "read_turn",
        "read_turn_trace",
        "bundle",
        "generate",
    }:
        return "运行协议"
    return "页面"


def matrix():
    routes = defaultdict(list)
    for path, methods in app.openapi()["paths"].items():
        for method, op in methods.items():
            if "operationId" in op:
                tag = op.get("tags", ["-"])[0]
                name = op["operationId"].split("_api_")[0]
                routes[tag].append((method.upper(), path, name))
    entries = catalog(True).entries
    names = set(catalog(True).tool_ids)
    for operations in COVERAGE.values():
        for op in operations.values():
            assert op in names or "system_" + op in names, op
    print("# 系统能力注册与接口核对表\n")
    print(
        "由 `python scripts/audit_agent_capabilities.py` 生成。"
        "覆盖范围与限制见[能力说明](AGENT_CAPABILITIES.md)。\n"
    )
    print(
        f"全部模块启用时共 {len(entries)} 个内置工具，含 {len(REGISTRY)} 个系统操作。"
        f"普通账号最多 {len(catalog(False).entries)} 个。"
        f"已挂载 OpenAPI 共 {sum(map(len, routes.values()))} 项 HTTP 操作。\n"
    )
    print("## 模型按需加载别名\n")
    print("下面的轻量分组引用现有工具，不新增工具或权限；上层完整组保持可用。\n")
    print("| 轻量分组 | 可见工具（不含基础工具） |")
    print("|---|---|")
    for group in sorted(NARROW_GROUPS):
        tools = sorted(e.tool_id for e in entries if in_groups(e, [group]))
        print(f"| {group} | " + "、".join(f"`{name}`" for name in tools) + " |")
    print("\n## 内置工具\n")
    print("| 组 | 工具 | 用途 | 输入 | 返回 | 范围 | 副作用 |")
    print("|---|---|---|---|---|---|---|")
    for entry in sorted(entries, key=lambda e: (group_for(e) or "", e.tool_id)):
        scope, risk, result = describe(entry)
        print(
            f"| {group_for(entry) or '基础'} | `{entry.tool_id}` | {entry.title} | "
            f"`{entry.input_model.__name__}` | {result} | {scope} | {risk} |"
        )
    print("\n## HTTP 操作\n")
    print(
        "标识按功能对应，可能只覆盖部分参数或返回字段。受控表示保留在专门交互或权限边界内。"
        "页面表示无独立 Agent 入口。运行协议由客户端和服务负责。\n"
    )
    route_groups = sorted(routes.items())
    for index, (tag, rows) in enumerate(route_groups):
        print(f"### {tag}\n")
        print("| 方法 | 路径 | 处理函数 | 对应能力或边界 |")
        print("|---|---|---|---|")
        for method, path, name in sorted(rows, key=lambda r: (r[1], r[0])):
            key = name.removeprefix("account_")
            result = coverage(tag, key, method)
            print(f"| {method} | `{path}` | {name} | {result} |")
        if index + 1 < len(route_groups):
            print()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--definitions", action="store_true")
    if parser.parse_args().definitions:
        print(json.dumps(definitions(), ensure_ascii=False))
    else:
        matrix()
