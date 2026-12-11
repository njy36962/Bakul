"""Public HTTP contract; Decimal money serializes as strings."""

from datetime import date, datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictStr, model_validator

from bakul_bijak.rag.chat_service import (
    ChatLanguage,
    ChatOutcome,
    ChatSelection,
    ChatStatus,
    ChatTurn,
)


class ImageVariant(BaseModel):
    url: str
    width: int = Field(gt=0)
    height: int = Field(gt=0)


class ItemImage(BaseModel):
    asset_id: UUID
    kind: Literal["illustrative_photo"]
    alt: str
    title: str
    author: str
    source_url: str
    license_name: str
    license_url: str
    changes: str
    variants: list[ImageVariant]


class QuantityRule(BaseModel):
    min: str
    max: str
    step: str
    reviewed: bool


class ChainLogo(BaseModel):
    asset_id: UUID
    kind: Literal["retail_chain_logo"]
    alt: str
    title: str
    author: str
    source_url: str
    license_name: str
    license_url: str
    changes: str
    trademark_notice: str
    variants: list[ImageVariant]


class RetailChain(BaseModel):
    chain_id: str
    chain_name: str
    logo: ChainLogo | None


class Item(BaseModel):
    item_code: int
    item: str
    unit: str
    item_group: str
    item_category: str
    image: ItemImage | None = None
    quantity_rule: QuantityRule


class District(BaseModel):
    district_id: str
    state: str
    district: str


class Context(BaseModel):
    release_id: UUID
    as_of: date
    rules_version: str


class LocationsResponse(Context):
    states: list[str]
    districts: list[District]
    state_areas: list[District]


class CatalogueItem(Item):
    lowest_price: Decimal | None = Field(gt=0, max_digits=12, decimal_places=2)
    fresh_premise_count: int = Field(ge=0)
    last_observed_on: date | None
    status: Literal["available", "unavailable"]


class Category(BaseModel):
    category: str
    total: int = Field(ge=0)
    item_group: str | None = None


class CatalogueResponse(Context):
    district: District
    max_age_days: int
    q: str
    category: str | None
    total: int
    limit: int
    next_cursor: str | None
    categories: list[Category]
    items: list[CatalogueItem]


class ItemDetailsResponse(Context):
    district: District
    max_age_days: int
    item: CatalogueItem
    available_series: list[Literal["observed_median"]]


class ItemContext(Context):
    item: Item
    district: District
    status: Literal["available", "unavailable"]
    reason: str | None


class StorePrice(BaseModel):
    premise_code: int
    premise: str
    address: str | None
    premise_type: str | None
    price: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    observed_on: date
    age_days: int = Field(ge=0, le=7)
    chain: RetailChain | None = None


class PricesResponse(ItemContext):
    max_age_days: int
    total: int
    limit: int
    offset: int
    prices: list[StorePrice]


class HistoryPoint(BaseModel):
    date: date
    median_price: Decimal | None = Field(default=None, gt=0, max_digits=14, decimal_places=3)
    premise_count: int = Field(ge=0)


class HistoryResponse(ItemContext):
    series_kind: Literal["observed_median"]
    start: date
    end: date
    observed_days: int
    missing_days: int
    points: list[HistoryPoint]


class DailyCoverage(BaseModel):
    date: date
    items: int
    observations: int


class DistrictCoverage(District):
    observed_days: int
    missing_dates: list[date]
    daily_coverage: list[DailyCoverage]


class JobAttempt(BaseModel):
    status: Literal["running", "succeeded", "failed"]
    job_type: str
    started_at: datetime
    finished_at: datetime | None


class Source(BaseModel):
    dataset: str
    month: str
    sha256: str
    retrieved_at_utc: datetime
    url: str


class StatusResponse(Context):
    status: Literal["available", "stale"]
    min_observed_on: date
    max_observed_on: date
    source_age_days: int
    max_age_days: int
    published_at: datetime
    coverage_start: date
    coverage_end: date
    row_count: int
    pilot_quarantined: int
    unresolved_item_rows: int
    missing_observation_dates: list[date]
    forecast_enabled: Literal[False]
    districts: list[DistrictCoverage]
    state_areas: list[District]
    last_successful_job_at: datetime | None
    last_attempt: JobAttempt | None
    sources: list[Source]


class ErrorBody(BaseModel):
    code: str
    message: str


class ErrorResponse(BaseModel):
    error: ErrorBody


