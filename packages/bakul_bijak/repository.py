"""Read queries scoped to one release and one request transaction."""

import json
from datetime import date
from functools import cache
from pathlib import Path

from sqlalchemy import Numeric, String, and_, case, cast, func, or_, select, tuple_

from bakul_bijak.database import (
    active_release,
    daily_summaries,
    data_releases,
    districts,
    items,
    job_runs,
    observations,
    premises,
)


@cache
def item_translations():
    path = Path(__file__).resolve().parents[2] / "configs/item_translations.json"
    return json.loads(path.read_text(encoding="utf-8"))


class PriceRepository:
    def __init__(self, connection):
        self.connection = connection

    def release(self, release_id=None):
        query = select(data_releases)
        if release_id:
            query = query.where(data_releases.c.id == release_id)
        else:
            query = query.join(active_release, active_release.c.release_id == data_releases.c.id)
        return self.connection.execute(query).mappings().one_or_none()

    def item(self, release_id, item_code):
        return (
            self.connection.execute(
                select(items).where(
                    items.c.release_id == release_id, items.c.item_code == item_code
                )
            )
            .mappings()
            .one_or_none()
        )

    def items_by_codes(self, release_id, codes):
        query = (
            select(items)
            .where(items.c.release_id == release_id, items.c.item_code.in_(codes))
            .order_by(items.c.item_code)
        )
        return self.connection.execute(query).mappings().all()

    def all_items(self, release_id):
        query = select(items).where(items.c.release_id == release_id).order_by(items.c.item_code)
        return self.connection.execute(query).mappings().all()

    def district(self, release_id, district_id):
        return (
            self.connection.execute(
                select(districts).where(
                    districts.c.release_id == release_id, districts.c.district_id == district_id
                )
            )
            .mappings()
            .one_or_none()
        )

    def district_list(self, release_id):
        return (
            self.connection.execute(
                select(districts)
                .where(districts.c.release_id == release_id)
                .order_by(districts.c.district_id)
            )
            .mappings()
            .all()
        )

    def history(self, release_id, item_code, district_ids, start, end):
        if len(district_ids) == 1:
            query = select(daily_summaries).where(
                daily_summaries.c.release_id == release_id,
                daily_summaries.c.item_code == item_code,
                daily_summaries.c.district_id == district_ids[0],
                daily_summaries.c.date.between(start, end),
            )
        else:
            # A state's median comes from its individual observations.
            query = (
                select(
                    observations.c.date,
                    cast(
                        func.percentile_cont(0.5).within_group(observations.c.price), Numeric(14, 3)
                    ).label("median_price"),
                    func.count().label("premise_count"),
                )
                .join(
                    premises,
                    and_(
                        premises.c.release_id == observations.c.release_id,
                        premises.c.premise_code == observations.c.premise_code,
                    ),
                )
                .where(
                    observations.c.release_id == release_id,
                    observations.c.item_code == item_code,
                    observations.c.date.between(start, end),
                    premises.c.district_id.in_(district_ids),
                )
                .group_by(observations.c.date)
            )
        return self.connection.execute(query.order_by("date")).mappings().all()

    def basket_prices(self, release_id, district_ids, as_of, max_age_days, codes):
        eligible = self.eligible_prices(
            release_id, district_ids, as_of, max_age_days, item_codes=codes
        ).subquery()
        rows = self.connection.execute(select(eligible)).mappings().all()
        count = self.connection.execute(
            select(func.count())
            .select_from(premises)
            .where(premises.c.release_id == release_id, premises.c.district_id.in_(district_ids))
        ).scalar_one()
        return rows, count

    def prices(
        self,
        release_id,
        item_code,
        district_ids,
        as_of,
        max_age_days,
        limit,
        offset,
        *,
        sort="lowest",
    ):
        eligible = self.eligible_prices(
            release_id, district_ids, as_of, max_age_days, item_code
        ).subquery()
        total = self.connection.execute(select(func.count()).select_from(eligible)).scalar_one()
        price_order = eligible.c.price.desc() if sort == "highest" else eligible.c.price.asc()
        result = (
            self.connection.execute(
                select(eligible)
                .order_by(price_order, eligible.c.premise_code.asc())
                .limit(limit)
                .offset(offset)
            )
            .mappings()
            .all()
        )
        return result, total

    def price_median(self, release_id, item_code, district_ids, as_of, max_age_days):
        eligible = self.eligible_prices(
            release_id, district_ids, as_of, max_age_days, item_code
        ).subquery()
        return self.connection.execute(
            select(
                cast(
                    func.percentile_cont(0.5).within_group(eligible.c.price),
                    Numeric(14, 3),
                ).label("median_price")
            )
        ).scalar_one_or_none()

    def eligible_prices(
        self, release_id, district_ids, as_of, max_age_days, item_code=None, item_codes=None
    ):
        """One latest eligible observation per exact item/premise, shared by discovery."""
        earliest = date.fromordinal(max(1, as_of.toordinal() - max_age_days))
        query = (
            select(
                observations.c.item_code,
                observations.c.premise_code,
                observations.c.date.label("observed_on"),
                observations.c.price,
                premises.c.premise,
                premises.c.address,
                premises.c.premise_type,
            )
            .distinct(observations.c.item_code, observations.c.premise_code)
            .join(
                premises,
                and_(
                    premises.c.release_id == observations.c.release_id,
                    premises.c.premise_code == observations.c.premise_code,
                ),
            )
            .where(
                observations.c.release_id == release_id,
                observations.c.date.between(earliest, as_of),
                premises.c.district_id.in_(district_ids),
            )
            .order_by(
                observations.c.item_code,
                observations.c.premise_code,
                observations.c.date.desc(),
            )
        )
        if item_code is not None:
            query = query.where(observations.c.item_code == item_code)
        if item_codes is not None:
            query = query.where(observations.c.item_code.in_(item_codes))
        return query

    def catalogue(
        self,
        release_id,
        district_ids,
        as_of,
        max_age_days,
        q,
        category,
        after,
        limit,
        *,
        item_code=None,
    ):
        categories = (
            self.connection.execute(
                select(
                    items.c.item_category.label("category"),
                    func.count().label("total"),
                    case(
                        (
                            func.min(items.c.item_group) == func.max(items.c.item_group),
                            func.min(items.c.item_group),
                        ),
                    ).label("item_group"),
                )
                .where(items.c.release_id == release_id)
                .group_by(items.c.item_category)
                .order_by(items.c.item_category)
            )
            .mappings()
            .all()
        )
        filtered_items = select(items).where(items.c.release_id == release_id)
        if q:
            english_matches = [
                (entry["item_code"], entry["item"], entry["unit"])
                for entry in item_translations()
                if q in entry["en"].lower()
            ]
            matches = [
                items.c.item.icontains(q, autoescape=True),
                cast(items.c.item_code, String).icontains(q, autoescape=True),
            ]
            if english_matches:
                matches.append(
                    tuple_(items.c.item_code, items.c.item, items.c.unit).in_(english_matches)
                )
            filtered_items = filtered_items.where(or_(*matches))
        if category:
            filtered_items = filtered_items.where(items.c.item_category == category)
        if item_code is not None:
            filtered_items = filtered_items.where(items.c.item_code == item_code)
        total = self.connection.execute(
            select(func.count()).select_from(filtered_items.subquery())
        ).scalar_one()
        page_items = (
            self.connection.execute(
                filtered_items.where(items.c.item_code > after)
                .order_by(items.c.item_code)
                .limit(limit + 1)
            )
            .mappings()
            .all()
        )
        if not page_items:
            return [], total, categories

        page_codes = [row["item_code"] for row in page_items]
        eligible = self.eligible_prices(
            release_id, district_ids, as_of, max_age_days, item_codes=page_codes
        ).subquery()
        fresh_rows = (
            self.connection.execute(
                select(
                    eligible.c.item_code,
                    func.min(eligible.c.price).label("lowest_price"),
                    func.count().label("fresh_premise_count"),
                    func.max(eligible.c.observed_on).label("last_observed_on"),
                ).group_by(eligible.c.item_code)
            )
            .mappings()
            .all()
        )
        fresh_map = {row["item_code"]: row for row in fresh_rows}
        missing_codes = [code for code in page_codes if code not in fresh_map]
        last_map = {}
        if missing_codes:
            last_rows = (
                self.connection.execute(
                    select(
                        observations.c.item_code,
                        func.max(observations.c.date).label("last_observed_on"),
                    )
                    .join(
                        premises,
                        and_(
                            premises.c.release_id == observations.c.release_id,
                            premises.c.premise_code == observations.c.premise_code,
                        ),
                    )
                    .where(
                        observations.c.release_id == release_id,
                        observations.c.date <= as_of,
                        observations.c.item_code.in_(missing_codes),
                        premises.c.district_id.in_(district_ids),
                    )
                    .group_by(observations.c.item_code)
                )
                .mappings()
                .all()
            )
            last_map = {row["item_code"]: row["last_observed_on"] for row in last_rows}

        rows = []
        for item in page_items:
            code = item["item_code"]
            fresh_row = fresh_map.get(code)
            rows.append(
                {
                    **dict(item),
                    "lowest_price": fresh_row["lowest_price"] if fresh_row else None,
                    "fresh_premise_count": fresh_row["fresh_premise_count"] if fresh_row else 0,
                    "last_observed_on": (
                        fresh_row["last_observed_on"] if fresh_row else last_map.get(code)
                    ),
                }
            )
        return rows, total, categories

    def last_job(self, status=None):
        query = select(job_runs)
        if status:
            query = query.where(job_runs.c.status == status)
        return (
            self.connection.execute(query.order_by(job_runs.c.started_at.desc()).limit(1))
            .mappings()
            .one_or_none()
        )

    def coverage(self, release_id, district_id):
        result = (
            self.connection.execute(
                select(
                    daily_summaries.c.date,
                    func.count().label("items"),
                    func.sum(daily_summaries.c.premise_count).label("observations"),
                )
                .where(
                    daily_summaries.c.release_id == release_id,
                    daily_summaries.c.district_id == district_id,
                )
                .group_by(daily_summaries.c.date)
                .order_by(daily_summaries.c.date)
            )
            .mappings()
            .all()
        )
        return result

    def coverage_all(self, release_id):
        return (
            self.connection.execute(
                select(
                    daily_summaries.c.district_id,
                    daily_summaries.c.date,
                    func.count().label("items"),
                    func.sum(daily_summaries.c.premise_count).label("observations"),
                )
                .where(daily_summaries.c.release_id == release_id)
                .group_by(daily_summaries.c.district_id, daily_summaries.c.date)
                .order_by(daily_summaries.c.district_id, daily_summaries.c.date)
            )
            .mappings()
            .all()
        )
