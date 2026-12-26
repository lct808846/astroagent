"""Contracts for the global multimodal astronomy data archive."""

from datetime import date, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field, HttpUrl, field_validator, model_validator

from astroagent.table_schemas import (
    CoordFrame,
    Digest,
    FiniteNumber,
    StrictRequestModel,
    TableColumnMeta,
    TableFormat,
    TableHduInfo,
)

CatalogName = Annotated[str, Field(min_length=1, max_length=128)]
CatalogKey = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,47}$")]
CatalogTag = Annotated[str, Field(min_length=1, max_length=40)]
CatalogRole = Literal["maintainer", "member"]
CatalogFormat = Literal["csv", "ecsv", "tsv", "fits", "votable", "json", "parquet", "hdf5"]
MAX_CATALOG_ROWS = 250_000
MAX_CATALOG_UPLOAD_BYTES = 25 * 1024**2
AssetType = Literal["catalog", "spectrum", "image"]
CatalogBand = Literal["", "optical", "nir", "mir", "fir", "uv", "xray", "radio", "multi", "other"]
ImageInterval = Literal["zscale", "p995", "p99", "minmax"]
ImageStretch = Literal["asinh", "log", "linear", "sqrt"]
ImageColormap = Literal["gray", "viridis", "magma", "inferno"]
CATALOG_TOOL_NAMES = frozenset({"find_shared_catalogs", "prepare_shared_catalog_action"})


class CatalogGroup(BaseModel):
    id: UUID
    name: CatalogName
    role: CatalogRole


class CatalogGroupCreate(StrictRequestModel):
    name: CatalogName


class CatalogMember(BaseModel):
    user_id: str
    name: str
    role: CatalogRole


class CatalogMembership(StrictRequestModel):
    email: str = Field(min_length=3, max_length=254)
    role: CatalogRole | None


class CatalogPolicy(StrictRequestModel):
    allow_download: bool = False
    allow_copy: bool = False
    allow_model_summary: bool = False
    allow_model_rows: bool = False

    @model_validator(mode="after")
    def copy_requires_download(self):
        if self.allow_copy and not self.allow_download:
            raise ValueError("允许复制到项目之前，需允许下载。")
        if self.allow_model_rows and not self.allow_model_summary:
            raise ValueError("允许模型读取样本前，需允许模型读取统计。")
        return self


class CatalogCoordinates(StrictRequestModel):
    longitude: CatalogName
    latitude: CatalogName
    frame: CoordFrame
    reference_epoch: str | None = Field(default=None, min_length=1, max_length=80)


class CatalogPublish(StrictRequestModel):
    group_id: UUID | None = None
    asset_type: AssetType = "catalog"
    band: CatalogBand = ""
    facility: str = Field(default="", max_length=128)
    target_name: str = Field(default="", max_length=128)
    icrs_ra: Annotated[FiniteNumber, Field(ge=0, lt=360)] | None = None
    icrs_dec: Annotated[FiniteNumber, Field(ge=-90, le=90)] | None = None
    radius_deg: Annotated[FiniteNumber, Field(gt=0, le=180)] | None = None
    obs_mjd: FiniteNumber | None = None
    key: CatalogKey
    name: CatalogName
    description: str = Field(min_length=1, max_length=2000)
    tags: list[CatalogTag] = Field(default_factory=list, max_length=12)
    institution: CatalogName
    source_table: CatalogName
    citation: str = Field(min_length=1, max_length=1000)
    source_url: HttpUrl | None = None
    collected_on: date
    coverage: str = Field(min_length=1, max_length=2000)
    source_id_column: CatalogName | None = None
    expected_sha256: Digest
    hdu_index: int | None = Field(default=None, ge=0, le=1000)
    coordinates: CatalogCoordinates | None = None
    wavelength_column: CatalogName | None = None
    flux_column: CatalogName | None = None
    error_column: CatalogName | None = None
    redshift: FiniteNumber | None = None
    policy: CatalogPolicy = Field(default_factory=CatalogPolicy)

    @field_validator("source_url")
    @classmethod
    def public_source_url(cls, url):
        if url is not None and (url.username or url.password):
            raise ValueError("来源链接不能包含凭证。")
        return url

    @model_validator(mode="after")
    def validate_modality_requirements(self):
        if self.asset_type == "catalog" and not self.source_id_column:
            raise ValueError("星表数据须指定原表源编号列。")
        if (self.icrs_ra is None) != (self.icrs_dec is None):
            raise ValueError("天区中心赤经与赤纬须成对填写。")
        return self


