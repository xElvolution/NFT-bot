from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from app.config.schema import AppConfig


def test_packaged_config_validates():
    path = Path("app/config/config.yaml")
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    cfg = AppConfig.model_validate(raw)
    # Sanity checks against spec values.
    assert cfg.offers.max_offer_ratio == 0.80
    assert cfg.offers.abnormal_offer_threshold == 0.85
    assert cfg.floor.panic_gap_threshold == 0.15
    assert cfg.floor.top_n_listings == 10
    assert cfg.trading.mode in {"paper", "live"}


def test_abnormal_threshold_must_exceed_max_ratio():
    payload = yaml.safe_load(Path("app/config/config.yaml").read_text(encoding="utf-8"))
    payload["offers"]["abnormal_offer_threshold"] = 0.5
    payload["offers"]["max_offer_ratio"] = 0.8
    with pytest.raises(Exception):
        AppConfig.model_validate(payload)
