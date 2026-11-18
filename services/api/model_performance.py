"""Bounded aggregate-only performance reader, independent of the price database."""

import hashlib
import json
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Literal, Self
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from bakul_core.price_service import ReadError

MAX_BYTES = 2 * 1024 * 1024
Count = Annotated[int, Field(strict=True, ge=0, le=9007199254740991)]
Metric = Annotated[Decimal, Field(ge=0, allow_inf_nan=False)]
Identity = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]


class PerformanceSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="BAKUL_", env_file=".env", extra="ignore")
    model_performance_path: Path = Path("data/public/model-performance.json")


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Counts(StrictModel):
    planned: Count
    elapsed: Count
    pending_targets: Count
    issued: Count
    lightgbm_predicted: Count
    persistence_predicted: Count
    observed_elapsed: Count
    missing_elapsed_targets: Count
    common_scored: Count

    @model_validator(mode="after")
    def consistent(self) -> Self:
        if (
            self.planned != self.elapsed + self.pending_targets
            or self.elapsed != self.observed_elapsed + self.missing_elapsed_targets
            or self.issued > self.planned
            or max(self.lightgbm_predicted, self.persistence_predicted) > self.issued
            or self.common_scored
            > min(self.observed_elapsed, self.lightgbm_predicted, self.persistence_predicted)
        ):
            raise ValueError("Inconsistent performance support")
        return self


class Group(Counts):
    district_id: str = Field(min_length=1, max_length=80, pattern=r"^[a-zA-Z0-9-]+$")
    state: str = Field(min_length=1, max_length=100)
    district: str = Field(min_length=1, max_length=100)
    item_code: int = Field(strict=True, gt=0)
    item: str = Field(min_length=1, max_length=500)
    unit: str = Field(min_length=1, max_length=100)
    model_horizon: int = Field(strict=True, ge=2, le=7)
    lightgbm_mae: Metric | None
    persistence_mae: Metric | None
    mase_common_n: Count
    lightgbm_mase: Metric | None
    persistence_mase: Metric | None

    @model_validator(mode="after")
    def supported(self) -> Self:
        if self.mase_common_n > self.common_scored:
            raise ValueError("MASE support exceeds common tasks")
        for support, a, b in (
            (self.common_scored, self.lightgbm_mae, self.persistence_mae),
            (self.mase_common_n, self.lightgbm_mase, self.persistence_mase),
        ):
            if (a is not None) != bool(support) or (b is not None) != bool(support):
                raise ValueError("Unsupported performance metric")
        return self


class ReportMetadata(StrictModel):
    score_id: Identity
    campaign_id: Identity
    model_run_id: Identity
    scored_at: datetime
    observation_cutoff: date
    calendar_completed_through: date
    target_start: date
    target_end: date
    performance_state: Literal[
        "awaiting_completed_targets", "collecting", "window_elapsed_with_reported_gaps"
    ]
    final_window_elapsed: bool
    forecast_enabled: Literal[False]
    recommended_method: Literal["persistence"]
    promotion_status: Literal["not_approved"]
    minimum_relative_mae_improvement: Metric = Field(le=1)
    series_kind: Literal["fixed_store_panel_median"]
    aggregation: Literal["macro_item_district_horizon_common"]
    missing_issuance_days: list[date] = Field(max_length=100)
    pending_issuance_days: list[date] = Field(max_length=100)

    @model_validator(mode="after")
    def chronology(self) -> Self:
        if (
            self.scored_at.utcoffset() is None
            or self.target_end < self.target_start
            or self.observation_cutoff > self.calendar_completed_through
            or self.calendar_completed_through
            != self.scored_at.astimezone(ZoneInfo("Asia/Kuala_Lumpur")).date() - timedelta(days=1)
            or self.final_window_elapsed != (self.observation_cutoff >= self.target_end)
        ):
            raise ValueError("Inconsistent evaluation dates")
        return self


class PreparedReport(ReportMetadata):
    groups: list[Group] = Field(min_length=1, max_length=1200)

    @model_validator(mode="after")
    def identities(self) -> Self:
        keys, items, districts = set(), {}, {}
        for group in self.groups:
            key = group.district_id, group.item_code, group.model_horizon
            item = group.item, group.unit
            district = group.state, group.district
            if (
                key in keys
                or items.get(group.item_code, item) != item
                or districts.get(group.district_id, district) != district
            ):
                raise ValueError("Conflicting performance identity")
            keys.add(key)
            items[group.item_code], districts[group.district_id] = item, district
        state = (
            "awaiting_completed_targets"
            if not sum(g.elapsed for g in self.groups)
            else "window_elapsed_with_reported_gaps"
            if self.final_window_elapsed
            else "collecting"
        )
        if self.performance_state != state or (
            self.observation_cutoff < self.target_start
            and any(g.observed_elapsed for g in self.groups)
        ):
            raise ValueError("Evaluation state differs from completed support")
        return self


