"""Parse a read-only SQL/ADQL subset into the same query as the form."""

import re

from pydantic import ValidationError

from astroagent.catalog_schemas import CatalogQuery, CatalogVersion
from astroagent.errors import ServiceError

TOKEN = re.compile(
    r"""\s+|"(?:[^"]|"")*"|'(?:[^']|'')*'|"""
    r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?|"
    r"[a-zA-Z_][a-zA-Z_0-9]*|<=|>=|<>|!=|[=<>*,();.]"
)
IDENTIFIER = re.compile(r"[a-zA-Z_][a-zA-Z_0-9]*\Z")


def _invalid():
    return ServiceError(422, "catalog_statement_invalid", "查询语法不受支持，请检查只读查询说明。")


class _Statement:
    def __init__(self, text):
        self.tokens = []
        position = 0
        for match in TOKEN.finditer(text):
            if match.start() != position:
                raise _invalid()
            position = match.end()
            if not match[0].isspace():
                self.tokens.append(match[0])
        if position != len(text) or len(self.tokens) > 320:
            raise _invalid()
        self.index = 0

    def peek(self):
        return self.tokens[self.index] if self.index < len(self.tokens) else ""

    def take(self):
        value = self.peek()
        if not value:
            raise _invalid()
        self.index += 1
        return value

    def accept(self, value):
        if self.peek().upper() != value:
            return False
        self.index += 1
        return True

    def expect(self, value):
        if not self.accept(value):
            raise _invalid()

    def identifier(self):
        value = self.take()
        if value.startswith('"'):
            return value[1:-1].replace('""', '"')
        if IDENTIFIER.fullmatch(value):
            return value
        raise _invalid()

    def literal(self):
        value = self.take()
        if value.startswith("'"):
            return value[1:-1].replace("''", "'")
        if value.upper() in {"TRUE", "FALSE"}:
            return value.upper() == "TRUE"
        if value[0] in "+-.0123456789":
            return value
        raise _invalid()

    def cone(self, data):
        self.expect("1")
        self.expect("=")
        self.expect("CONTAINS")
        self.expect("(")
        self.expect("POINT")
        self.expect("(")
        if self.accept("'ICRS'"):
            self.expect(",")
        longitude = self.identifier()
        self.expect(",")
        latitude = self.identifier()
        self.expect(")")
        self.expect(",")
        self.expect("CIRCLE")
        self.expect("(")
        if self.accept("'ICRS'"):
            self.expect(",")
        ra = self.literal()
        self.expect(",")
        dec = self.literal()
        self.expect(",")
        radius = self.literal()
        self.expect(")")
        self.expect(")")
        coords = data.coordinates
        if (
            not coords
            or coords.frame != "icrs"
            or (longitude, latitude)
            != (
                coords.longitude,
                coords.latitude,
            )
            or any(isinstance(value, bool) for value in (ra, dec, radius))
        ):
            raise ServiceError(
                422, "catalog_coordinates_invalid", "请使用该版本登记的 ICRS 坐标列。"
            )
        return {"ra_deg": ra, "dec_deg": dec, "radius_deg": radius}


def parse_catalog_statement(text: str, key: str, data: CatalogVersion, offset: int) -> CatalogQuery:
    statement = _Statement(text)
    statement.expect("SELECT")
    top = statement.take() if statement.accept("TOP") else None
    columns = None
    if not statement.accept("*"):
        columns = [statement.identifier()]
        while statement.accept(","):
            columns.append(statement.identifier())
    statement.expect("FROM")
    table = statement.identifier().lower()
    if table == "cat" and statement.accept("."):
        table = statement.identifier().lower()
    if table != key:
        raise ServiceError(422, "catalog_table_mismatch", "FROM 必须使用当前星表的查询名称。")
    cone = None
    conditions = []
    if statement.accept("WHERE"):
        while True:
            if statement.peek() == "1" and cone is None:
                cone = statement.cone(data)
            else:
                column = statement.identifier()
                value_max = None
                if statement.accept("IS"):
                    operator = "is_not_null" if statement.accept("NOT") else "is_null"
                    statement.expect("NULL")
                    value = None
                elif statement.accept("BETWEEN"):
                    operator = "between"
                    value = statement.literal()
                    statement.expect("AND")
                    value_max = statement.literal()
                else:
                    operator = statement.take()
                    operator = "!=" if operator == "<>" else operator
                    value = statement.literal()
                conditions.append(
                    {"column": column, "operator": operator, "value": value, "value_max": value_max}
                )
            if not statement.accept("AND"):
                break
    order_by, descending = None, False
    if statement.accept("ORDER"):
        statement.expect("BY")
        order_by = statement.identifier()
        descending = statement.accept("DESC")
        if not descending:
            statement.accept("ASC")
    limit = statement.take() if statement.accept("LIMIT") else None
    statement.accept(";")
    if statement.peek() or (top and limit):
        raise _invalid()
    if (row_limit := top or limit or "20000").isascii() and row_limit.isdecimal():
        try:
            return CatalogQuery.model_validate(
                {
                    "columns": columns,
                    "conditions": conditions,
                    "cone": cone,
                    "order_by": order_by,
                    "descending": descending,
                    "row_limit": row_limit,
                    "offset": offset,
                }
            )
        except ValidationError as exc:
            raise _invalid() from exc
    raise _invalid()
