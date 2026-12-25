"""Compile a read-only SQL subset over authorized catalog versions."""

import re
from decimal import Decimal
from typing import Literal

from psycopg import Error, sql
from psycopg.rows import tuple_row

from astroagent.catalog_service import _expression, require_permission
from astroagent.errors import ServiceError
from astroagent.table_io import ParsedTable
from astroagent.table_schemas import TableColumnMeta

MAX_QUERY_ROWS = 250_000
SAFE_NODES = set(
    """
    Select Union With CTE Subquery From Table TableAlias Identifier Column Star Alias
    Where Group Having Order Ordered Limit Offset Distinct Join And Or Not Paren
    EQ NEQ LT LTE GT GTE Add Sub Mul Div Mod Neg Is Null Boolean Between In Like ILike
    Literal Tuple Count Sum Avg Min Max Abs Round Sqrt Pow Lower Upper Coalesce Nullif
    Anonymous
""".split()
)


def _invalid(message="仅支持查询已发布星表的只读 SELECT 语句。"):
    return ServiceError(422, "catalog_sql_invalid", message)


def _distance(node, exp, parse_one):
    points = node.expressions
    if len(points) != 2 or any(
        not isinstance(point, exp.Anonymous) or point.name.upper() != "POINT" for point in points
    ):
        raise _invalid("DISTANCE 需要两个 POINT(赤经, 赤纬) 参数。")
    coords = []
    for point in points:
        args = point.expressions
        if len(args) == 3 and isinstance(args[0], exp.Literal) and args[0].this.upper() == "ICRS":
            args = args[1:]
        if len(args) != 2 or any(
            not isinstance(arg, (exp.Column, exp.Literal, exp.Neg)) for arg in args
        ):
            raise _invalid("POINT 需使用 ICRS 坐标字段或数值。")
        coords.extend(f"RADIANS({arg.sql(dialect='postgres')})" for arg in args)
    ra1, dec1, ra2, dec2 = coords
    product = f"SIN({dec1})*SIN({dec2})+COS({dec1})*COS({dec2})*COS({ra1}-{ra2})"
    return parse_one(f"DEGREES(ACOS(LEAST(1.0,GREATEST(-1.0,{product}))))", read="postgres")


def _is_count_summary(query, exp):
    if not isinstance(query, exp.Select) or len(query.expressions) != 1:
        return False
    value = query.expressions[0]
    if isinstance(value, exp.Alias):
        value = value.this
    return (
        isinstance(value, exp.Count)
        and isinstance(value.this, exp.Star)
        and not any(query.args.get(key) for key in ("joins", "group", "having", "with_"))
        and sum(1 for _ in query.find_all(exp.Select)) == 1
        and sum(1 for _ in query.find_all(exp.Table)) == 1
    )


