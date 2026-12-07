"""Verified branch geometry for basket filtering; no shopper-location persistence."""

import math
from urllib.parse import urlencode

from sqlalchemy import select

from bakul_bijak.database import active_release, premises
from bakul_bijak.store_locations import read_locations


def distance_km(latitude, longitude, target_latitude, target_longitude):
    """Mean-Earth-radius haversine distance; callers filter before display rounding."""
    lat1, lon1, lat2, lon2 = map(
        math.radians,
        map(
            float,
            (
                latitude,
                longitude,
                target_latitude,
                target_longitude,
            ),
        ),
    )
    a = (
        math.sin((lat2 - lat1) / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    )
    return 6371.0088 * 2 * math.asin(math.sqrt(min(1.0, max(0.0, a))))


def locations_for_release(connection, release_id, district_ids, today):
    branches = (
        connection.execute(
            select(premises)
            .where(
                premises.c.release_id == release_id,
                premises.c.district_id.in_(district_ids),
            )
            .order_by(premises.c.premise_code)
        )
        .mappings()
        .all()
    )
    codes = [r["premise_code"] for r in branches]
    active = connection.scalar(select(active_release.c.release_id))
    if active is None:
        return [], len(branches)
    requested = read_locations(connection, release_id, codes, today=today)
    current = (
        requested
        if active == release_id
        else read_locations(connection, active, codes, today=today)
    )
    # Both requested and active identities must still agree with the current review.
    return [
        dict(branch) | requested[branch["premise_code"]]
        for branch in branches
        if branch["premise_code"] in requested and branch["premise_code"] in current
    ], len(branches)


def directions(latitude, longitude):
    destination = f"{latitude},{longitude}"
    return {
        "google_maps": "https://www.google.com/maps/dir/?"
        + urlencode(
            {
                "api": 1,
                "destination": destination,
            }
        ),
        "waze": "https://waze.com/ul?"
        + urlencode(
            {
                "ll": destination,
                "navigate": "yes",
            }
        ),
    }