class CatalogAssetUpdate(StrictRequestModel):
    group_id: UUID | None = None
    name: CatalogName | None = None
    description: str | None = Field(default=None, min_length=1, max_length=2000)
    tags: list[CatalogTag] | None = Field(default=None, max_length=12)
    band: CatalogBand | None = None
    facility: str | None = Field(default=None, max_length=128)
    target_name: str | None = Field(default=None, max_length=128)
    icrs_ra: Annotated[FiniteNumber, Field(ge=0, lt=360)] | None = None
    icrs_dec: Annotated[FiniteNumber, Field(ge=-90, le=90)] | None = None
    radius_deg: Annotated[FiniteNumber, Field(gt=0, le=180)] | None = None


class CatalogReorder(StrictRequestModel):
    anchor_id: UUID | None = None
    group_id: UUID | None = None
    placement: Literal["before", "after", "end"]

    @model_validator(mode="after")
    def valid_destination(self):
        if self.placement == "end":
            if self.group_id is None or self.anchor_id is not None:
                raise ValueError("请指定目标分类。")
        elif self.anchor_id is None or self.group_id is not None:
            raise ValueError("请指定目标星表。")
        return self


class CatalogEntry(BaseModel):
    id: UUID
    group_id: UUID
    group_name: str
    key: str
    name: str
    description: str
    tags: list[str]
    latest_version: int
    display_order: int | None = None
    can_manage: bool
    policy: CatalogPolicy
    asset_type: AssetType = "catalog"
    band: str = ""
    facility: str = ""
    target_name: str = ""
    icrs_ra: float | None = None
    icrs_dec: float | None = None
    radius_deg: float | None = None
    obs_mjd: float | None = None


class CatalogVersion(BaseModel):
    version: int
    institution: str
    source_table: str
    citation: str
    source_url: HttpUrl | None = None
    collected_on: date
    coverage: str
    origin_query: str | None = None
    source_id_column: str = ""
    filename: str
    format: TableFormat
    sha256: Digest
    row_count: int = 0
    columns: list[TableColumnMeta] = Field(default_factory=list)
    coordinates: CatalogCoordinates | None = None
    coordinate_frame: str | None = None
    reference_epoch: str | None = None
    warnings: list[str] = Field(default_factory=list)
    published_at: datetime
    hdu_index: int | None = None
    spectrum_meta: dict[str, Any] | None = None
    image_meta: dict[str, Any] | None = None
    header_cards: list[dict[str, str]] = Field(default_factory=list)


class CatalogDetail(BaseModel):
    entry: CatalogEntry
    data: CatalogVersion
    versions: list[int]


class CatalogIndexEntry(BaseModel):
    id: UUID
    group_id: UUID
    group_name: str
    key: str
    name: str
    asset_type: AssetType = "catalog"
    display_order: int | None = None
    latest_version: int
    can_manage: bool
    band: str = ""
    facility: str = ""
    target_name: str = ""
    tags: list[str] = Field(default_factory=list)


class CatalogIndexResponse(BaseModel):
    items: list[CatalogIndexEntry]
    groups: list[CatalogGroup]
    counts_by_type: dict[str, int] = Field(default_factory=dict)
    total_items: int = 0


class CatalogPage(BaseModel):
    items: list[CatalogEntry]
    groups: list[CatalogGroup]
    has_more: bool
    counts_by_type: dict[str, int] = Field(default_factory=dict)
    total_items: int = 0


class CatalogLocator(StrictRequestModel):
    catalog_id: UUID
    version: int = Field(ge=1, le=2147483647)


class CatalogImageHduInfo(BaseModel):
    index: int
    name: str
    width: int
    height: int
    slices: list[int] = Field(default_factory=list)
    has_wcs: bool = False
    icrs_ra: float | None = None
    icrs_dec: float | None = None
    pixel_scale_arcsec: float | None = None
    fov_width_deg: float | None = None
    fov_height_deg: float | None = None
    radius_deg: float | None = None
    filter_name: str = ""
    exptime: float | None = None


class CatalogSpectrumHduInfo(BaseModel):
    index: int
    name: str
    kind: Literal["image_1d", "table"]
    points: int
    wavelength_column: str | None = None
    flux_column: str | None = None
    error_column: str | None = None
    wavelength_unit: str = "Angstrom"
    icrs_ra: float | None = None
    icrs_dec: float | None = None


