"""Framework-independent price, date, history and availability rules."""

from __future__ import annotations

from datetime import date, timedelta

from bakul_core.config import Settings, malaysia_today
from bakul_core.repository import PriceRepository


class ReadError(Exception):
    def __init__(self, code: str, message: str, status_code: int):
        super().__init__(message)
        self.code, self.message, self.status_code = code, message, status_code


class PriceService:
    def __init__(self, repository: PriceRepository, settings: Settings, today=malaysia_today):
        self.repository, self.settings = repository, settings
        self.current_day = today()

    def release(self, release_id=None):
        release = self.repository.release(release_id)
        if release is None:
            if release_id:
                raise ReadError("unknown_release", "Unknown published release", 404)
            raise ReadError("dataset_unavailable", "No published dataset is available", 503)
        return release

    def context(self, item_code, district_id, release_id=None):
        release = self.release(release_id)
        item = self.repository.item(release["id"], item_code)
        district = self.repository.district(release["id"], district_id)
        if item is None:
            raise ReadError("unknown_item", "Unknown item in this pilot release", 404)
        if district is None:
            raise ReadError("unknown_district", "Unknown pilot district", 404)
        return release, item, district

    def common(self, release, as_of):
        return {
            "release_id": release["id"],
            "as_of": as_of,
            "rules_version": release["rules_version"],
        }

    def prices(
        self,
        item_code,
        district_id,
        *,
        as_of=None,
        max_age_days=None,
        limit=25,
        offset=0,
        release_id=None,
    ):
        release, item, district = self.context(item_code, district_id, release_id)
        as_of = as_of or self.current_day
        if as_of > self.current_day:
            raise ReadError(
                "future_comparison_date", "Comparison date cannot be in the future", 422
            )
        age = self.settings.freshness_days if max_age_days is None else max_age_days
        if not 0 <= age <= self.settings.freshness_days:
            raise ReadError(
                "invalid_freshness", "Freshness may only tighten the configured limit", 422
            )
        result, total = self.repository.prices(
            release["id"], item_code, district_id, as_of, age, limit, offset
        )
        return {
            **self.common(release, as_of),
            "item": dict(item),
            "district": dict(district),
            "status": "available" if total else "unavailable",
            "reason": None if total else "no_fresh_observations",
            "max_age_days": age,
            "total": total,
            "limit": limit,
            "offset": offset,
            "prices": [
                {**dict(row), "age_days": (as_of - row["observed_on"]).days} for row in result
            ],
        }

    def history(
        self,
        item_code,
        district_id,
        *,
        start=None,
        end=None,
        series_kind="observed_median",
        release_id=None,
    ):
        release, item, district = self.context(item_code, district_id, release_id)
        if series_kind != "observed_median":
            raise ReadError("unsupported_series", "Forecast panel history is not available", 422)
        end = end or self.current_day
        start = start or (
            max(release["min_observed_on"], end - timedelta(days=29))
            if end >= release["min_observed_on"]
            else end - timedelta(days=29)
        )
        if (
            start > end
            or end > self.current_day
            or (end - start).days + 1 > self.settings.max_history_days
        ):
            raise ReadError(
                "invalid_history_range",
                "History dates must be ordered, bounded and not future",
                422,
            )
        records = {
            r["date"]: r
            for r in self.repository.history(release["id"], item_code, district_id, start, end)
        }
        points = []
        for n in range((end - start).days + 1):
            day = start + timedelta(days=n)
            row = records.get(day)
            points.append(
                {
                    "date": day,
                    "median_price": row["median_price"] if row else None,
                    "premise_count": row["premise_count"] if row else 0,
                }
            )
        return {
            **self.common(release, self.current_day),
            "item": dict(item),
            "district": dict(district),
            "status": "available" if records else "unavailable",
            "reason": None if records else "no_observations_in_range",
            "series_kind": series_kind,
            "start": start,
            "end": end,
            "points": points,
            "observed_days": len(records),
            "missing_days": len(points) - len(records),
        }

    def status(self):
        release = self.release()
        today = self.current_day
        manifest = release["manifest"]
        coverage_start = date.fromisoformat(
            min(s["month"] for s in manifest["sources"] if s["dataset"] == "pricecatcher") + "-01"
        )
        coverage = []
        for district in self.repository.district_list(release["id"]):
            records = self.repository.coverage(release["id"], district["district_id"])
            observed = {r["date"] for r in records}
            missing = [
                coverage_start + timedelta(days=i)
                for i in range((release["max_observed_on"] - coverage_start).days + 1)
                if coverage_start + timedelta(days=i) not in observed
            ]
            coverage.append(
                {
                    **dict(district),
                    "observed_days": len(observed),
                    "missing_dates": missing,
                    "daily_coverage": [dict(r) for r in records],
                }
            )
        last = self.repository.last_job()
        successful = self.repository.last_job("succeeded")
        age = (today - release["max_observed_on"]).days
        return {
            **self.common(release, today),
            "status": "stale" if age > self.settings.freshness_days else "available",
            "min_observed_on": release["min_observed_on"],
            "max_observed_on": release["max_observed_on"],
            "source_age_days": age,
            "max_age_days": self.settings.freshness_days,
            "published_at": release["published_at"],
            "row_count": release["row_count"],
            "coverage_start": coverage_start,
            "coverage_end": release["max_observed_on"],
            "pilot_quarantined": manifest["counts"]["pilot_quarantined"],
            "unresolved_item_rows": manifest["quality"]["unresolved_item_rows"],
            "missing_observation_dates": manifest["missing_observation_dates"],
            "forecast_enabled": False,
            "districts": coverage,
            "last_successful_job_at": successful["finished_at"] if successful else None,
            "last_attempt": (
                {
                    "status": last["status"],
                    "job_type": last["job_type"],
                    "started_at": last["started_at"],
                    "finished_at": last["finished_at"],
                }
                if last
                else None
            ),
            "sources": [
                {
                    "dataset": s["dataset"],
                    "month": s["month"],
                    "sha256": s["sha256"],
                    "retrieved_at_utc": s["retrieved_at_utc"],
                    "url": s["url"],
                }
                for s in manifest["sources"]
            ],
        }
