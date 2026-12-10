"""Bakul Bijak settings with compatibility for existing environment variables."""

from __future__ import annotations

from pathlib import Path

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from bakul_core.config import District as District
from bakul_core.config import Item as Item
from bakul_core.config import Pilot as Pilot
from bakul_core.config import Settings as _FrozenSettings
from bakul_core.config import load_pilot as load_pilot
from bakul_core.config import malaysia_today as malaysia_today


def env_names(suffix: str) -> AliasChoices:
    return AliasChoices(f"BAKUL_BIJAK_{suffix}", f"BAKUL_{suffix}")


class BakulBijakSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="BAKUL_BIJAK_", env_file=".env", extra="ignore", populate_by_name=True
    )


# The shadow campaign fingerprints its original configuration module.
class Settings(_FrozenSettings, BakulBijakSettings):
    database_url: str = Field(
        default="postgresql+psycopg://bakul:bakul_local@127.0.0.1:55432/bakul",
        repr=False,
        validation_alias=env_names("DATABASE_URL"),
    )
    pilot_path: Path = Field(Path("configs/pilot.yaml"), validation_alias=env_names("PILOT_PATH"))
    release_root: Path = Field(Path("data/releases"), validation_alias=env_names("RELEASE_ROOT"))
    review_path: Path = Field(
        Path("configs/price_reviews.csv"), validation_alias=env_names("REVIEW_PATH")
    )
    max_quarantine_fraction: float = Field(
        0.05, ge=0, le=1, validation_alias=env_names("MAX_QUARANTINE_FRACTION")
    )
    minimum_retained_fraction: float = Field(
        0.8, gt=0, le=1, validation_alias=env_names("MINIMUM_RETAINED_FRACTION")
    )
    max_history_days: int = Field(
        366, ge=1, le=3660, validation_alias=env_names("MAX_HISTORY_DAYS")
    )
    freshness_days: int = Field(3, ge=0, le=3, validation_alias=env_names("FRESHNESS_DAYS"))
    quantity_rules_path: Path = Field(
        Path("configs/basket_quantities.json"), validation_alias=env_names("QUANTITY_RULES_PATH")
    )
    media_base_url: str = Field("/media/", validation_alias=env_names("MEDIA_BASE_URL"))
    ollama_origin: str = Field(
        "http://127.0.0.1:11434", validation_alias=env_names("OLLAMA_ORIGIN")
    )
    chat_model: str = Field("qwen3:1.7b", validation_alias=env_names("CHAT_MODEL"))
    chat_think: bool = Field(True, validation_alias=env_names("CHAT_THINK"))
    chat_timeout_seconds: float = Field(
        25.0, gt=0, le=120.0, validation_alias=env_names("CHAT_TIMEOUT_SECONDS")
    )
    rag_config_path: Path = Field(
        Path("configs/rag/retrieval.yaml"), validation_alias=env_names("RAG_CONFIG_PATH")
    )
    rag_index_root: Path = Field(
        Path("data/rag/index"), validation_alias=env_names("RAG_INDEX_ROOT")
    )
    rag_cache_dir: Path = Field(
        Path(".cache/hf"), validation_alias=env_names("RAG_CACHE_DIR")
    )
    gemini_api_key: str | None = Field(
        default=None, repr=False, validation_alias=env_names("GEMINI_API_KEY")
    )
    gemini_model: str = Field(
        "gemini-flash-lite-latest", validation_alias=env_names("GEMINI_MODEL")
    )
    gemini_timeout_seconds: float = Field(
        12.0, gt=0, le=60.0, validation_alias=env_names("GEMINI_TIMEOUT_SECONDS")
    )