class CatalogInspectSuggested(BaseModel):
    target_name: str = ""
    facility: str = ""
    band: str = ""
    icrs_ra: float | None = None
    icrs_dec: float | None = None
    radius_deg: float | None = None
    obs_mjd: float | None = None
    collected_on: str | None = None
    wavelength_column: str | None = None
    flux_column: str | None = None
    error_column: str | None = None


class CatalogInspectResponse(BaseModel):
    filename: str
    format: str
    sha256: Digest
    size_bytes: int
    detected_type: AssetType
    default_hdu_index: int | None = None
    hdus: list[TableHduInfo] = Field(default_factory=list)
    image_hdus: list[CatalogImageHduInfo] = Field(default_factory=list)
    spectrum_hdus: list[CatalogSpectrumHduInfo] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    suggested: CatalogInspectSuggested


class SpectralLineRef(BaseModel):
    name: str
    wavelength_angstrom: float
    kind: str


class SpectrumPreviewResponse(BaseModel):
    reference: CatalogLocator
    wavelength: list[float]
    flux: list[float]
    error: list[float | None] | None = None
    wavelength_unit: str = "Angstrom"
    flux_unit: str = ""
    redshift: float | None = None
    header_cards: list[dict[str, str]] = Field(default_factory=list)
    spectral_lines: list[SpectralLineRef] = Field(default_factory=list)


class TargetResolveInput(StrictRequestModel):
    target_name: CatalogName


class TargetResolveResult(BaseModel):
    target_name: str
    main_id: str
    ra_deg: float
    dec_deg: float
    otype: str | None = None
    sp_type: str | None = None
    source_url: str = ""


class CatalogCondition(StrictRequestModel):
    column: CatalogName
    operator: Literal[
        "=", "!=", "<", "<=", ">", ">=", "between", "contains", "is_null", "is_not_null"
    ]
    value: Annotated[str, Field(max_length=256)] | FiniteNumber | bool | None = None
    value_max: Annotated[str, Field(max_length=256)] | FiniteNumber | None = None

    @model_validator(mode="after")
    def value_matches_operator(self):
        if (self.operator in {"is_null", "is_not_null"}) != (self.value is None):
            raise ValueError("请为字段比较提供值，或选择缺失值条件。")
        if (self.operator == "between") != (self.value_max is not None):
            raise ValueError("区间查询需要上下界。")
        return self


class CatalogCone(StrictRequestModel):
    ra_deg: Annotated[FiniteNumber, Field(ge=0, lt=360)]
    dec_deg: Annotated[FiniteNumber, Field(ge=-90, le=90)]
    radius_deg: Annotated[FiniteNumber, Field(gt=0, le=180)]


class CatalogPosition(StrictRequestModel):
    frame: Literal["icrs", "fk5", "fk4", "galactic", "ecliptic", "supergalactic"] = "icrs"
    lon: Annotated[str, Field(min_length=1, max_length=64)] | FiniteNumber
    lat: Annotated[str, Field(min_length=1, max_length=64)] | FiniteNumber
    shape: Literal["cone", "box"] = "cone"
    radius_arcmin: Annotated[FiniteNumber, Field(gt=0, le=10800)] | None = None
    width_arcmin: Annotated[FiniteNumber, Field(gt=0, le=10800)] | None = None
    height_arcmin: Annotated[FiniteNumber, Field(gt=0, le=10800)] | None = None

    @model_validator(mode="after")
    def size_matches_shape(self):
        if self.shape == "cone" and self.radius_arcmin is None:
            raise ValueError("圆锥检索需要提供半径。")
        if self.shape == "box" and self.width_arcmin is None and self.radius_arcmin is None:
            raise ValueError("矩形检索需要提供宽度。")
        return self


class CatalogSearch(StrictRequestModel):
    position: CatalogPosition | None = None
    constraints: dict[CatalogName, Annotated[str, Field(max_length=256)]] = Field(
        default_factory=dict, max_length=64
    )
    computed: list[Literal["_r", "_Glon", "_Glat", "_ELON", "_ELAT"]] = Field(
        default_factory=list, max_length=5
    )


class CatalogQuery(StrictRequestModel):
    columns: list[CatalogName] | None = Field(default=None, min_length=1, max_length=64)
    conditions: list[CatalogCondition] = Field(default_factory=list, max_length=12)
    cone: CatalogCone | None = None
    order_by: CatalogName | None = None
    descending: bool = False
    row_limit: int = Field(default=20_000, ge=1, le=MAX_CATALOG_ROWS)
    offset: int = Field(default=0, ge=0, le=MAX_CATALOG_ROWS)
    page_size: int = Field(default=50, ge=1, le=100)
    search: CatalogSearch | None = None


