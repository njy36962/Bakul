"""Read queries scoped to one release and one request transaction."""

from datetime import timedelta

from sqlalchemy import and_, func, select

from bakul_core.database import (
    active_release,
    daily_summaries,
    data_releases,
    districts,
    items,
    job_runs,
    observations,
    premises,
)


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

    def history(self, release_id, item_code, district_id, start, end):
        return (
            self.connection.execute(
                select(daily_summaries)
                .where(
                    daily_summaries.c.release_id == release_id,
                    daily_summaries.c.item_code == item_code,
                    daily_summaries.c.district_id == district_id,
                    daily_summaries.c.date.between(start, end),
                )
                .order_by(daily_summaries.c.date)
            )
            .mappings()
            .all()
        )

    def prices(self, release_id, item_code, district_id, as_of, max_age_days, limit, offset):
        latest = (
            select(
                observations.c.premise_code,
                observations.c.date.label("observed_on"),
                observations.c.price,
                func.row_number()
                .over(partition_by=observations.c.premise_code, order_by=observations.c.date.desc())
                .label("position"),
            )
            .where(
                observations.c.release_id == release_id,
                observations.c.item_code == item_code,
                observations.c.date <= as_of,
            )
            .subquery()
        )
        eligible = (
            select(
                latest.c.premise_code,
                latest.c.observed_on,
                latest.c.price,
                premises.c.premise,
                premises.c.address,
                premises.c.premise_type,
            )
            .join(
                premises,
                and_(
                    premises.c.release_id == release_id,
                    premises.c.premise_code == latest.c.premise_code,
                ),
            )
            .where(
                latest.c.position == 1,
                latest.c.observed_on >= as_of - timedelta(days=max_age_days),
                premises.c.district_id == district_id,
            )
        )
        total = self.connection.execute(
            select(func.count()).select_from(eligible.subquery())
        ).scalar_one()
        result = (
            self.connection.execute(
                eligible.order_by(latest.c.price, latest.c.premise_code).limit(limit).offset(offset)
            )
            .mappings()
            .all()
        )
        return result, total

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
                    func.count(func.distinct(daily_summaries.c.item_code)).label("items"),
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
