"""数据领域注册表 v76。

每个领域使用独立的 PostgreSQL schema；通用功能（版本、列筛选、任务、资源、通用图表）
由各领域共享，领域专用功能（如天文的坐标检索、ADQL）由各领域模块自行提供。
新增领域的步骤见 docs/DOMAIN_EXTENSION.md。
"""

import re
from dataclasses import asdict, dataclass

from astroagent.catalog_store import DEFAULT_COLLECTION_NAME

KEY_RE = re.compile(r"^[a-z][a-z0-9_]{1,31}$")
COMMON_PLOT_KINDS = ("scatter", "hist", "density", "stats")
COMMON_FEATURES = ("versions", "column_filters", "tasks", "resources", "export", "plots")


@dataclass(frozen=True)
class DataDomain:
    key: str
    label: str
    nav_label: str
    db_schema: str
    api_prefix: str
    route: str
    default_collection_name: str
    permission_prefix: str = ""
    literature_label: str = ""
    asset_types: tuple = ()
    plot_kinds: tuple = COMMON_PLOT_KINDS
    special_actions: tuple = ()
    features: tuple = COMMON_FEATURES
    enabled: bool = True

    def public(self):
        d = asdict(self)
        d.pop("db_schema")
        d.pop("special_actions")
        return d


_REGISTRY: dict[str, DataDomain] = {}


def register(d: DataDomain) -> DataDomain:
    if not KEY_RE.match(d.key) or not KEY_RE.match(d.db_schema):
        raise ValueError(f"领域标识或 schema 名不合法: {d.key} / {d.db_schema}")
    if d.key != "astronomy" and not d.permission_prefix:
        raise ValueError(f"新领域 {d.key} 必须设置权限前缀，例如 '{d.key}_'")
    for o in _REGISTRY.values():
        if o.key == d.key:
            raise ValueError(f"领域 {d.key} 已登记")
        for attr in ("db_schema", "api_prefix", "route"):
            if getattr(o, attr) == getattr(d, attr):
                raise ValueError(f"{attr} 与领域 {o.key} 冲突: {getattr(d, attr)}")
    _REGISTRY[d.key] = d
    return d


def get(key: str) -> DataDomain:
    return _REGISTRY[key]


def all_domains() -> list[DataDomain]:
    return list(_REGISTRY.values())


def enabled_domains() -> list[DataDomain]:
    return [d for d in _REGISTRY.values() if d.enabled]


ASTRONOMY = register(
    DataDomain(
        key="astronomy",
        label="天文",
        nav_label="天文数据库",
        literature_label="天文文献",
        db_schema="astronomy_catalog",
        api_prefix="/api/v1/catalogs",
        route="/catalogs",
        default_collection_name=DEFAULT_COLLECTION_NAME,
        permission_prefix="",  # 天文沿用现有动作名，保持兼容
        asset_types=("catalog", "spectrum", "image"),
        plot_kinds=("sky", "space", "cmd", "kinematics", "variable") + COMMON_PLOT_KINDS,
        special_actions=(
            "region_query",
            "resolve_target",
            "spectrum_preview",
            "image_preview",
            "crossmatch_left",
            "catalog_position_match",
            "catalog_position_export",
        ),
        features=COMMON_FEATURES
        + ("coordinates", "cone_search", "adql", "crossmatch", "gaia", "vizier"),
    )
)


# v77 农业演示领域：验证多领域扩展。停用时把 enabled 改为 False 并重启后端。
AGRICULTURE = register(
    DataDomain(
        key="agriculture",
        label="农业",
        nav_label="农业数据库",
        db_schema="agriculture_catalog",
        api_prefix="/api/v1/agriculture",
        route="/agriculture",
        default_collection_name="公共农业数据库",
        permission_prefix="agri_",
        asset_types=("catalog",),
        features=COMMON_FEATURES + ("geo_wgs84",),
        enabled=True,
    )
)
