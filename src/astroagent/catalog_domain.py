"""领域 schema 映射 v77。

天文的 SQL 文本保持不变（以 astronomy_catalog 书写）。其他领域使用同一套代码时，
通过 MappedAuth 包装连接，在执行前把 schema 名和默认分组名替换为本领域的值。
天文 store 不经过本模块，行为与原来完全一致。
"""

import inspect
import re
import threading
from contextlib import contextmanager
from pathlib import Path

from psycopg import sql

from astroagent.domains import KEY_RE
from astroagent.domains import get as _get_domain

BASE_SCHEMA = "astronomy_catalog"
_RX = re.compile(r"\bastronomy_catalog\b")


class SchemaMap:
    def __init__(self, target: str, names: dict | None = None):
        if not KEY_RE.match(target) or target == BASE_SCHEMA:
            raise ValueError(f"目标 schema 不合法: {target}")
        self.target = target
        self.names = {a: b for a, b in (names or {}).items() if a and b and a != b}

    def text(self, s: str) -> str:
        s = _RX.sub(self.target, s)
        for a, b in self.names.items():
            s = s.replace(f"'{a}'", f"'{b}'")
        return s

    def statement(self, st):
        if isinstance(st, str):
            return self.text(st)
        if isinstance(st, bytes):
            return self.text(st.decode("utf-8")).encode("utf-8")
        if isinstance(st, sql.Composed):
            return sql.Composed([self.statement(x) for x in st._obj])
        if isinstance(st, sql.SQL):
            return sql.SQL(self.text(st._obj))
        if isinstance(st, sql.Identifier):
            return sql.Identifier(*[self.target if x == BASE_SCHEMA else x for x in st._obj])
        if isinstance(st, sql.Literal) and isinstance(st._obj, str) and st._obj in self.names:
            return sql.Literal(self.names[st._obj])
        return st

    def params(self, p):
        if not self.names or p is None:
            return p

        def renamed(value):
            return self.names.get(value, value) if isinstance(value, str) else value

        if isinstance(p, dict):
            return {k: renamed(v) for k, v in p.items()}
        if isinstance(p, (list, tuple)):
            return type(p)(renamed(v) for v in p)
        return p


class MappedCursor:
    def __init__(self, cur, m: SchemaMap):
        self._c, self._m = cur, m

    def __getattr__(self, name):
        return getattr(self._c, name)

    def execute(self, query, params=None, *a, **k):
        r = self._c.execute(self._m.statement(query), self._m.params(params), *a, **k)
        return self if r is self._c else r

    def executemany(self, query, seq, *a, **k):
        return self._c.executemany(
            self._m.statement(query), [self._m.params(p) for p in seq], *a, **k
        )

    def copy(self, statement, *a, **k):
        return self._c.copy(self._m.statement(statement), *a, **k)

    def __iter__(self):
        return iter(self._c)

    def __enter__(self):
        self._c.__enter__()
        return self

    def __exit__(self, *exc):
        return self._c.__exit__(*exc)


class MappedConnection:
    def __init__(self, db, m: SchemaMap):
        self._db, self._m = db, m

    def __getattr__(self, name):
        return getattr(self._db, name)

    def execute(self, statement, parameters=None, *a, **k):
        if parameters is None:
            return self._db.execute(self._m.statement(statement), *a, **k)
        return self._db.execute(self._m.statement(statement), self._m.params(parameters), *a, **k)

    def cursor(self, *a, **k):
        return MappedCursor(self._db.cursor(*a, **k), self._m)


class MappedAuth:
    def __init__(self, inner, m: SchemaMap):
        self._inner, self._m = inner, m

    def __getattr__(self, name):
        return getattr(self._inner, name)

    @contextmanager
    def connect(self, *a, **k):
        with self._inner.connect(*a, **k) as db:
            yield MappedConnection(db, self._m)


def domain_store(base_store, domain):
    """按领域返回 CatalogStore。天文直接返回原实例。"""
    from astroagent.catalog_store import DEFAULT_COLLECTION_NAME, CatalogStore

    if domain.db_schema == BASE_SCHEMA:
        return base_store
    m = SchemaMap(domain.db_schema, {DEFAULT_COLLECTION_NAME: domain.default_collection_name})
    data_dir = Path(base_store.original_dir).parent.parent
    store = CatalogStore(MappedAuth(base_store.auth, m), data_dir)
    store.original_dir = data_dir / domain.db_schema / "originals"
    store.preview_dir = data_dir / domain.db_schema / "previews"
    store.domain_key = domain.key
    store.domain_label = domain.label
    store.domain_nav_label = domain.nav_label
    return store


def ensure_installed_domain_schemas(db) -> None:
    """对已安装的扩展领域执行幂等表结构与索引升级（不自动新建未安装领域）。"""
    from astroagent.catalog_store import DEFAULT_COLLECTION_NAME, ensure_catalog_schema
    from astroagent.domains import enabled_domains

    for domain in enabled_domains():
        if domain.db_schema == BASE_SCHEMA:
            continue
        installed = db.execute(
            "SELECT to_regclass(%s) AS t", (f"{domain.db_schema}.metadata",)
        ).fetchone()
        if not installed or not installed["t"]:
            continue
        schema_map = SchemaMap(
            domain.db_schema, {DEFAULT_COLLECTION_NAME: domain.default_collection_name}
        )
        ensure_catalog_schema(MappedConnection(db, schema_map))


