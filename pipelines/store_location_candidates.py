"""Rank stores by fresh price coverage and shortlist coordinate evidence for review."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import tempfile
from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from datetime import date, timedelta
from pathlib import Path
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import distinct, func, select

from bakul_bijak.config import Settings, malaysia_today
from bakul_bijak.database import (
    active_release,
    districts,
    items,
    make_engine,
    observations,
    premises,
)
from bakul_bijak.nearby import distance_km
from bakul_bijak.store_locations import LocationReview, location_states

STAPLES = (1, 1110, 109, 113, 114)
GENERIC = {
    "awam",
    "carry",
    "cash",
    "hyper",
    "hypermarket",
    "mall",
    "market",
    "pasaraya",
    "sdn",
    "bhd",
    "shopping",
    "centre",
    "store",
    "supermarket",
    "superstore",
    "taman",
    "wholesale",
}
STREET = r"(?:jalan|persiaran|persisiran|laluan|hala|lorong|medan|lengkok|lintasan)"
LOT = r"(?<![\w-])(?:lot(?:\s+ptd?)?|ptd?|plot|no)\s+(\d[\w/-]*)"
POSTCODE = r"(?<![\w/-])\d{5}(?![\w/-])"


class DirectoryPoint(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1)
    aliases: list[str] = Field(default_factory=list)
    address: str = Field(min_length=1)
    latitude: float = Field(ge=0, le=8, allow_inf_nan=False)
    longitude: float = Field(ge=99, le=120, allow_inf_nan=False)
    source_name: str = Field(min_length=1)
    source_url: str = Field(max_length=2000)
    evidence_files: list[str] = Field(min_length=1)

    @field_validator("source_url")
    @classmethod
    def https_url(cls, value):
        return LocationReview.safe_url(value)


@dataclass(frozen=True)
class Point:
    names: tuple[str, ...]
    address: str
    latitude: float
    longitude: float
    source_name: str
    source_url: str
    evidence_sha256: tuple[str, ...]

    @property
    def identity(self):
        return self.source_url, f"{self.latitude:.6f}", f"{self.longitude:.6f}"


def normalize(value):
    return " ".join(
        re.findall(
            r"[^\W_]+(?:[/-]\w+)*", value.casefold().translate(str.maketrans("", "", "'’\x60"))
        )
    )


def name_tokens(name):
    name = normalize(name).replace("-", " ").replace("/", " ")
    name = re.sub(r"\b(?:public market|wet market|pasar besar)\b", "pasar", name)
    name = name.replace("hero market", "heromarket")
    return [word for word in name.split() if word not in GENERIC]


def address_signals(address):
    parts = [re.sub(r"\bjln\b", "jalan", normalize(part)) for part in address.split(",")]
    return {
        "street": {
            match[0].strip()
            for part in parts
            for match in re.finditer(
                rf"\b{STREET}\s+(?:(?!\b(?:taman|bandar|kampung|mukim)\b)[a-z0-9/-]+\s*)+",
                re.split(POSTCODE, part, maxsplit=1)[0],
            )
        },
        "lot": {lot for part in parts for lot in re.findall(LOT, part)},
        "postcode": {
            code for part in parts for code in re.findall(POSTCODE, re.sub(LOT, "", part))
        },
    }


def retain(path, evidence_root):
    raw = path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    target = evidence_root / digest
    if target.exists():
        if target.read_bytes() != raw:
            raise ValueError(f"Archived evidence does not match {digest}")
        return digest
    with tempfile.TemporaryDirectory(dir=evidence_root) as directory:
        pending = Path(directory) / digest
        pending.write_bytes(raw)
        pending.replace(target)
    return digest


def directory_points(path, evidence_root):
    records = json.loads(path.read_text(encoding="utf-8-sig"))
    archived = {}
    for row in records:
        entry = DirectoryPoint.model_validate(row)
        sources = [(path.parent / name).resolve() for name in entry.evidence_files]
        if any(not name.is_relative_to(path.parent.resolve()) for name in sources):
            raise ValueError(f"Directory evidence must be beside or below {path.name}")
        for source in sources:
            if source not in archived:
                archived[source] = retain(source, evidence_root)
        yield Point(
            tuple(dict.fromkeys([entry.name, *entry.aliases])),
            entry.address,
            entry.latitude,
            entry.longitude,
            entry.source_name,
            entry.source_url,
            tuple(archived[source] for source in sources),
        )


def ring_point(ring):
    """Choose a point inside a closed footprint rather than a bounding-box centre."""
    if len(ring) < 4 or ring[0] != ring[-1]:
        return None
    # Between vertex latitudes, scanlines can cross only the interiors of edges.
    levels = sorted({lat for lat, _ in ring})
    if len(levels) < 2:
        return None
    middle = (len(levels) - 1) // 2
    y = (levels[middle] + levels[middle + 1]) / 2
    xs = sorted(
        x1 + (y - y1) * (x2 - x1) / (y2 - y1)
        for (y1, x1), (y2, x2) in zip(ring, ring[1:], strict=False)
        if min(y1, y2) < y < max(y1, y2)
    )
    if len(xs) % 2 or not xs:
        return None
    left, right = max(zip(xs[::2], xs[1::2], strict=True), key=lambda pair: pair[1] - pair[0])
    return (y, (left + right) / 2) if left < right else None


def osm_points(path, evidence_root):
    elements = json.loads(path.read_bytes())["elements"]
    nodes = {row["id"]: (row["lat"], row["lon"]) for row in elements if row["type"] == "node"}
    digest = retain(path, evidence_root)
    for row in elements:
        tags = row.get("tags", {})
        if tags.get("shop") not in {
            "supermarket",
            "grocery",
            "mall",
            "department_store",
            "convenience",
        }:
            named_market = tags.get("building") and normalize(tags.get("name", "")).startswith(
                ("pasar awam ", "pasar besar ")
            )
            if tags.get("amenity") != "marketplace" and not named_market:
                continue
        names = [
            tags[key]
            for key in ("name", "name:ms", "official_name", "alt_name", "loc_name")
            if tags.get(key)
        ]
        if tags.get("brand") and tags.get("branch"):
            names.append(f"{tags['brand']} {tags['branch']}")
        if not names:
            continue
        if row["type"] == "node":
            coordinates = nodes[row["id"]]
        elif row["type"] == "way":
            if row.get("geometry"):
                ring = [(node["lat"], node["lon"]) for node in row["geometry"]]
            else:
                ring = [nodes[node_id] for node_id in row["nodes"] if node_id in nodes]
                if len(ring) != len(row["nodes"]):
                    continue
            coordinates = ring_point(ring)
        else:
            continue
        if not coordinates:
            continue
        lat, lon = coordinates
        if 0 <= lat <= 8 and 99 <= lon <= 120:
            street = " ".join(
                tags[key] for key in ("addr:housenumber", "addr:street") if tags.get(key)
            )
            if tags.get("addr:housenumber"):
                street = f"No {street}"
            address = tags.get("addr:full") or ", ".join(
                filter(
                    None,
                    (
                        street,
                        tags.get("addr:place"),
                        tags.get("addr:city"),
                        tags.get("addr:postcode"),
                        tags.get("addr:state"),
                    ),
                )
            )
            yield Point(
                tuple(dict.fromkeys(name for entry in names for name in entry.split(";"))),
                address,
                lat,
                lon,
                "OpenStreetMap contributors",
                f"https://www.openstreetmap.org/{row['type']}/{row['id']}",
                (digest,),
            )


def matches(name, address, points):
    branch = name_tokens(name)
    branch_words = set(branch)
    branch_facts = address_signals(address or "")
    ranked = []
    for point in points:
        name_scores = []
        for source_name in point.names:
            tokens = name_tokens(source_name)
            words = set(tokens)
            overlap = branch_words & words
            if overlap and (
                words == branch_words or (branch[0] == tokens[0] and len(overlap) >= 2)
            ):
                name_scores.append((len(overlap) / len(words | branch_words), source_name))
        if not name_scores:
            continue
        similarity, matched_name = max(name_scores)
        if similarity < 0.5:
            continue

        point_facts = address_signals(point.address)
        agreements = {
            key: sorted(words & point_facts[key])
            for key, words in branch_facts.items()
            if words & point_facts[key]
        }
        conflicts = {
            key: {"pricecatcher": sorted(words), "source": sorted(point_facts[key])}
            for key, words in branch_facts.items()
            if words and point_facts[key] and key not in agreements
        }
        if conflicts:
            triage = "address_conflict"
        elif similarity == 1 and agreements.keys() & {"lot", "street"}:
            triage = "name_and_address"
        else:
            triage = "name_only"
        ranked.append(
            (
                triage,
                similarity,
                point,
                {
                    "name": matched_name,
                    "address": point.address or None,
                    "latitude": f"{point.latitude:.6f}",
                    "longitude": f"{point.longitude:.6f}",
                    "source_name": point.source_name,
                    "source_url": point.source_url,
                    "evidence_sha256": point.evidence_sha256,
                    "triage": triage,
                    "name_similarity": round(similarity, 3),
                    "address_agreements": agreements,
                    "address_conflicts": conflicts,
                },
            )
        )

    priority = {"name_and_address": 0, "name_only": 1, "address_conflict": 2}
    ranked.sort(key=lambda row: (priority[row[0]], -row[1], row[2].identity))
    if not ranked:
        return "no_match", []
    best_triage, best_similarity, best, _ = ranked[0]
    if best_triage != "address_conflict" and any(
        triage != "address_conflict"
        and similarity == best_similarity
        and distance_km(best.latitude, best.longitude, point.latitude, point.longitude) > 0.1
        for triage, similarity, point, _ in ranked[1:]
    ):
        best_triage = "ambiguous"
    return best_triage, [candidate for _, _, _, candidate in ranked]


def build_queue(connection, release_id, target_points, as_of, freshness_days, staple_codes):
    known_districts = set(
        connection.scalars(
            select(districts.c.district_id).where(districts.c.release_id == release_id)
        )
    )
    if unknown := target_points.keys() - known_districts:
        raise ValueError(f"Unknown districts in release: {', '.join(sorted(unknown))}")
    known_items = set(
        connection.scalars(select(items.c.item_code).where(items.c.release_id == release_id))
    )
    if unknown := set(staple_codes) - known_items:
        raise ValueError(f"Unknown items in release: {', '.join(map(str, sorted(unknown)))}")

    scope = premises.c.district_id.in_(tuple(target_points))
    fresh = (
        select(
            observations.c.premise_code,
            func.count(distinct(observations.c.item_code)).label("fresh_items"),
            func.count(distinct(observations.c.item_code))
            .filter(observations.c.item_code.in_(staple_codes))
            .label("fresh_staples"),
        )
        .join(
            premises,
            (premises.c.release_id == observations.c.release_id)
            & (premises.c.premise_code == observations.c.premise_code),
        )
        .where(
            observations.c.release_id == release_id,
            observations.c.date.between(as_of - timedelta(days=freshness_days), as_of),
            scope,
        )
        .group_by(observations.c.premise_code)
        .subquery()
    )
    rows = (
        connection.execute(
            select(premises, fresh.c.fresh_items, fresh.c.fresh_staples)
            .join(fresh, premises.c.premise_code == fresh.c.premise_code)
            .where(premises.c.release_id == release_id, scope)
            .order_by(
                premises.c.district_id,
                fresh.c.fresh_staples.desc(),
                fresh.c.fresh_items.desc(),
                premises.c.premise_code,
            )
        )
        .mappings()
        .all()
    )
    states = location_states(connection, release_id, [row["premise_code"] for row in rows])
    queue = []
    claimed = defaultdict(list)
    for row in rows:
        state = states[row["premise_code"]]
        if state["status"] in {"verified", "rejected", "invalid_review"}:
            continue
        triage, candidates = matches(
            row["premise"], row["address"], target_points[row["district_id"]]
        )
        review = {
            "premise_code": row["premise_code"],
            "expected_premise": row["premise"],
            "expected_address": row["address"],
            "expected_district_id": row["district_id"],
            "current_status": state["status"],
            "current_review_id": state["review_id"],
            "fresh_staples": row["fresh_staples"],
            "fresh_items": row["fresh_items"],
            "triage": triage,
            "candidates": candidates,
        }
        queue.append(review)
        for candidate in candidates:
            if candidate["triage"] == "name_and_address":
                key = (candidate["source_url"], candidate["latitude"], candidate["longitude"])
                claimed[key].append(review)

    for reviews in claimed.values():
        if len(reviews) > 1:
            for review in reviews:
                review["triage"] = "ambiguous"

    return {
        "version": 1,
        "kind": "premise_location_candidates",
        "release_id": release_id,
        "price_as_of": as_of.isoformat(),
        "freshness_days": freshness_days,
        "priority_item_codes": sorted(set(staple_codes)),
        "district_ids": sorted(target_points),
        "counts": dict(Counter(row["triage"] for row in queue)),
        "branches": queue,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--district", action="append", default=[], help="Rank without a map input.")
    parser.add_argument(
        "--osm", action="append", nargs=2, metavar=("DISTRICT_ID", "FILE"), default=[]
    )
    parser.add_argument(
        "--directory", action="append", nargs=2, metavar=("DISTRICT_ID", "FILE"), default=[]
    )
    parser.add_argument("--release-id", type=UUID)
    parser.add_argument("--as-of", type=date.fromisoformat)
    parser.add_argument(
        "--item", type=int, action="append", help="Override the five priority codes."
    )
    parser.add_argument("--evidence-root", type=Path, default=Path("data/locations/evidence"))
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if not (args.district or args.osm or args.directory):
        parser.error("Provide a --district or a district-scoped --osm or --directory file")
    today = malaysia_today()
    if args.as_of and args.as_of > today:
        parser.error("--as-of cannot be in the future")

    args.evidence_root.mkdir(parents=True, exist_ok=True)
    points = defaultdict(dict, {district: {} for district in args.district})
    for inputs, loader in ((args.directory, directory_points), (args.osm, osm_points)):
        for district, file in inputs:
            pool = points[district]
            for point in loader(Path(file), args.evidence_root):
                prior = pool.get(point.identity)
                if prior:
                    evidence = tuple(sorted(set(prior.evidence_sha256 + point.evidence_sha256)))
                    if replace(prior, evidence_sha256=evidence) != replace(
                        point, evidence_sha256=evidence
                    ):
                        raise ValueError(
                            f"Conflicting evidence for {point.source_url} in {district}"
                        )
                    point = replace(point, evidence_sha256=evidence)
                pool[point.identity] = point
    settings = Settings()
    engine = make_engine(settings.database_url)
    try:
        with engine.connect().execution_options(
            isolation_level="REPEATABLE READ", postgresql_readonly=True
        ) as connection:
            release = (
                str(args.release_id)
                if args.release_id
                else connection.scalar(select(active_release.c.release_id))
            )
            if not release:
                raise ValueError("No active release")
            queue = build_queue(
                connection,
                release,
                {key: list(pool.values()) for key, pool in points.items()},
                args.as_of or today,
                settings.freshness_days,
                args.item or STAPLES,
            )
    finally:
        engine.dispose()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(queue, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({key: value for key, value in queue.items() if key != "branches"}))


if __name__ == "__main__":
    main()
