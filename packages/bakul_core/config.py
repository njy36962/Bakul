"""One validated configuration boundary for command-line and HTTP processes."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class District(BaseModel):
    id: str
    state: str
    district: str


class Item(BaseModel):
    item_code: int = Field(gt=0)
    item: str
    unit: str
    item_category: str


class Pilot(BaseModel):
    model_config = ConfigDict(extra="ignore")
    version: int
    districts: list[District] = Field(min_length=1)
    items: list[Item] = Field(min_length=1)
    rules: dict

    @model_validator(mode="after")
    def identities_are_unique(self):
        codes = [i.item_code for i in self.items]
        ids = [d.id for d in self.districts]
        labels = [(d.state, d.district) for d in self.districts]
        if len(set(codes)) != len(codes) or len(set(ids)) != len(ids):
            raise ValueError("Duplicate pilot item or district IDs")
        if len(set(labels)) != len(labels):
            raise ValueError("Duplicate pilot district labels")
        return self


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="BAKUL_", env_file=".env", extra="ignore")
    database_url: str = Field(
        default="postgresql+psycopg://bakul:bakul_local@127.0.0.1:55432/bakul", repr=False
    )
    pilot_path: Path = Path("configs/pilot.yaml")
    release_root: Path = Path("data/releases")
    review_path: Path = Path("configs/price_reviews.csv")
    max_quarantine_fraction: float = Field(default=0.05, ge=0, le=1)
    minimum_retained_fraction: float = Field(default=0.8, gt=0, le=1)
    max_history_days: int = Field(default=366, ge=1, le=3660)
    freshness_days: int = Field(default=3, ge=0, le=3)
    quantity_rules_path: Path = Path("configs/basket_quantities.json")
    media_base_url: str = "/media/"

    @model_validator(mode="after")
    def public_media_base_is_safe(self):
        from urllib.parse import urlsplit

        base = self.media_base_url
        parsed = urlsplit(base)
        if (
            not base.endswith("/")
            or parsed.query
            or parsed.fragment
            or parsed.username
            or parsed.password
            or "\\" in base
            or ".." in parsed.path
            or (parsed.scheme and (parsed.scheme != "https" or not parsed.netloc))
            or (not parsed.scheme and (not base.startswith("/") or base.startswith("//")))
        ):
            raise ValueError(
                "Media base must be a root-relative path or HTTPS origin/path ending in /"
            )
        return self


def load_pilot(path: Path) -> Pilot:
    return Pilot.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))


def malaysia_today():
    return datetime.now(ZoneInfo("Asia/Kuala_Lumpur")).date()
