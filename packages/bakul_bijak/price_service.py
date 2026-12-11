"""Framework-independent price, date, history and availability rules."""

from __future__ import annotations

import base64
import hashlib
import json
from collections import OrderedDict
from datetime import date, timedelta
from threading import Lock

from bakul_bijak.basket import compare, load_quantity_rules, normalize_lines, quantity_rule
from bakul_bijak.brands import read_chains
from bakul_bijak.config import Settings, malaysia_today
from bakul_bijak.media import read_media
from bakul_bijak.nearby import directions, distance_km, locations_for_release
from bakul_bijak.repository import PriceRepository


class ReadError(Exception):
    def __init__(self, code: str, message: str, status_code: int):
        super().__init__(message)
        self.code, self.message, self.status_code = code, message, status_code


def state_areas(districts):
    return [
        {
            "district_id": "state-" + hashlib.sha256(state.encode()).hexdigest()[:20],
            "state": state,
            "district": state,
        }
        for state in sorted({district["state"] for district in districts})
    ]


_COVERAGE_CACHE: OrderedDict[tuple, list[dict]] = OrderedDict()
_COVERAGE_CACHE_LOCK = Lock()
_COVERAGE_CACHE_MAX = 4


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

    def comparison_area(self, release_id, district_id):
        if district_id.startswith("state-"):
            districts = self.repository.district_list(release_id)
            for area in state_areas(districts):
                if area["district_id"] == district_id:
                    return area, [
                        d["district_id"] for d in districts if d["state"] == area["state"]
                    ]
        else:
            district = self.repository.district(release_id, district_id)
            if district is not None:
                return district, [district_id]
        raise ReadError("unknown_district", "Unknown state or district in this release", 404)

    def context(self, item_code, district_id, release_id=None):
        release = self.release(release_id)
        item = self.repository.item(release["id"], item_code)
        if item is None:
            raise ReadError("unknown_item", "Unknown item in this pilot release", 404)
        district, district_ids = self.comparison_area(release["id"], district_id)
        return release, self.with_images([item])[0], district, district_ids

    def with_images(self, records):
        images = read_media(self.repository.connection, records, self.settings.media_base_url)
        rules, _ = load_quantity_rules(self.settings.quantity_rules_path)
        return [
            {
                **dict(row),
                "image": images.get(row["item_code"]),
                "quantity_rule": quantity_rule(row, rules),
            }
            for row in records
        ]

    def store_locations(self, district_id, *, release_id=None):
        release = self.release(release_id)
        district, district_ids = self.comparison_area(release["id"], district_id)
        points, total = locations_for_release(
            self.repository.connection,
            release["id"],
            district_ids,
            self.current_day,
        )
        fields = [
            "premise_code",
            "premise",
            "address",
            "latitude",
            "longitude",
            "reviewed_on",
            "precision",
            "source_name",
            "source_url",
        ]
        return {
            **self.common(release, self.current_day),
            "district": dict(district),
            "total_stores": total,
            "verified_count": sum(p["status"] == "verified" for p in points),
            "estimated_count": sum(p["status"] == "estimated" for p in points),
            "excluded_count": total - len(points),
            "locations": [{k: p[k] for k in fields} for p in points],
        }

    def basket_items(self, release_id, codes):
        release = self.release(release_id)
        records = self.repository.items_by_codes(release["id"], codes)
        return {"release_id": release["id"], "items": self.with_images(records)}

    def compare_basket(
        self, district_id, raw_items, *, as_of=None, release_id=None, limit=25, nearby=None
    ):
        release = self.release(release_id)
        district, district_ids = self.comparison_area(release["id"], district_id)
        as_of = as_of or self.current_day
        if as_of > self.current_day:
            raise ReadError(
                "future_comparison_date", "Comparison date cannot be in the future", 422
            )
        rules, version = load_quantity_rules(self.settings.quantity_rules_path)
        codes = {line["item_code"] for line in raw_items}
        exact_items = {
            item["item_code"]: item for item in self.repository.items_by_codes(release["id"], codes)
        }
        items = normalize_lines(raw_items, exact_items.get, rules, ReadError)
        metadata = self.with_images([line["item"] for line in items])
        items = [{**line, "item": item} for line, item in zip(items, metadata, strict=True)]
        rows, count = self.repository.basket_prices(
            release["id"],
            district_ids,
            as_of,
            self.settings.freshness_days,
            [line["item"]["item_code"] for line in items],
        )
        coverage, distances, point_map = None, {}, {}
        if nearby is not None:
            points, total = locations_for_release(
                self.repository.connection,
                release["id"],
                district_ids,
                self.current_day,
            )
            for p in points:
                distance = distance_km(
                    nearby["latitude"], nearby["longitude"], p["latitude"], p["longitude"]
                )
                if distance <= nearby["radius_km"]:
                    distances[p["premise_code"]] = distance
                    point_map[p["premise_code"]] = p
            current = self.repository.release()
            can_navigate = (
                bool(current) and as_of == self.current_day and current["id"] == release["id"]
            )
            coverage = {
                "origin_latitude": nearby["latitude"],
                "origin_longitude": nearby["longitude"],
                "radius_km": nearby["radius_km"],
                "district_store_count": total,
                "verified_location_count": sum(p["status"] == "verified" for p in points),
                "estimated_location_count": sum(p["status"] == "estimated" for p in points),
                "estimated_within_radius_count": sum(
                    p["status"] == "estimated" for p in point_map.values()
                ),
                "excluded_location_count": total - len(points),
                "within_radius_count": len(distances),
                "outside_radius_count": len(points) - len(distances),
                "distance_method": "great_circle",
                "navigation_available": can_navigate,
            }
            rows = [r for r in rows if r["premise_code"] in distances]
            count = len(distances)
        result = compare(items, rows, as_of, count, limit)
        stores = result["complete_stores"] + result["partial_stores"]
        chosen = result["multi_store"]["lines"]
        codes = {store["premise_code"] for store in stores} | {
            line["premise_code"] for line in chosen if line["premise_code"] is not None
        }
        chains = read_chains(
            self.repository.connection, release["id"], sorted(codes), self.settings.media_base_url
        )
        for store in stores:
            store["chain"] = chains.get(store["premise_code"])
            code = store["premise_code"]
            point = point_map.get(code)
            store["estimated_location"] = bool(point and point["status"] == "estimated")
            store["distance_km"] = round(distances[code], 3) if code in distances else None
            store["directions"] = (
                directions(point["latitude"], point["longitude"])
                if point and point["status"] == "verified" and coverage["navigation_available"]
                else None
            )
        for line in chosen:
            line["chain"] = chains.get(line["premise_code"])
        return {
            **self.common(release, as_of),
            "basket_rules_version": version,
            "district": dict(district),
            "max_age_days": self.settings.freshness_days,
            "nearby": coverage,
            **result,
        }

    def common(self, release, as_of):
        return {
            "release_id": release["id"],
            "as_of": as_of,
            "rules_version": release["rules_version"],
        }

    def locations(self, *, state=None, release_id=None):
        release = self.release(release_id)
        districts = self.repository.district_list(release["id"])
        selected = [dict(d) for d in districts if state is None or d["state"] == state]
        return {
            **self.common(release, self.current_day),
            "states": sorted({d["state"] for d in districts}),
            "districts": selected,
            "state_areas": state_areas(selected),
        }

    def catalogue(
        self,
        district_id,
        *,
        q="",
        category=None,
        as_of=None,
        limit=25,
        cursor=None,
        release_id=None,
    ):
        release = self.release(release_id)
        district, district_ids = self.comparison_area(release["id"], district_id)
        as_of = as_of or self.current_day
        if as_of > self.current_day:
            raise ReadError(
                "future_comparison_date", "Comparison date cannot be in the future", 422
            )
        q = q.strip().lower()
        category = category.strip() if category else None
        # Bind pagination to the exact filters, date and immutable data release.
        binding = hashlib.sha256(
            json.dumps(
                [str(release["id"]), as_of.isoformat(), district_id, q, category],
                ensure_ascii=False,
                separators=(",", ":"),
            ).encode()
        ).hexdigest()
        after = 0
        if cursor:
            try:
                decoded = json.loads(
                    base64.b64decode(
                        cursor + "=" * (-len(cursor) % 4),
                        altchars=b"-_",
                        validate=True,
                    )
                )
                if (
                    set(decoded) != {"v", "binding", "after"}
                    or decoded["v"] != 1
                    or decoded["binding"] != binding
                    or type(decoded["after"]) is not int
                    or not 0 < decoded["after"] <= 2**63 - 1
                ):
                    raise ValueError
                after = decoded["after"]
            except (ValueError, TypeError, KeyError):
                raise ReadError(
                    "invalid_cursor",
                    "Restart the search after changing its filters or release",
                    422,
                ) from None
        rows, total, categories = self.repository.catalogue(
            release["id"],
            district_ids,
            as_of,
            self.settings.freshness_days,
            q,
            category,
            after,
            limit,
        )
        next_cursor = None
        if len(rows) > limit:
            next_cursor = (
                base64.urlsafe_b64encode(
                    json.dumps(
                        {
                            "v": 1,
                            "binding": binding,
                            "after": rows[limit - 1]["item_code"],
                        },
                        separators=(",", ":"),
                    ).encode()
                )
                .decode()
                .rstrip("=")
            )
        return {
            **self.common(release, as_of),
            "district": dict(district),
            "max_age_days": self.settings.freshness_days,
            "q": q,
            "category": category,
            "total": total,
            "limit": limit,
            "next_cursor": next_cursor,
            "categories": [dict(c) for c in categories],
            "items": [
                {
                    **dict(row),
                    "status": "available" if row["fresh_premise_count"] else "unavailable",
                }
                for row in self.with_images(rows[:limit])
            ],
        }

    def item_details(self, item_code, district_id, *, as_of=None, release_id=None):
        release, _, district, district_ids = self.context(item_code, district_id, release_id)
        as_of = as_of or self.current_day
        if as_of > self.current_day:
            raise ReadError(
                "future_comparison_date", "Comparison date cannot be in the future", 422
            )
        rows, _, _ = self.repository.catalogue(
            release["id"],
            district_ids,
            as_of,
            self.settings.freshness_days,
            "",
            None,
            0,
            1,
            item_code=item_code,
        )
        row = self.with_images(rows)[0]
        return {
            **self.common(release, as_of),
            "district": dict(district),
            "max_age_days": self.settings.freshness_days,
            "item": {
                **dict(row),
                "status": "available" if row["fresh_premise_count"] else "unavailable",
            },
            "available_series": ["observed_median"],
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
        sort="lowest",
    ):
        release, item, district, district_ids = self.context(item_code, district_id, release_id)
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
            release["id"], item_code, district_ids, as_of, age, limit, offset, sort=sort
        )
        chains = read_chains(
            self.repository.connection,
            release["id"],
            [row["premise_code"] for row in result],
            self.settings.media_base_url,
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
                {
                    **dict(row),
                    "age_days": (as_of - row["observed_on"]).days,
                    "chain": chains.get(row["premise_code"]),
                }
                for row in result
            ],
        }

    def price_median(
        self, item_code, district_id, *, as_of=None, max_age_days=None, release_id=None
    ):
        release, _, _, district_ids = self.context(item_code, district_id, release_id)
        as_of = as_of or self.current_day
        if as_of > self.current_day:
            raise ReadError(
                "future_comparison_date", "Comparison date cannot be in the future", 422
            )
        age = self.settings.freshness_days if max_age_days is None else max_age_days
        return self.repository.price_median(release["id"], item_code, district_ids, as_of, age)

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
        release, item, district, district_ids = self.context(item_code, district_id, release_id)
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
            for r in self.repository.history(release["id"], item_code, district_ids, start, end)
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

    def status(self, release_id=None, *, include_daily=True):
        release = self.release(release_id)
        today = self.current_day
        manifest = release["manifest"]
        coverage_start = date.fromisoformat(
            min(s["month"] for s in manifest["sources"] if s["dataset"] == "pricecatcher") + "-01"
        )
        if not include_daily:
            coverage = [
                {
                    **dict(district),
                    "observed_days": 0,
                    "missing_dates": [],
                    "daily_coverage": [],
                }
                for district in self.repository.district_list(release["id"])
            ]
        else:
            cache_key = (
                str(release["id"]),
                int(release["row_count"]),
                release["published_at"].isoformat(),
                coverage_start.isoformat(),
                release["max_observed_on"].isoformat(),
            )
            with _COVERAGE_CACHE_LOCK:
                cached = _COVERAGE_CACHE.get(cache_key)
                if cached is not None:
                    _COVERAGE_CACHE.move_to_end(cache_key)
            if cached is not None:
                coverage = cached
            else:
                by_district: dict[str, list[dict]] = {}
                for row in self.repository.coverage_all(release["id"]):
                    by_district.setdefault(row["district_id"], []).append(
                        {
                            "date": row["date"],
                            "items": row["items"],
                            "observations": row["observations"],
                        }
                    )
                all_dates = [
                    coverage_start + timedelta(days=i)
                    for i in range((release["max_observed_on"] - coverage_start).days + 1)
                ]
                coverage = []
                for district in self.repository.district_list(release["id"]):
                    records = by_district.get(district["district_id"], [])
                    observed = {r["date"] for r in records}
                    missing = [d for d in all_dates if d not in observed]
                    coverage.append(
                        {
                            **dict(district),
                            "observed_days": len(observed),
                            "missing_dates": missing,
                            "daily_coverage": records,
                        }
                    )
                with _COVERAGE_CACHE_LOCK:
                    _COVERAGE_CACHE[cache_key] = coverage
                    _COVERAGE_CACHE.move_to_end(cache_key)
                    while len(_COVERAGE_CACHE) > _COVERAGE_CACHE_MAX:
                        _COVERAGE_CACHE.popitem(last=False)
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
            "state_areas": state_areas(coverage),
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
