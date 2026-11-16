"""Versioned, past-only feature additions over an unchanged prepared-data artifact."""

from __future__ import annotations

import copy
import math

MOMENTUM_FEATURES = [
    "change_1d",
    "change_7d",
    "change_14d",
    "change_28d",
    "deviation_mean_7",
    "deviation_mean_30",
    "relative_change_7d",
    "relative_deviation_mean_30",
]
PROFILES = {"base", "momentum_v2"}


def _positive(value):
    return value is not None and math.isfinite(float(value)) and float(value) > 0


def momentum_values(record):
    """Never use labels, target-day prices or last-price fills for a missing origin."""
    origin = record["price_at_origin"]
    result = {feature: None for feature in MOMENTUM_FEATURES}
    if not _positive(origin):
        return result
    for lag in [1, 7, 14, 28]:
        value = record[f"lag_{lag}"]
        if _positive(value):
            result[f"change_{lag}d"] = float(origin) - float(value)
    for window in [7, 30]:
        value = record[f"mean_{window}"]
        if _positive(value):
            result[f"deviation_mean_{window}"] = float(origin) - float(value)
    if result["change_7d"] is not None:
        result["relative_change_7d"] = result["change_7d"] / float(record["lag_7"])
    if result["deviation_mean_30"] is not None:
        result["relative_deviation_mean_30"] = result["deviation_mean_30"] / float(
            record["mean_30"]
        )
    return result


def apply_profile(records, prepared_schema, profile="base"):
    """Extend in-memory rows and a copied schema; never edit the prepared artifact."""
    if profile not in PROFILES:
        raise ValueError(f"Unknown feature profile: {profile}")
    if profile == "base":
        return records, prepared_schema
    schema = copy.deepcopy(prepared_schema)
    schema["features"] = [*schema["features"], *MOMENTUM_FEATURES]
    if len(set(schema["features"])) != len(schema["features"]):
        raise ValueError("Feature profile was already applied or names conflict")
    schema["feature_profile"] = profile
    for record in records:
        record.update(momentum_values(record))
    return records, schema
