"""Resolve authorized catalog references and prepare interactive workbench cards."""

import re

from astroagent.catalog_advanced import execute_advanced
from astroagent.catalog_analysis import catalog_plot
from astroagent.catalog_remote import lookup_category
from astroagent.catalog_schemas import (
    CatalogLocator,
    CatalogMatchRequest,
    CatalogMatchSide,
    CatalogQuery,
    CatalogQueryInput,
    CatalogRegionSearch,
    CatalogWorkbenchCard,
)
from astroagent.catalog_service import read_selection, resolve_query
from astroagent.database_agent import DatabaseAgent, catalog_counts
from astroagent.database_schemas import DATABASE_TOOL_NAMES
from astroagent.errors import ServiceError


class CatalogAgent:
    def __init__(self, store, user, *, tasks=None):
        self.store = store
        self.user = {key: user.get(key) for key in ("id", "generation", "admin")}
        self.tasks = tasks

    def run(self, name, arguments, cards):
        if name in DATABASE_TOOL_NAMES:
            reader = DatabaseAgent(self.store, self.user, self.tasks)
            if name == "get_database_overview":
                return reader.overview(arguments)
            if name == "query_image_library":
                return reader.images(arguments)
            return reader.catalogs(arguments)

        if name == "find_shared_catalogs":
            with self.store.access(self.user, "agent_directory") as db:
                directory = self.store.list(
                    db,
                    self.user,
                    arguments.search,
                    1,
                    band=arguments.band or None,
                    model_only=True,
                )
                shown = directory.items[:20]
                counts = catalog_counts(db, shown)
                column_map: dict = {}
                if shown:
                    pairs = [(item.id, item.latest_version) for item in shown]
                    rows = db.execute(
                        "SELECT v.dataset_id, v.metadata->'columns' AS cols "
                        "FROM astronomy_catalog.versions v "
                        "WHERE (v.dataset_id, v.version) IN ("
                        + ",".join("(%s,%s)" for _ in pairs)
                        + ")",
                        [val for pair in pairs for val in pair],
                    ).fetchall()
                    for row in rows:
                        column_map[row["dataset_id"]] = [
                            str(col.get("name"))
                            for col in (row["cols"] or ())
                            if isinstance(col, dict) and col.get("name")
                        ]
            return {
                "status": "ready",
                "total_items": directory.total_items,
                "directory_url": "/catalogs",
                "catalogs": [
                    {
                        "catalog_id": str(item.id),
                        "version": item.latest_version,
                        "allow_model_rows": item.policy.allow_model_rows,
                        "path": f"/catalogs/{item.id}",
                        "name": item.name,
                        "key": item.key,
                        "group_name": item.group_name,
                        "description": item.description[:160],
                        "asset_type": item.asset_type,
                        "band": item.band,
                        "facility": item.facility,
                        "target_name": item.target_name,
                        "icrs_ra": item.icrs_ra,
                        "icrs_dec": item.icrs_dec,
                        "radius_deg": item.radius_deg,
                        "row_count": counts.get((item.id, item.latest_version)),
                        "columns": column_map.get(item.id, []),
                    }
                    for item in shown
                ],
                "message": (
                    "请用文字概括匹配的星表，完整目录可在天文数据库页面查看。"
                    if directory.items
                    else (
                        "当前检索条件未匹配到星表。"
                        "可改用单个英文或中文关键词，或清空 search 查看完整目录。"
                    )
                ),
            }, None

        with self.store.access(self.user, "agent_prepare") as db:
            card = CatalogWorkbenchCard.model_validate(arguments.model_dump())
            if card.action == "directory":
                return {
                    "status": "ready",
                    "directory_url": "/catalogs",
                    "message": "可在天文数据库页面查看完整星表目录，无需在对话中打开操作卡片。",
                }, None
            if card.action == "import" and card.remote_imports:
                self.store.require_admin(db, self.user)
                for item in card.remote_imports:
                    lookup_category(db, item.category)
            if not card.reference and card.search and card.action in {"query", "manage", "import"}:
                card.reference = self.resolve_name(db, card.search)
            if card.targets and card.action in {"match", "region"}:
                self.resolve_comparison(db, card)
            summary = None
            if card.action == "query":
                if card.reference:
                    ref = card.reference
                    detail = self.store.detail(db, self.user, ref.catalog_id, ref.version)
                    if detail.entry.policy.allow_model_summary:
                        if detail.entry.asset_type == "catalog":
                            input_query = (
                                CatalogQueryInput(statement=card.statement)
                                if card.statement
                                else (CatalogQueryInput(query=card.query or CatalogQuery()))
                            )
                            try:
                                query = resolve_query(detail, input_query)
                            except ServiceError as exc:
                                if not card.statement or exc.error.code not in {
                                    "catalog_statement_invalid",
                                    "catalog_table_mismatch",
                                }:
                                    raise
                                table, more, refs = execute_advanced(
                                    db,
                                    self.store,
                                    self.user,
                                    card.statement,
                                    limit=10,
                                    model="summary",
                                )
                                if detail.entry.policy.allow_model_rows:
                                    for source in refs:
                                        upstream = self.store.detail(
                                            db, self.user, source["catalog_id"], source["version"]
                                        )
                                        if not upstream.entry.policy.allow_model_rows:
                                            break
                                    else:
                                        summary = {
                                            "columns": [column.name for column in table.columns],
                                            "sample_rows": self.sample_rows(table.rows),
                                            "truncated": more,
                                            "sources": refs,
                                        }
                                if summary is None:
                                    summary = {
                                        "columns": [column.name for column in table.columns],
                                        "sources": refs,
                                    }
                                self.add_card(cards, card)
                                return {"status": "ready", "summary": summary}, card.reference
                            can_read_rows = detail.entry.policy.allow_model_rows
                            stats = read_selection(
                                db,
                                detail,
                                query.model_copy(
                                    update={
                                        "offset": query.offset
                                        if can_read_rows
                                        else query.row_limit,
                                        "page_size": min(query.page_size, 12),
                                    }
                                ),
                            )
                            summary = {
                                "asset_type": "catalog",
                                "source": detail.data.source_table,
                                "rows": stats.total_rows,
                                "truncated": stats.truncated,
                                "version": ref.version,
                                "columns": [
                                    {"name": column.name, "unit": column.unit, "kind": column.kind}
                                    for column in detail.data.columns
                                ],
                            }
                            if can_read_rows:
                                summary["sample_columns"] = [
                                    column.name for column in stats.columns
                                ]
                                summary["sample_rows"] = self.sample_rows(stats.rows)
                            if card.statistics and card.statistics.kind == "stats":
                                selection = query.model_copy(
                                    update={"row_limit": min(20000, query.row_limit)}
                                )
                                payload = card.statistics.model_copy(
                                    update={"selection": selection}
                                )
                                computed = catalog_plot(db, detail, payload)
                                summary["statistics"] = computed.model_dump(
                                    include={"stats", "samples", "total_rows"}
                                )
                        else:
                            summary = {
                                "asset_type": detail.entry.asset_type,
                                "source": detail.data.source_table,
                                "version": ref.version,
                                "band": detail.entry.band,
                                "facility": detail.entry.facility,
                                "target_name": detail.entry.target_name,
                                "spectrum_meta": detail.data.spectrum_meta,
                                "image_meta": detail.data.image_meta,
                            }
                    self.store.audit(
                        db, self.user, ref.catalog_id, ref.version, "agent_query", "ok"
                    )
            elif card.action == "match" and card.match:
                for side in (card.match.left, card.match.right):
                    self.store.detail(db, self.user, side.catalog_id, side.version)
            elif card.action == "region" and card.region:
                for target in card.region.catalogs:
                    self.store.detail(db, self.user, target.catalog_id, target.version)
            elif card.reference:
                detail = self.store.detail(
                    db, self.user, card.reference.catalog_id, card.reference.version
                )
                if not detail.entry.can_manage:
                    raise ServiceError(
                        403, "catalog_action_denied", "仅系统管理员可维护天文数据库。"
                    )
        self.add_card(cards, card)
        if card.action == "query" and not (card.statistics and card.statistics.kind != "stats"):
            message = (
                "请直接根据授权查询结果或统计回答，不要求用户打开对话中的查询表单。"
                if summary is not None
                else "未获得可供模型展示的授权查询结果，请如实说明并提供数据库入口。"
            )
            detail_url = (
                f"/catalogs/{card.reference.catalog_id}?version={card.reference.version}"
                if card.reference
                else "/catalogs"
            )
            return {
                "status": "ready",
                "summary": summary,
                "message": message,
                "detail_url": detail_url,
            }, card.reference
        if card.action in {"manage", "import"}:
            return {
                "status": "ready",
                "summary": summary,
                "directory_url": "/catalogs",
                "message": "此回执未执行导入或维护操作；如需手动操作，请进入天文数据库页面。",
            }, card.reference
        return {
            "status": "ready",
            "summary": summary,
            "message": "科研绘图或区域比较入口已准备好，可直接在浏览器中查看。",
        }, card.reference

    @staticmethod
    def sample_rows(rows):
        return [
            [cell[:160] if cell is not None else None for cell in row[:20]] for row in rows[:12]
        ]

    @staticmethod
    def add_card(cards, card):
        if card not in cards and len(cards) < 4:
            cards.append(card)

    def resolve_name(self, db, name):
        locator = re.fullmatch(r"cat\.([\w-]+)(?:\s+v([1-9]\d{0,9}))?", name.strip(), re.I)
        if locator:
            name = locator[1]
        directory = self.store.list(db, self.user, name, 1)
        exact = [
            item
            for item in directory.items
            if name.casefold() in {item.name.casefold(), item.key.casefold()}
        ]
        if locator:
            exact = [entry for entry in exact if entry.key.casefold() == name.casefold()]
            if len(exact) != 1:
                return None
            version = int(locator[2]) if locator[2] else exact[0].latest_version
            if version > exact[0].latest_version:
                return None
            return CatalogLocator(catalog_id=exact[0].id, version=version)
        candidates = exact or (directory.items if not directory.has_more else [])
        if len(candidates) == 1:
            item = candidates[0]
            return CatalogLocator(catalog_id=item.id, version=item.latest_version)
        return None

    def resolve_comparison(self, db, card):
        references = [self.resolve_name(db, target) for target in card.targets]
        if any(reference is None for reference in references):
            return
        if card.action == "match" and card.match is None and len(references) == 2:
            sides = [
                CatalogMatchSide(
                    catalog_id=ref.catalog_id,
                    version=ref.version,
                    selection=CatalogQuery(cone=card.cone),
                )
                for ref in references
            ]
            card.match = CatalogMatchRequest(
                left=sides[0], right=sides[1], radius_arcsec=card.radius_arcsec
            )
        elif card.action == "region" and card.region is None and card.cone:
            card.region = CatalogRegionSearch(catalogs=references, cone=card.cone)