class BasketInputLine(BaseModel):
    model_config = ConfigDict(extra="forbid")
    item_code: int = Field(strict=True, gt=0, le=9007199254740991)
    quantity: StrictStr = Field(
        min_length=1, max_length=6, pattern=r"^(?:0|[1-9][0-9]{0,2})(?:\.[0-9]{1,2})?$"
    )
    expected_item: str | None = Field(default=None, min_length=1, max_length=500)
    expected_unit: str | None = Field(default=None, min_length=1, max_length=100)


class NearbyInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    latitude: float = Field(strict=True, ge=-90, le=90, allow_inf_nan=False)
    longitude: float = Field(strict=True, ge=-180, le=180, allow_inf_nan=False)
    radius_km: Literal[3, 5, 10]


class BasketRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    district: str = Field(min_length=1, max_length=80, pattern=r"^[a-zA-Z0-9-]+$")
    as_of: date | None = None
    release_id: UUID | None = None
    items: list[BasketInputLine] = Field(min_length=1, max_length=200)
    limit: int = Field(default=25, strict=True, ge=1, le=100)
    nearby: NearbyInput | None = None


class BasketItemsResponse(BaseModel):
    release_id: UUID
    items: list[Item]


class BasketItem(BaseModel):
    item: Item
    quantity: str


class BasketPriceLine(BaseModel):
    item_code: int
    unit_price: Decimal | None
    line_total: Decimal | None
    observed_on: date | None
    age_days: int | None = Field(ge=0, le=7)


class BasketSummary(BaseModel):
    covered_count: int
    missing_item_codes: list[int]
    total: Decimal | None
    subtotal: Decimal | None
    lines: list[BasketPriceLine]


class BasketStore(BasketSummary):
    premise_code: int
    premise: str
    address: str | None
    premise_type: str | None
    rank: int | None
    chain: RetailChain | None = None
    distance_km: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    estimated_location: bool = False
    directions: "StoreDirections | None" = None


class StoreDirections(BaseModel):
    google_maps: str
    waze: str


class NearbyCoverage(BaseModel):
    origin_latitude: float
    origin_longitude: float
    radius_km: Literal[3, 5, 10]
    district_store_count: int = Field(ge=0)
    verified_location_count: int = Field(ge=0)
    estimated_location_count: int = Field(default=0, ge=0)
    estimated_within_radius_count: int = Field(default=0, ge=0)
    excluded_location_count: int = Field(ge=0)
    within_radius_count: int = Field(ge=0)
    outside_radius_count: int = Field(ge=0)
    distance_method: Literal["great_circle"]
    navigation_available: bool


class StoreLocation(BaseModel):
    premise_code: int
    premise: str
    address: str | None
    latitude: float
    longitude: float
    reviewed_on: date
    precision: Literal["building", "entrance", "approximate"]
    source_name: str
    source_url: str


class StoreLocationsResponse(Context):
    district: District
    total_stores: int = Field(ge=0)
    verified_count: int = Field(ge=0)
    estimated_count: int = Field(default=0, ge=0)
    excluded_count: int = Field(ge=0)
    locations: list[StoreLocation]


class MultiStoreLine(BasketPriceLine):
    premise_code: int | None
    premise: str | None
    chain: RetailChain | None = None


class MultiStoreSummary(BasketSummary):
    status: Literal["complete", "partial", "unavailable"]
    store_count: int
    lines: list[MultiStoreLine]


class BasketResponse(Context):
    nearby: NearbyCoverage | None = None
    basket_rules_version: str
    district: District
    max_age_days: int
    status: Literal["available", "partial", "unavailable"]
    items: list[BasketItem]
    complete_stores: list[BasketStore]
    partial_stores: list[BasketStore]
    complete_count: int
    partial_count: int
    unavailable_count: int
    limit: int
    has_more_complete: bool
    has_more_partial: bool
    multi_store: MultiStoreSummary


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    message: StrictStr = Field(default="", max_length=400)
    language: ChatLanguage = "en"
    district_id: StrictStr | None = Field(
        default=None, min_length=1, max_length=80, pattern=r"^[a-zA-Z0-9-]+$"
    )
    history: list[ChatTurn] = Field(default_factory=list, max_length=4)
    selection: ChatSelection | None = None
    release_id: UUID | None = None
    as_of: date | None = None

    @model_validator(mode="after")
    def require_message_or_selection(self) -> "ChatRequest":
        has_msg = bool(self.message.strip())
        has_sel = bool(
            self.selection
            and (
                self.selection.item_code is not None
                or self.selection.district_id is not None
                or self.selection.category_query is not None
            )
        )
        if not has_msg and not has_sel:
            raise ValueError("Provide a non-empty message or a clarification selection")
        return self


ChatResponse = ChatOutcome
ChatStatusResponse = ChatStatus