class CatalogQueryInput(StrictRequestModel):
    query: CatalogQuery | None = None
    statement: str | None = Field(default=None, min_length=1, max_length=4096)
    offset: int = Field(default=0, ge=0, le=MAX_CATALOG_ROWS)

    @model_validator(mode="after")
    def exactly_one_query(self):
        if (self.query is None) == (self.statement is None):
            raise ValueError("请提交筛选条件或只读查询语句。")
        return self


class CatalogResult(BaseModel):
    reference: CatalogLocator
    query: CatalogQuery
    columns: list[TableColumnMeta]
    rows: list[list[str | None]]
    total_rows: int
    truncated: bool


class CatalogPreview(BaseModel):
    reference: CatalogLocator
    query: CatalogQuery
    columns: list[TableColumnMeta]
    rows: list[list[str | None]]
    total_rows: int | None
    preview_limit: int
    returned_rows: int
    has_more: bool
    limit_reached: bool


class CatalogRegionPreview(BaseModel):
    reference: CatalogLocator
    result: CatalogPreview | None = None
    status: Literal["success", "unavailable", "invalid_coordinates", "timeout"]


class CatalogRegionSearch(StrictRequestModel):
    catalogs: list[CatalogLocator] = Field(min_length=1, max_length=10)
    cone: CatalogCone

    conditions: dict[str, Annotated[list[CatalogCondition], Field(max_length=12)]] = Field(
        default_factory=dict
    )
    position: CatalogPosition | None = None
    searches: dict[str, CatalogSearch] = Field(default_factory=dict, max_length=10)


class CatalogRegionItem(BaseModel):
    reference: CatalogLocator
    result: CatalogResult | None = None
    status: Literal["success", "unavailable", "invalid_coordinates", "timeout"]


class CatalogCopy(StrictRequestModel):
    project_id: UUID | None = None
    conversation_id: UUID | None = None
    query: CatalogQueryInput | None = None


class CatalogFromProjectTable(StrictRequestModel):
    project_id: UUID | None = None
    dataset_id: UUID
    group_id: UUID | None = None
    name: CatalogName | None = None
    key: CatalogKey | None = None
    description: str | None = Field(default=None, max_length=2000)
    band: CatalogBand = ""
    facility: str = Field(default="", max_length=128)
    target_name: str = Field(default="", max_length=128)
    source_id_column: CatalogName | None = None
    ra_column: CatalogName | None = None
    dec_column: CatalogName | None = None
    citation: str | None = Field(default=None, max_length=1000)


class CatalogExport(StrictRequestModel):
    query: CatalogQueryInput
    format: CatalogFormat = "ecsv"


class CatalogRegionExportItem(CatalogLocator):
    columns: list[CatalogName] | None = Field(default=None, min_length=1, max_length=64)


class CatalogRegionExport(CatalogRegionSearch):
    catalogs: list[CatalogRegionExportItem] = Field(min_length=1, max_length=10)
    cone: CatalogCone
    format: CatalogFormat = "ecsv"


class CatalogMatchSide(CatalogLocator):
    selection: CatalogQuery = Field(default_factory=CatalogQuery)
    longitude: CatalogName | None = None
    latitude: CatalogName | None = None


class CatalogMatchRequest(StrictRequestModel):
    left: CatalogMatchSide
    right: CatalogMatchSide
    radius_arcsec: Annotated[FiniteNumber, Field(ge=0.05, le=300)] = 2.0
    offset: int = Field(default=0, ge=0)


class CatalogMatchResult(BaseModel):
    columns: list[TableColumnMeta]
    rows: list[list[str | None]]
    total_rows: int
    matched: int
    unmatched: int
    warnings: list[str]


class CatalogMatchExport(StrictRequestModel):
    match: CatalogMatchRequest
    format: CatalogFormat = "ecsv"


class CatalogMatchCopy(StrictRequestModel):
    match: CatalogMatchRequest
    project_id: UUID | None = None
    conversation_id: UUID | None = None