# ---------- v77-mount：按请求路径选择领域 store，并把通用接口挂载到领域前缀 ----------


PREFIX_DOMAIN: dict = {}
MOUNT_REPORT: dict = {}
_LOCK = threading.Lock()
ASTRO_ONLY = (
    "/match",
    "resolve",
    "spectrum",
    "image",
    "position",
    "crossmatch",
    "region",
    "cone",
    "remote",
    "online",
    "vizier",
    "gaia",
    "/sql",
    "adql",
)


def store_for_key(base_store, key):
    with _LOCK:
        cache = base_store.__dict__.setdefault("_domain_stores", {})
        if key not in cache:
            cache[key] = domain_store(base_store, _get_domain(key))
        return cache[key]


def domain_store_for(request, base_store):
    path = request.url.path
    for prefix, key in PREFIX_DOMAIN.items():
        if path == prefix or path.startswith(prefix + "/"):
            return store_for_key(base_store, key)
    return base_store


def admin_prefix_of(domain):
    return "/api/v1/admin/" + domain.api_prefix.rstrip("/").rsplit("/", 1)[1]


def _skip_reason(sub, endpoint):
    low = sub.lower()
    if low.startswith("/tasks"):
        return "后台任务"
    if any(k in low for k in ASTRO_ONLY):
        return "天文专用"
    try:
        src = inspect.getsource(endpoint)
    except (OSError, TypeError):
        src = ""
    if "catalog_tasks" in src:
        return "依赖后台任务"
    if "runtime(request).store" in src:
        return "直接访问数据库"
    return ""


def mount_domain(app, api_module, domain):
    from fastapi import APIRouter, Request
    from fastapi.routing import APIRoute

    from astroagent import catalog_store as cs

    ServiceError = cs.ServiceError
    schema = domain.db_schema

    def unavailable():
        raise ServiceError(
            404, "domain_feature_unavailable", f"{domain.label}数据库暂不支持此功能。"
        )

    def empty_list():
        return []

    def status(request: Request):
        rt = api_module.runtime(request)
        api_module.actor(request)
        with rt.catalogs.auth.connect() as db:
            row = db.execute("SELECT to_regclass(%s) AS t", (schema + ".metadata",)).fetchone()
        return {"key": domain.key, "installed": bool(row["t"])}

    def install(request: Request):
        rt = api_module.runtime(request)
        user = api_module.actor(request)
        base = rt.catalogs
        with base.auth.connect() as db:
            row = db.execute(
                "SELECT admin FROM public.auth_users "
                "WHERE id=%s AND generation=%s AND active AND NOT disabled",
                (user["id"], user["generation"]),
            ).fetchone()
        if not row or not row["admin"]:
            raise ServiceError(403, "admin_required", "只有管理员可以安装领域数据库。")
        with store_for_key(base, domain.key).auth.connect() as db:
            cs.install_catalog_schema(db)
        q = "SELECT table_name FROM information_schema.tables WHERE table_schema=%s"
        astro_only_tables = {"images"}
        with base.auth.connect() as db:
            a = {
                r["table_name"]
                for r in db.execute(q, (BASE_SCHEMA,)).fetchall()
                if r["table_name"] not in astro_only_tables
            }
            g = {r["table_name"] for r in db.execute(q, (schema,)).fetchall()}
        return {
            "installed": True,
            "astronomy_tables": len(a),
            "domain_tables": len(g),
            "missing": sorted(a - g),
        }

    rep = MOUNT_REPORT.setdefault(domain.key, {"copied": [], "skipped": []})
    for src, prefix in (
        (api_module.router, domain.api_prefix),
        (api_module.admin_router, admin_prefix_of(domain)),
    ):
        PREFIX_DOMAIN[prefix] = domain.key
        r = APIRouter(prefix=prefix, tags=[domain.key])
        if src is api_module.router:
            r.add_api_route(
                "/domain-status",
                status,
                methods=["GET"],
                include_in_schema=False,
                name=f"{domain.key}_domain_status",
            )
        else:
            r.add_api_route(
                "/install",
                install,
                methods=["POST"],
                include_in_schema=False,
                name=f"{domain.key}_domain_install",
            )
        for route in src.routes:
            if not isinstance(route, APIRoute):
                continue
            sub = route.path[len(src.prefix) :]
            methods = sorted(route.methods or [])
            extra = dict(
                dependencies=list(route.dependencies or []),
                name=f"{domain.key}_{route.name}",
                include_in_schema=False,
            )
            why = _skip_reason(sub, route.endpoint)
            label = f"{','.join(methods)} {prefix}{sub}"
            if why:
                ep = empty_list if (sub == "/tasks" and methods == ["GET"]) else unavailable
                r.add_api_route(sub, ep, methods=methods, **extra)
                rep["skipped"].append(f"{label}（{why}）")
            else:
                r.add_api_route(
                    sub,
                    route.endpoint,
                    methods=methods,
                    response_model=route.response_model,
                    status_code=route.status_code,
                    response_class=route.response_class,
                    response_model_exclude_none=route.response_model_exclude_none,
                    response_model_by_alias=route.response_model_by_alias,
                    **extra,
                )
                rep["copied"].append(label)
        app.include_router(r)
    return rep
