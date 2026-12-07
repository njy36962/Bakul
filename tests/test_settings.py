from importlib import import_module
from pathlib import Path

import pytest

from bakul_bijak.config import Settings
from services.api.model_performance import PerformanceSettings


@pytest.mark.parametrize(
    ("settings_class", "field", "suffix", "convert"),
    [
        (Settings, "database_url", "DATABASE_URL", str),
        (PerformanceSettings, "model_performance_path", "MODEL_PERFORMANCE_PATH", Path),
    ],
)
def test_settings_accept_old_and_new_prefixes(
    monkeypatch, tmp_path, settings_class, field, suffix, convert
):
    new = f"BAKUL_BIJAK_{suffix}"
    legacy = f"BAKUL_{suffix}"
    env_file = tmp_path / ".env"
    monkeypatch.delenv(new, raising=False)
    monkeypatch.delenv(legacy, raising=False)

    env_file.write_text(f"{legacy}=legacy-file\n", encoding="utf-8")
    assert getattr(settings_class(_env_file=env_file), field) == convert("legacy-file")

    env_file.write_text(f"{legacy}=legacy-file\n{new}=new-file\n", encoding="utf-8")
    assert getattr(settings_class(_env_file=env_file), field) == convert("new-file")

    monkeypatch.setenv(legacy, "legacy-env")
    assert getattr(settings_class(_env_file=env_file), field) == convert("legacy-env")

    monkeypatch.setenv(new, "new-env")
    assert getattr(settings_class(_env_file=env_file), field) == convert("new-env")
    assert getattr(settings_class(_env_file=env_file, **{field: "direct"}), field) == convert(
        "direct"
    )


def test_legacy_import_reuses_canonical_module():
    assert import_module("bakul_core.media") is import_module("bakul_bijak.media")