class CatalogRemoteImport(StrictRequestModel):
    source: Literal["gaia", "vizier", "sdss", "tap"]
    query: str = Field(min_length=1, max_length=12000)
    source_table: CatalogName
    key: CatalogKey
    name: CatalogName
    category: CatalogName | None = None
    endpoint: HttpUrl | None = None
    max_rows: int = Field(default=10_000, ge=1, le=MAX_CATALOG_ROWS)
    id_column: CatalogName | None = None
    ra_column: CatalogName | None = None
    dec_column: CatalogName | None = None
    citation: str | None = Field(default=None, max_length=1000)

    @model_validator(mode="after")
    def matching_options(self):
        if (self.source == "tap") != (self.endpoint is not None):
            raise ValueError("自定义 TAP 必须指定获准的数据源地址。")
        if (self.ra_column is None) != (self.dec_column is None):
            raise ValueError("请成对指定赤经、赤纬字段。")
        return self


class CatalogTaskRequest(StrictRequestModel):
    kind: Literal["query", "match", "import", "sql"]
    reference: CatalogLocator | None = None
    query: CatalogQueryInput | None = None
    match: CatalogMatchRequest | None = None
    imports: list[CatalogRemoteImport] = Field(default_factory=list, max_length=12)
    sql: str | None = Field(default=None, max_length=12000)
    format: CatalogFormat = "ecsv"

    @model_validator(mode="after")
    def task_parameters(self):
        valid = {
            "query": self.reference is not None and self.query is not None,
            "match": self.match is not None,
            "import": bool(self.imports),
            "sql": bool(self.sql),
        }
        if not valid[self.kind]:
            raise ValueError("缺少该任务所需的查询或导入参数。")
        return self


class CatalogTask(BaseModel):
    id: UUID
    kind: str
    state: Literal["queued", "running", "succeeded", "failed"]
    created: datetime
    finished: datetime | None = None
    message: str = ""
    title: str = ""
    detail: str = ""
    progress_done: int | None = None
    progress_total: int | None = None
    has_download: bool = False
    imported: list[CatalogLocator] = Field(default_factory=list)
    import_keys: list[str] = Field(default_factory=list)


class CatalogSqlRequest(StrictRequestModel):
    statement: str = Field(min_length=1, max_length=12000)
    offset: int = Field(default=0, ge=0, le=MAX_CATALOG_ROWS)


class CatalogSqlExport(StrictRequestModel):
    statement: str = Field(min_length=1, max_length=12000)
    format: CatalogFormat = "ecsv"


class CatalogRows(BaseModel):
    columns: list[TableColumnMeta]
    rows: list[list[str | None]]
    has_more: bool = False


class CatalogSqlPreview(CatalogRows):
    references: list[CatalogLocator]
    total_rows: int | None
    preview_limit: int
    returned_rows: int
    ordered: bool


class CatalogPlotRequest(StrictRequestModel):
    kind: Literal["stats", "sky", "cmd", "scatter", "hist", "density"]
    selection: CatalogQuery = Field(default_factory=CatalogQuery)
    x: CatalogName | None = None
    y: CatalogName | None = None


class CatalogPlotResult(BaseModel):
    samples: int
    total_rows: int
    x: list[float] = Field(default_factory=list)
    y: list[float] = Field(default_factory=list)
    stats: dict[str, dict[str, float | int | None]] = Field(default_factory=dict)


class CatalogColumnFilter(StrictRequestModel):
    column: str = Field(min_length=1, max_length=128)
    min_value: float | None = None
    max_value: float | None = None
    text_contains: str | None = Field(default=None, max_length=128)


class CatalogPositionRequest(StrictRequestModel):
    reference: CatalogLocator
    positions: str = Field(min_length=3, max_length=180000)
    radius_arcsec: Annotated[FiniteNumber, Field(ge=0.05, le=300)] = 2.0
    mode: Literal["nearest", "all"] = "nearest"
    keep_unmatched: bool = True
    column_filters: list[CatalogColumnFilter] = Field(default_factory=list, max_length=10)
    offset: int = Field(default=0, ge=0, le=MAX_CATALOG_ROWS)


class CatalogResource(BaseModel):
    id: UUID
    title: str
    category: Literal["data", "code", "document", "other"]
    version: str
    description: str
    filename: str
    sha256: Digest
    size: int
    downloads: int
    created: datetime


class CatalogFindTool(StrictRequestModel):
    search: str = Field(default="", max_length=128)
    band: CatalogBand | None = None