def report_digest(report: PreparedReport) -> str:
    encoded = json.dumps(
        report.model_dump(mode="json"), sort_keys=True, separators=(",", ":"), ensure_ascii=True
    ).encode()
    return hashlib.sha256(encoded).hexdigest()


class Snapshot(StrictModel):
    report_id: Identity
    report: PreparedReport

    @model_validator(mode="after")
    def integrity(self) -> Self:
        if self.report_id != report_digest(self.report):
            raise ValueError("Performance snapshot checksum differs")
        return self


class Aggregate(Counts):
    supported_groups: Count
    mase_supported_groups: Count
    mase_common_n: Count
    lightgbm_macro_mae: Metric | None
    persistence_macro_mae: Metric | None
    lightgbm_macro_mase: Metric | None
    persistence_macro_mase: Metric | None
    relative_mae_improvement_pct: Decimal | None = Field(allow_inf_nan=False)


class ItemAggregate(Aggregate):
    item_code: int
    item: str
    unit: str


class DistrictAggregate(Aggregate):
    district_id: str
    state: str
    district: str


class HorizonAggregate(Aggregate):
    model_horizon: int
    days_ahead_at_issuance: int


class Scope(StrictModel):
    item_code: int | None
    district_id: str | None


class PublicReport(ReportMetadata):
    report_id: Identity
    scope: Scope
    overall: Aggregate
    by_item: list[ItemAggregate]
    by_district: list[DistrictAggregate]
    by_horizon: list[HorizonAggregate]


class PerformanceResponse(StrictModel):
    as_of: date
    status: Literal["available", "unavailable"]
    reason: Literal["not_published"] | None
    forecast_enabled: Literal[False]
    report: PublicReport | None


def aggregate(groups: list[Group]) -> dict:
    def mean(field):
        values = [getattr(g, field) for g in groups if getattr(g, field) is not None]
        return sum(values, Decimal(0)) / len(values) if values else None

    model, baseline = mean("lightgbm_mae"), mean("persistence_mae")
    return {
        **{field: sum(getattr(g, field) for g in groups) for field in Counts.model_fields},
        "supported_groups": sum(g.common_scored > 0 for g in groups),
        "mase_supported_groups": sum(g.mase_common_n > 0 for g in groups),
        "mase_common_n": sum(g.mase_common_n for g in groups),
        "lightgbm_macro_mae": model,
        "persistence_macro_mae": baseline,
        "lightgbm_macro_mase": mean("lightgbm_mase"),
        "persistence_macro_mase": mean("persistence_mase"),
        "relative_mae_improvement_pct": (baseline - model) / baseline * 100
        if baseline is not None and baseline > 0
        else None,
    }


def read_performance(path: Path, today: date, *, district=None, item_code=None):
    try:
        with path.open("rb") as stream:
            content = stream.read(MAX_BYTES + 1)
        if len(content) > MAX_BYTES:
            raise ValueError("Oversized performance snapshot")
        snapshot = Snapshot.model_validate_json(content)
        report = snapshot.report
        if report.calendar_completed_through >= today or report.scored_at > datetime.now(UTC):
            raise ValueError("Future performance snapshot")
    except FileNotFoundError:
        return PerformanceResponse(
            as_of=today,
            status="unavailable",
            reason="not_published",
            forecast_enabled=False,
            report=None,
        )
    except (OSError, ValueError) as error:
        raise ReadError(
            "performance_unavailable", "Model-performance results are temporarily unavailable", 503
        ) from error
    groups = [
        g
        for g in report.groups
        if (district is None or g.district_id == district)
        and (item_code is None or g.item_code == item_code)
    ]
    if not groups:
        raise ReadError("performance_scope_not_found", "No evaluation for this exact scope", 404)

    def breakdown(field, labels):
        rows = []
        for value in sorted({getattr(g, field) for g in groups}):
            subset = [g for g in groups if getattr(g, field) == value]
            row = {label: getattr(subset[0], label) for label in labels} | aggregate(subset)
            if field == "model_horizon":
                row["days_ahead_at_issuance"] = value - 1
            rows.append(row)
        return rows

    return PerformanceResponse(
        as_of=today,
        status="available",
        reason=None,
        forecast_enabled=False,
        report=PublicReport(
            **report.model_dump(exclude={"groups"}),
            report_id=snapshot.report_id,
            scope=Scope(item_code=item_code, district_id=district),
            overall=aggregate(groups),
            by_item=breakdown("item_code", ("item_code", "item", "unit")),
            by_district=breakdown("district_id", ("district_id", "state", "district")),
            by_horizon=breakdown("model_horizon", ("model_horizon",)),
        ),
    )
