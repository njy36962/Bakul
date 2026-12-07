"""Offline reviewed coordinates, immutable decision history and guarded batch reads."""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit
from uuid import NAMESPACE_URL, UUID, uuid5

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator
from sqlalchemy import insert, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert

from bakul_bijak.config import Settings, malaysia_today
from bakul_bijak.database import (
    active_release,
    make_engine,
    premise_location_reviews,
    premise_locations,
    premises,
)

REVIEW_DAYS = 180
IMPORT_LOCK = 2047032219
USABLE_STATUSES = {"verified", "estimated"}


class LocationReview(BaseModel):
    model_config = ConfigDict(extra="forbid")
    premise_code: int = Field(strict=True, gt=0)
    reviewed_release_id: UUID
    expected_premise: str = Field(min_length=1, max_length=1000)
    expected_address: str | None = Field(max_length=2000)
    expected_district_id: str = Field(min_length=1, max_length=80)
    supersedes_review_id: UUID | None = None
    status: Literal["pending", "verified", "estimated", "rejected"]
    latitude: Decimal | None = Field(
        default=None, ge=0, le=8, decimal_places=6, allow_inf_nan=False
    )
    longitude: Decimal | None = Field(
        default=None, ge=99, le=120, decimal_places=6, allow_inf_nan=False
    )
    precision: Literal["unknown", "postcode", "street", "building", "entrance", "approximate"] = (
        "unknown"
    )
    source_name: str | None = Field(default=None, min_length=1, max_length=200)
    source_url: str | None = Field(default=None, max_length=2000)
    evidence_sha256: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    reviewed_by: str | None = Field(default=None, min_length=1, max_length=200)
    reviewed_on: date | None = None
    review_note: str = Field(min_length=1, max_length=3000)

    @field_validator("review_note", "reviewed_by", "source_name")
    @classmethod
    def nonblank(cls, value):
        if value is not None and not value.strip():
            raise ValueError("Review metadata must not be blank")
        return value

    @field_validator("source_url")
    @classmethod
    def safe_url(cls, value):
        if value is not None:
            parsed = urlsplit(value)
            if (
                parsed.scheme != "https"
                or not parsed.hostname
                or parsed.username
                or parsed.password
            ):
                raise ValueError("Evidence URL must be public HTTPS without credentials")
        return value

    @model_validator(mode="after")
    def reviewed_coordinates(self):
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError("Coordinates must be a complete pair")
        if self.reviewed_on and self.reviewed_on > malaysia_today():
            raise ValueError("Review date cannot be in the future")
        if bool(self.reviewed_by) != bool(self.reviewed_on):
            raise ValueError("Reviewer and review date must be provided together")
        if self.status in USABLE_STATUSES | {"rejected"} and not self.reviewed_by:
            raise ValueError("A review decision needs a reviewer and date")
        if self.evidence_sha256 and not (self.source_name and self.source_url):
            raise ValueError("Evidence hash needs source identity")
        if self.status in USABLE_STATUSES and not (
            self.latitude is not None
            and self.source_name
            and self.source_url
            and self.evidence_sha256
            and self.expected_address
            and self.expected_address.strip()
        ):
            raise ValueError(
                "Usable locations need coordinate evidence and an exact source address"
            )
        if self.status == "verified" and self.precision not in {"building", "entrance"}:
            raise ValueError("Verified locations need building or entrance precision")
        if self.status == "estimated" and self.precision != "approximate":
            raise ValueError("Estimated locations must have approximate precision")
        return self

    @property
    def review_id(self):
        canonical = json.dumps(self.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
        return str(uuid5(NAMESPACE_URL, "bakul:location:" + canonical))


class LocationManifest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: Literal[1]
    kind: Literal["premise_location_reviews"]
    reviews: list[LocationReview] = Field(min_length=1, max_length=10000)

    @model_validator(mode="after")
    def unique_branches(self):
        if len({r.premise_code for r in self.reviews}) != len(self.reviews):
            raise ValueError("Duplicate premise in location batch")
        return self


def _identity(row):
    return row["premise"], row["address"], row["district_id"]


def _expected(review):
    return review.expected_premise, review.expected_address, review.expected_district_id


def import_reviews(engine, manifest_path: Path, evidence_root=Path("data/locations/evidence")):
    manifest = LocationManifest.model_validate_json(manifest_path.read_text(encoding="utf-8"))
    for review in manifest.reviews:
        if review.evidence_sha256:
            evidence = evidence_root / review.evidence_sha256
            if (
                not evidence.is_file()
                or hashlib.sha256(evidence.read_bytes()).hexdigest() != review.evidence_sha256
            ):
                raise ValueError("Retained location evidence is missing or has changed")
    added = reused = 0
    with engine.begin() as c:
        if not c.scalar(text("SELECT pg_try_advisory_xact_lock(:key)"), {"key": IMPORT_LOCK}):
            raise ValueError("Another location review import is running")
        for review in manifest.reviews:
            branch = (
                c.execute(
                    select(premises).where(
                        premises.c.release_id == str(review.reviewed_release_id),
                        premises.c.premise_code == review.premise_code,
                    )
                )
                .mappings()
                .one_or_none()
            )
            if branch is None or _identity(branch) != _expected(review):
                raise ValueError(
                    f"Premise {review.premise_code} differs from its reviewed identity"
                )
            current = c.scalar(
                select(premise_locations.c.review_id).where(
                    premise_locations.c.premise_code == review.premise_code
                )
            )
            if current == review.review_id:
                reused += 1
                continue
            if c.scalar(
                select(premise_location_reviews.c.id).where(
                    premise_location_reviews.c.id == review.review_id
                )
            ):
                raise ValueError("A superseded review cannot be reactivated; create a new decision")
            previous = str(review.supersedes_review_id) if review.supersedes_review_id else None
            if current != previous:
                raise ValueError(
                    "Location review is stale; explicitly supersede the current decision"
                )
            c.execute(
                insert(premise_location_reviews).values(
                    id=review.review_id,
                    premise_code=review.premise_code,
                    reviewed_release_id=str(review.reviewed_release_id),
                    supersedes_review_id=previous,
                    status=review.status,
                    latitude=review.latitude,
                    longitude=review.longitude,
                    reviewed_on=review.reviewed_on,
                    record=review.model_dump(mode="json"),
                    imported_at=datetime.now(UTC),
                )
            )
            c.execute(
                pg_insert(premise_locations)
                .values(
                    premise_code=review.premise_code,
                    review_id=review.review_id,
                )
                .on_conflict_do_update(
                    index_elements=["premise_code"], set_={"review_id": review.review_id}
                )
            )
            added += 1
    return {"added_reviews": added, "reused_reviews": reused}


def location_states(connection, release_id, codes=None, *, today=None):
    """Return the location decision and eligible point for each requested branch."""
    today = today or malaysia_today()
    query = (
        select(
            premises,
            premise_locations.c.review_id,
            premise_location_reviews.c.record,
            premise_location_reviews.c.latitude,
            premise_location_reviews.c.longitude,
            premise_location_reviews.c.status.label("stored_status"),
            premise_location_reviews.c.reviewed_on.label("stored_reviewed_on"),
        )
        .outerjoin(premise_locations, premises.c.premise_code == premise_locations.c.premise_code)
        .outerjoin(
            premise_location_reviews, premise_location_reviews.c.id == premise_locations.c.review_id
        )
        .where(premises.c.release_id == str(release_id))
        .order_by(premises.c.premise_code)
    )
    if codes is not None:
        query = query.where(premises.c.premise_code.in_(codes))
    result = {}
    for row in connection.execute(query).mappings():
        status, review = "unreviewed", None
        if row["review_id"]:
            try:
                review = LocationReview.model_validate(row["record"])
                if (
                    review.review_id != row["review_id"]
                    or review.premise_code != row["premise_code"]
                    or review.latitude != row["latitude"]
                    or review.longitude != row["longitude"]
                    or review.status != row["stored_status"]
                    or review.reviewed_on != row["stored_reviewed_on"]
                ):
                    raise ValueError("Stored review identity differs")
                status = review.status
                if _expected(review) != _identity(row):
                    status = "identity_changed"
                elif status in USABLE_STATUSES and today > review.reviewed_on + timedelta(
                    days=REVIEW_DAYS
                ):
                    status = "expired"
            except (ValidationError, ValueError, TypeError):
                status = "invalid_review"
        usable = status in USABLE_STATUSES
        result[row["premise_code"]] = {
            "status": status,
            "review_id": row["review_id"],
            "latitude": review.latitude if usable else None,
            "longitude": review.longitude if usable else None,
            "reviewed_on": review.reviewed_on if usable else None,
            "precision": review.precision if usable else None,
            "source_name": review.source_name if usable else None,
            "source_url": review.source_url if usable else None,
        }
    return result


def read_locations(connection, release_id, codes, *, today=None):
    return {
        code: r
        for code, r in location_states(connection, release_id, codes, today=today).items()
        if r["status"] in USABLE_STATUSES
    }


def export_queue(connection, release_id):
    if not connection.scalar(
        select(premises.c.premise_code).where(premises.c.release_id == str(release_id)).limit(1)
    ):
        raise ValueError("Release has no known stores")
    states = location_states(connection, release_id)
    branches = []
    for row in connection.execute(
        select(premises)
        .where(premises.c.release_id == str(release_id))
        .order_by(premises.c.premise_code)
    ).mappings():
        branches.append(
            {
                "premise_code": row["premise_code"],
                "reviewed_release_id": str(release_id),
                "expected_premise": row["premise"],
                "expected_address": row["address"],
                "expected_district_id": row["district_id"],
                **states[row["premise_code"]],
            }
        )
    return {
        "version": 1,
        "kind": "premise_location_queue",
        "release_id": str(release_id),
        "generated_at_utc": datetime.now(UTC).isoformat(),
        "counts": dict(Counter(s["status"] for s in states.values())),
        "branches": branches,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["export", "validate", "import", "status"])
    parser.add_argument("--manifest", type=Path)
    parser.add_argument("--evidence-root", type=Path, default=Path("data/locations/evidence"))
    parser.add_argument("--release-id", type=UUID)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.command in {"validate", "import"} and not args.manifest:
        parser.error("--manifest is required")
    if args.command == "export" and not args.output:
        parser.error("--output is required")
    if args.command == "validate":
        manifest = LocationManifest.model_validate_json(args.manifest.read_text(encoding="utf-8"))
        print(json.dumps({"valid_reviews": len(manifest.reviews)}))
        return
    engine = make_engine(Settings().database_url)
    try:
        if args.command == "import":
            output = import_reviews(engine, args.manifest, args.evidence_root)
        else:
            with engine.connect() as c:
                release = args.release_id or c.scalar(select(active_release.c.release_id))
                if not release:
                    raise ValueError("No active release")
                queue = export_queue(c, release)
            output = {k: v for k, v in queue.items() if k != "branches"}
            if args.command == "export":
                args.output.parent.mkdir(parents=True, exist_ok=True)
                args.output.write_text(
                    json.dumps(queue, indent=2, default=str) + "\n", encoding="utf-8", newline="\n"
                )
        print(json.dumps(output, default=str))
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