class CatalogWorkbenchTool(StrictRequestModel):
    action: Literal["query", "import", "region", "match", "manage"]
    reference: CatalogLocator | None = None
    search: str = Field(default="", max_length=128)
    targets: list[CatalogName] = Field(default_factory=list, max_length=4)
    cone: CatalogCone | None = None
    radius_arcsec: Annotated[FiniteNumber, Field(ge=0.05, le=300)] = 2.0
    query: CatalogQuery | None = None
    statement: str | None = Field(default=None, min_length=1, max_length=4096)
    region: CatalogRegionSearch | None = None
    match: CatalogMatchRequest | None = None
    import_name: CatalogName | None = None
    source_dataset_id: UUID | None = None
    remote_imports: list[CatalogRemoteImport] = Field(default_factory=list, max_length=12)
    statistics: CatalogPlotRequest | None = None

    @model_validator(mode="after")
    def one_query(self):
        if self.query is not None and self.statement is not None:
            raise ValueError("查询卡片只能使用筛选条件或 SQL / ADQL 之一。")
        return self


class CatalogWorkbenchCard(CatalogWorkbenchTool):
    action: Literal["directory", "query", "import", "region", "match", "manage"]


# ===== multi-catalog crossmatch (primary-based) =====
class CatalogMultiMatchSide(CatalogMatchSide):
    radius_arcsec: Annotated[FiniteNumber, Field(ge=0.05, le=300)] | None = None
    extra_columns: list[CatalogName] = Field(default_factory=list, max_length=20)
    column_filters: list[CatalogColumnFilter] = Field(default_factory=list, max_length=10)


class CatalogMultiMatchRequest(StrictRequestModel):
    primary: CatalogMultiMatchSide
    secondaries: list[CatalogMultiMatchSide] = Field(min_length=1, max_length=9)
    radius_arcsec: Annotated[FiniteNumber, Field(ge=0.05, le=300)] = 2.0
    offset: int = Field(default=0, ge=0)


class CatalogMultiMatchResult(CatalogMatchResult):
    per_table: list[dict[str, str | int | float | None]] = Field(default_factory=list)


class CatalogMultiMatchExport(StrictRequestModel):
    match: CatalogMultiMatchRequest
    format: CatalogFormat = "ecsv"


class CatalogMultiMatchCopy(StrictRequestModel):
    match: CatalogMultiMatchRequest
    project_id: UUID | None = None


class CatalogSearchCompile(StrictRequestModel):
    catalog_id: UUID
    version: int = Field(ge=1, le=2147483647)
    query: CatalogQuery


class CatalogFacets(BaseModel):
    tags: list[str] = Field(default_factory=list)
    facilities: list[str] = Field(default_factory=list)


class CatalogPlotDataRequest(StrictRequestModel):
    kind: Literal[
        "sky", "space", "cmd", "kinematics", "variable", "scatter", "hist", "density", "stats"
    ]
    dim: Literal["2d", "3d"] = "3d"
    selection: CatalogQuery = Field(default_factory=CatalogQuery)
    x: CatalogName | None = None
    y: CatalogName | None = None
    z: CatalogName | None = None
    color: CatalogName | None = None
    size: CatalogName | None = None
    color_minus: CatalogName | None = None
    extinction: CatalogName | None = None
    category: CatalogName | None = None
    categories: list[Annotated[str, Field(max_length=128)]] = Field(
        default_factory=list, max_length=50
    )
    frame: Literal["icrs", "galactic", "ecliptic"] = "galactic"
    projection: Literal["aitoff", "mollweide", "hammer", "cartesian"] = "aitoff"
    sky_density: bool = False
    origin: Literal["sun", "galaxy"] = "sun"
    absolute: bool = False
    require_rv: bool = False
    plx_zero_point: FiniteNumber = -0.017
    plx_snr_min: Annotated[FiniteNumber, Field(ge=0, le=1000)] | None = None
    max_dist_pc: Annotated[FiniteNumber, Field(gt=0, le=1000000)] | None = None
    abs_b_min: Annotated[FiniteNumber, Field(ge=0, lt=90)] | None = None
    rel_err_max: Annotated[FiniteNumber, Field(gt=0, le=10)] | None = None
    sigma_clip: Annotated[FiniteNumber, Field(ge=1, le=10)] | None = None
    keep_missing_color: bool = False
    log_x: bool = False
    log_y: bool = False
    log_z: bool = False
    bins: int = Field(default=40, ge=5, le=200)
    cumulative: bool = False
    normalize: bool = False
    max_points: int = Field(default=50000, ge=100, le=50000)


class MatchPreview(CatalogMatchResult):
    preview_limit: int
    returned_rows: int
    has_more: bool


class MultiMatchPreview(CatalogMultiMatchResult):
    preview_limit: int
    returned_rows: int
    has_more: bool


class PositionPreview(CatalogRows):
    preview_limit: int
    returned_rows: int
    total_rows: int
