"""Read papers, trace edits and prepare Query Workbench handoff cards."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from astroagent.errors import ServiceError
from astroagent.paper_ai import build_figure_environment, default_plot_figure_path
from astroagent.paper_schemas import (
    InspectCollaborativePaperQuery,
    ListCollaborativePapersQuery,
    PaperWorkbenchCard,
    PreparePaperHandoffQuery,
)
from astroagent.paper_store import PaperStore


class PaperAgent:
    """Account-scoped bridge letting the Query Workbench agent collaborate with Paper Studio."""

    def __init__(self, store: PaperStore, user: dict[str, Any]):
        self.store = store
        self.user = {
            key: user.get(key)
            for key in ("id", "generation", "admin", "email", "username", "namespace")
        }

    def _resolve_paper_id(self, paper_id: str | None, title_query: str = "") -> UUID:
        if paper_id and paper_id.strip():
            try:
                return UUID(paper_id.strip())
            except ValueError as exc:
                raise ServiceError(422, "invalid_paper_id", "论文编号 UUID 格式无效。") from exc
        listing = self.store.list_papers(self.user, scope="all")
        if not listing.papers:
            raise ServiceError(404, "paper_not_found", "当前账号下尚无协作论文，可先创建新论文。")
        q = (title_query or "").strip().lower()
        if q:
            matches = [
                p
                for p in listing.papers
                if q in p.title.lower() or q in p.main_file.lower() or q in p.description.lower()
            ]
            if len(matches) == 1:
                return matches[0].id
            if len(matches) > 1:
                names = "、".join(f"《{m.title}》({m.id})" for m in matches[:5])
                raise ServiceError(
                    409,
                    "ambiguous_paper_title",
                    f"匹配到多篇论文，请指定明确 paper_id：{names}",
                )
            raise ServiceError(
                404,
                "paper_not_found",
                f"未找到标题包含「{title_query}」的协作论文。",
            )
        if len(listing.papers) == 1:
            return listing.papers[0].id
        names = "、".join(f"《{p.title}》({p.id})" for p in listing.papers[:6])
        raise ServiceError(
            422,
            "paper_id_required",
            f"当前有多篇协作论文，请先指定目标论文：{names}",
        )

    def run(
        self,
        name: str,
        arguments: Any,
        cards: list[PaperWorkbenchCard],
    ) -> tuple[dict[str, Any], None]:
        if name == "list_collaborative_papers":
            args = (
                arguments
                if isinstance(arguments, ListCollaborativePapersQuery)
                else ListCollaborativePapersQuery.model_validate(arguments)
            )
            listing = self.store.list_papers(self.user, scope=args.scope)
            q = args.search.strip().lower()
            papers = listing.papers
            if q:
                papers = [
                    p
                    for p in papers
                    if q in p.title.lower()
                    or q in p.main_file.lower()
                    or q in p.owner_name.lower()
                    or q in p.description.lower()
                ]
            return {
                "status": "ok",
                "count": len(papers),
                "pending_invitations": len(listing.pending_invitations),
                "papers": [
                    {
                        "paper_id": str(p.id),
                        "title": p.title,
                        "description": p.description[:160],
                        "main_file": p.main_file,
                        "role": p.role,
                        "owner_name": p.owner_name,
                        "current_version_number": p.current_version_number,
                        "last_successful_version_number": p.last_successful_version_number,
                        "member_count": p.member_count,
                        "open_comment_count": p.open_comment_count,
                        "updated_at": p.updated_at.isoformat(),
                    }
                    for p in papers[:25]
                ],
            }, None

        if name == "inspect_collaborative_paper":
            args = (
                arguments
                if isinstance(arguments, InspectCollaborativePaperQuery)
                else InspectCollaborativePaperQuery.model_validate(arguments)
            )
            pid = self._resolve_paper_id(args.paper_id, args.title_query)
            detail = self.store.get_paper_detail(pid, self.user)

            if args.focus == "file":
                target = args.file_path.strip() or detail.paper.main_file
                fc = self.store.get_file_by_path(pid, target, self.user)
                if fc.kind != "text":
                    return {
                        "status": "binary_file",
                        "paper_id": str(pid),
                        "paper_title": detail.paper.title,
                        "file_path": fc.path,
                        "mime_type": fc.mime_type,
                        "size_bytes": fc.size_bytes,
                    }, None
                lines = (fc.text_content or "").splitlines()
                total = len(lines)
                start = max(1, args.start_line)
                stop = min(total, args.end_line or (start + 219))
                stop = min(stop, start + 299)
                numbered = "\n".join(
                    f"{ln:>4d} | {lines[ln - 1]}"
                    for ln in range(start, max(start, stop + 1))
                    if 1 <= ln <= total
                )
                return {
                    "status": "ok",
                    "paper_id": str(pid),
                    "paper_title": detail.paper.title,
                    "role": detail.paper.role,
                    "file_path": fc.path,
                    "total_lines": total,
                    "start_line": start,
                    "end_line": stop,
                    "truncated": stop < total,
                    "content": numbered[:24_000],
                }, None

            if args.focus == "activity":
                activity = self.store.get_paper_activity(pid, self.user, limit=35)
                if args.from_version is not None or args.to_version is not None:
                    diff = self.store.diff_versions_by_number(
                        pid,
                        self.user,
                        from_version_number=args.from_version,
                        to_version_number=args.to_version,
                    )
                    dumped = diff.model_dump(mode="json")
                    for item in dumped.get("files", []):
                        if (
                            isinstance(item.get("unified_diff"), str)
                            and len(item["unified_diff"]) > 5000
                        ):
                            item["unified_diff"] = (
                                item["unified_diff"][:5000] + "\n... (diff truncated)"
                            )
                    activity["diff"] = dumped
                return {"status": "ok", **activity}, None

            if args.focus == "audit":
                report = self.store.audit_paper_manuscript(pid, self.user)
                return {
                    "status": "ok",
                    "paper_id": str(pid),
                    "paper_title": detail.paper.title,
                    "main_file": detail.paper.main_file,
                    **report,
                }, None

            # Overview combines metadata, manuscript structure, compile status and source.
            audit = self.store.audit_paper_manuscript(pid, self.user)
            main_excerpt = ""
            try:
                fc = self.store.get_file_by_path(pid, detail.paper.main_file, self.user)
                main_lines = (fc.text_content or "").splitlines()[:90]
                main_excerpt = "\n".join(
                    f"{i:>4d} | {ln}" for i, ln in enumerate(main_lines, start=1)
                )[:6000]
            except Exception:
                pass
            latest_compile = None
            if detail.latest_compile is not None:
                lc = detail.latest_compile
                latest_compile = {
                    "version_number": lc.version_number,
                    "status": lc.status,
                    "error_count": sum(1 for d in lc.diagnostics if d.severity == "error"),
                    "warning_count": sum(1 for d in lc.diagnostics if d.severity == "warning"),
                    "triggered_by_name": lc.triggered_by_name,
                }
            return {
                "status": "ok",
                "paper_id": str(pid),
                "title": detail.paper.title,
                "description": detail.paper.description,
                "role": detail.paper.role,
                "main_file": detail.paper.main_file,
                "current_version_number": detail.paper.current_version_number,
                "open_comment_count": detail.paper.open_comment_count,
                "members": [{"username": m.username, "role": m.role} for m in detail.members],
                "files": [
                    {
                        "path": f.path,
                        "kind": f.kind,
                        "is_main": f.is_main,
                        "size_bytes": f.size_bytes,
                    }
                    for f in detail.files[:40]
                ],
                "outline": audit["outline"][:30],
                "manuscript_stats": audit["summary"],
                "latest_compile": latest_compile,
                "main_file_head": main_excerpt,
            }, None

        if name == "prepare_paper_handoff":
            args = (
                arguments
                if isinstance(arguments, PreparePaperHandoffQuery)
                else PreparePaperHandoffQuery.model_validate(arguments)
            )
            resolved_pid: str | None = None
            resolved_title: str | None = args.paper_title
            resolved_target = args.target_file.strip() or "main.tex"

            if args.action != "create_paper_from_research":
                if args.paper_id or args.paper_title:
                    try:
                        pid = self._resolve_paper_id(args.paper_id, args.paper_title or "")
                        detail = self.store.get_paper_detail(pid, self.user)
                        resolved_pid = str(pid)
                        resolved_title = detail.paper.title
                        if args.action == "sync_bibtex":
                            bib_f = next(
                                (f for f in detail.files if f.path.lower().endswith(".bib")), None
                            )
                            if (
                                resolved_target == "main.tex"
                                or not resolved_target.lower().endswith(".bib")
                            ):
                                resolved_target = bib_f.path if bib_f else "references.bib"
                        elif resolved_target == "main.tex":
                            resolved_target = detail.paper.main_file
                    except ServiceError:
                        # Let user choose target paper right inside the interactive card
                        resolved_pid = None
                else:
                    listing = self.store.list_papers(self.user, scope="all")
                    if len(listing.papers) == 1:
                        only = listing.papers[0]
                        resolved_pid = str(only.id)
                        resolved_title = only.title
                        if args.action == "sync_bibtex":
                            resolved_target = "references.bib"
                        elif resolved_target == "main.tex":
                            resolved_target = only.main_file

            latex_snippet = args.latex_snippet
            fig_path = args.figure_target_path.strip()
            if args.action == "attach_plot_figure":
                if not fig_path and args.plot_run_id:
                    fig_path = default_plot_figure_path(args.plot_run_id, args.plot_file_name)
                if fig_path and not latex_snippet.strip():
                    latex_snippet = build_figure_environment(
                        fig_path, caption=args.figure_caption, label=args.figure_label
                    )

            card = PaperWorkbenchCard(
                action=args.action,
                title=args.title,
                summary=args.summary,
                paper_id=resolved_pid,
                paper_title=resolved_title,
                target_file=resolved_target,
                bibtex_entries=args.bibtex_entries,
                latex_snippet=latex_snippet,
                insert_mode=args.insert_mode,
                quote_text=args.quote_text,
                comment_body=args.comment_body,
                comment_kind=args.comment_kind,
                plot_project_id=args.plot_project_id,
                plot_run_id=args.plot_run_id,
                plot_file_name=args.plot_file_name,
                figure_target_path=fig_path,
                figure_caption=args.figure_caption,
                figure_label=args.figure_label,
                template_key=args.template_key,
                new_paper_title=args.new_paper_title,
                new_paper_description=args.new_paper_description,
                source_notes=list(args.source_notes),
            )
            cards.append(card)
            return {
                "status": "proposed",
                "action": card.action,
                "paper_id": card.paper_id,
                "paper_title": card.paper_title,
                "target_file": card.target_file,
                "message": (
                    "论文协作联动确认卡片已生成并展示在对话中。"
                    "请提示用户在卡片中核对目标论文、文件名及内容后点击一键同步，不要宣称已经写入论文。"
                ),
            }, None

        raise ServiceError(400, "unknown_paper_tool", f"未知论文协作工具：{name}")