def execute_advanced(
    db,
    store,
    user,
    statement,
    *,
    offset=0,
    limit=50,
    preview=False,
    export=False,
    model: Literal["summary", "result"] | None = None,
):
    from sqlglot import exp, parse, parse_one
    from sqlglot.errors import ParseError
    from sqlglot.optimizer.scope import Scope, traverse_scope

    top = re.match(r"^\s*SELECT\s+TOP\s+(\d+)\s+", statement, re.I)
    if top:
        statement = "SELECT " + statement[top.end() :]
    try:
        queries = parse(statement, read="postgres")
    except ParseError as exc:
        raise _invalid("SQL / ADQL 语句无法解析。") from exc
    if len(queries) != 1 or not isinstance(queries[0], (exp.Select, exp.Union)):
        raise _invalid()
    query = queries[0]
    if preview and query.args.get("offset") and query.args["offset"].expression.sql() != "0":
        raise _invalid("预览只支持从首行开始。")
    nodes = list(query.walk())
    if len(nodes) > 550 or any(type(node).__name__ not in SAFE_NODES for node in nodes):
        raise _invalid()
    if any(with_.args.get("recursive") for with_ in query.find_all(exp.With)):
        raise _invalid("暂不支持递归 WITH 查询。")
    if top:
        if query.args.get("limit"):
            raise _invalid("TOP 与 LIMIT 只能选择一种。")
        query.limit(min(int(top[1]), MAX_QUERY_ROWS), copy=False)
    for ident in query.find_all(exp.Identifier):
        if ident.this.casefold().startswith("__siderfolio_"):
            raise _invalid()
    for func in list(query.find_all(exp.Anonymous)):
        if func.name.upper() == "DISTANCE":
            func.replace(_distance(func, exp, parse_one))
        elif func.name.upper() != "POINT" or not isinstance(func.parent, exp.Anonymous):
            raise _invalid("该函数不在共享星表的只读查询范围内。")

    ctes = {}
    refs = []
    permission = None
    if export:
        permission = "allow_download"
    elif model:
        permission = "allow_model_summary"
        if model == "result" and not _is_count_summary(query, exp):
            permission = "allow_model_rows"
    for scope in traverse_scope(query):
        for table, source in scope.selected_sources.values():
            if isinstance(source, Scope):
                continue
            if not isinstance(table, exp.Table) or not isinstance(table.this, exp.Identifier):
                raise _invalid()
            key = table.name.lower()
            if table.catalog or table.db.lower() not in {"", "cat"}:
                raise _invalid()
            if key not in ctes:
                rows = db.execute(
                    "SELECT id FROM astronomy_catalog.datasets WHERE key=%s AND NOT archived "
                    "AND asset_type='catalog' AND latest_version>0 ORDER BY id LIMIT 2",
                    (key,),
                ).fetchall()
                if len(rows) != 1:
                    raise _invalid(f"星表 {key} 不存在，或存在同名星表。")
                detail = store.detail(db, user, rows[0]["id"])
                if permission:
                    require_permission([detail], permission)
                internal = f"__siderfolio_source_{len(ctes)}"
                projections = [
                    sql.SQL("{} AS {}").format(
                        _expression(index, column), sql.Identifier(column.name)
                    )
                    for index, column in enumerate(detail.data.columns)
                ]
                ctes[key] = (
                    internal,
                    sql.SQL(
                        "{} AS (SELECT {} FROM astronomy_catalog.rows "
                        "WHERE dataset_id={} AND version={})"
                    ).format(
                        sql.Identifier(internal),
                        sql.SQL(",").join(projections),
                        sql.Literal(detail.entry.id),
                        sql.Literal(detail.data.version),
                    ),
                )
                refs.append({"catalog_id": str(detail.entry.id), "version": detail.data.version})
            if not table.alias:
                table.set("alias", exp.TableAlias(this=table.this.copy()))
            table.set("this", exp.to_identifier(ctes[key][0]))
            table.set("db", None)
    for column in query.find_all(exp.Column):
        if column.catalog or (column.db and column.db.lower() != "cat"):
            raise _invalid()
        column.set("db", None)
    if not ctes:
        raise _invalid("请选择至少一张已发布星表。")
    prefix = sql.SQL("WITH {} ").format(sql.SQL(",").join(value[1] for value in ctes.values()))
    compiled = prefix + sql.SQL(
        "SELECT * FROM ({}) AS __siderfolio_query LIMIT {} OFFSET {}"
    ).format(
        sql.SQL(query.sql(dialect="postgres", comments=False)),
        sql.Literal(limit + 1),
        sql.Literal(offset),
    )
    try:
        with db.transaction(), db.cursor(row_factory=tuple_row) as cursor:
            db.execute("SET LOCAL search_path TO pg_catalog")
            cursor.execute(compiled)
            names = [item.name for item in cursor.description]
            rows = cursor.fetchall()
    except Error as exc:
        raise _invalid("查询未完成，请核对星表字段、数据类型和查询范围。") from exc
    output_names = []
    for name in names:
        distinct = name
        index = 2
        while distinct in output_names:
            distinct = f"{name}_{index}"
            index += 1
        output_names.append(distinct)
    selected = [[None if value is None else str(value) for value in row] for row in rows[:limit]]
    columns = []
    for index, name in enumerate(output_names):
        values = [row[index] for row in rows[:limit] if row[index] is not None]
        kind = (
            "number"
            if values
            and all(
                isinstance(value, (int, float, Decimal)) and not isinstance(value, bool)
                for value in values
            )
            else "text"
        )
        columns.append(TableColumnMeta(name=name, kind=kind))
    table = ParsedTable(columns, selected, "csv", None, None)
    if preview:
        return table, len(rows) > limit, refs, bool(query.args.get("order"))
    return table, len(rows) > limit, refs
