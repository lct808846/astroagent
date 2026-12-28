"""Typed read operations exposed to the conversation model."""

from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, model_validator

from astroagent.catalog_schemas import (
    AssetType,
    CatalogCone,
    CatalogFindTool,
    CatalogLocator,
    CatalogMatchRequest,
    CatalogMultiMatchRequest,
    CatalogPlotRequest,
    CatalogPositionRequest,
    CatalogQuery,
    CatalogRegionSearch,
    CatalogSqlRequest,
)
from astroagent.image_service import ImageSearch, MatchMode
from astroagent.table_schemas import StrictRequestModel

DATABASE_TOOL_NAMES = frozenset(
    {"get_database_overview", "query_database_catalogs", "query_image_library"}
)
CatalogDomain = Literal["astronomy", "agriculture"]


class DatabaseOverviewTool(StrictRequestModel):
    database: Literal["all", "astronomy", "agriculture", "images"] = "all"


class CatalogDiscoveryTool(CatalogFindTool):
    action: Literal["find"]
    page: int = Field(default=1, ge=1, le=1000)
    group_id: UUID | None = None
    asset_type: AssetType | None = None
    facility: list[str] = Field(default_factory=list, max_length=12)
    tags: list[str] = Field(default_factory=list, max_length=12)
    target_name: str = Field(default="", max_length=128)
    cone: CatalogCone | None = None
    obs_mjd_min: float | None = None
    obs_mjd_max: float | None = None
    allow_download: bool = False
    allow_copy: bool = False
    allow_model_rows: bool = False
    random_sample: int = Field(0, ge=0, le=12)


class CatalogDescriptionTool(StrictRequestModel):
    action: Literal["describe"]
    reference: CatalogLocator


class CatalogSelectionTool(StrictRequestModel):
    action: Literal["select"]
    reference: CatalogLocator
    query: CatalogQuery = Field(default_factory=CatalogQuery)


class CatalogSqlTool(CatalogSqlRequest):
    action: Literal["sql"]


class CatalogRegionTool(StrictRequestModel):
    action: Literal["region"]
    region: CatalogRegionSearch


class CatalogMatchTool(StrictRequestModel):
    action: Literal["match"]
    match: CatalogMatchRequest


class CatalogMultiMatchTool(StrictRequestModel):
    action: Literal["multi_match"]
    match: CatalogMultiMatchRequest


class CatalogPositionTool(StrictRequestModel):
    action: Literal["positions"]
    positions: CatalogPositionRequest


class CatalogStatisticsTool(StrictRequestModel):
    action: Literal["statistics"]
    reference: CatalogLocator
    options: CatalogPlotRequest


class CatalogResourcesTool(StrictRequestModel):
    action: Literal["resources"]
    category: Literal["data", "code", "document", "other"] | None = None


class CatalogTasksTool(StrictRequestModel):
    action: Literal["tasks"]
    task_id: UUID | None = None
    include_completed: bool = False


class CatalogReadTool(StrictRequestModel):
    domain: CatalogDomain = "astronomy"
    request: Annotated[
        CatalogDiscoveryTool
        | CatalogDescriptionTool
        | CatalogSelectionTool
        | CatalogSqlTool
        | CatalogRegionTool
        | CatalogMatchTool
        | CatalogMultiMatchTool
        | CatalogPositionTool
        | CatalogStatisticsTool
        | CatalogResourcesTool
        | CatalogTasksTool,
        Field(discriminator="action"),
    ]


class ConversationImageSearch(ImageSearch):
    match: MatchMode = Field(
        default="covers",
        description=(
            "covers: 图像足迹包含给定坐标点，不使用 radius；"
            "overlaps: 图像足迹与指定半径的圆相交；center: 图像中心落在圆内。"
            "省略 match 且提供正半径时使用 overlaps，仅提供坐标时使用 covers。"
        ),
    )

    @model_validator(mode="after")
    def choose_match(self):
        if (
            "match" not in self.model_fields_set
            and "radius" in self.model_fields_set
            and self.radius > 0
        ):
            self.match = "overlaps"
        return self


class ImageSearchTool(StrictRequestModel):
    action: Literal["search"]
    search: ConversationImageSearch = Field(default_factory=ConversationImageSearch)


class ImageDetailTool(StrictRequestModel):
    action: Literal["detail"]
    image_id: UUID


class ImagePixelBounds(StrictRequestModel):
    x_min: int = Field(ge=0)
    y_min: int = Field(ge=0)
    x_max: int = Field(gt=0)
    y_max: int = Field(gt=0)

    @model_validator(mode="after")
    def check_bounds(self):
        if self.x_min >= self.x_max or self.y_min >= self.y_max:
            raise ValueError("像素裁切范围需要最小值小于最大值。")
        return self


class ImageSkyBounds(StrictRequestModel):
    ra: float = Field(ge=0, lt=360)
    dec: float = Field(ge=-90, le=90)
    fov_deg: float = Field(gt=0, le=60)


class ImageCutoutTool(StrictRequestModel):
    action: Literal["cutout"]
    image_id: UUID
    bounds: ImagePixelBounds | ImageSkyBounds
    format: Literal["fits", "png"] = "fits"


class ImageLibraryTool(StrictRequestModel):
    request: Annotated[
        ImageSearchTool | ImageDetailTool | ImageCutoutTool, Field(discriminator="action")
    ]
