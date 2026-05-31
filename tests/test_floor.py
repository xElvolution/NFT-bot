from __future__ import annotations

from app.pricing.floor import median_top_n, resolve_floor


def test_median_top_n_handles_small_book():
    assert median_top_n([], 10) is None
    assert median_top_n([1.0], 10) == 1.0
    assert median_top_n([1.0, 2.0, 3.0], 10) == 2.0


def test_resolve_floor_uses_lowest_when_gap_is_normal(floor_cfg):
    listings = [1.00, 1.01, 1.02, 1.05]
    ref = resolve_floor(
        listings,
        top_n=floor_cfg.top_n_listings,
        panic_gap_threshold=floor_cfg.panic_gap_threshold,
        ridiculous_gap_threshold=floor_cfg.ridiculous_gap_threshold,
    )
    assert ref.reference_eth == 1.00
    assert not ref.used_fallback


def test_resolve_floor_skips_panic_list(floor_cfg):
    # Spec example: 0.60, 1.00, 1.01, 1.02 — panic list at 0.60 below 1.00.
    listings = [0.60, 1.00, 1.01, 1.02]
    ref = resolve_floor(
        listings,
        top_n=floor_cfg.top_n_listings,
        panic_gap_threshold=floor_cfg.panic_gap_threshold,
        ridiculous_gap_threshold=floor_cfg.ridiculous_gap_threshold,
    )
    assert ref.used_fallback
    assert ref.fallback_reason == "ridiculous_gap"  # 40% gap > ridiculous threshold
    assert ref.reference_eth == 1.00


def test_resolve_floor_panic_gap_just_above_threshold(floor_cfg):
    # Gap (1.0 - 0.84) / 1.0 = 16% — above 15% panic, below 30% ridiculous.
    listings = [0.84, 1.00, 1.01]
    ref = resolve_floor(
        listings,
        top_n=floor_cfg.top_n_listings,
        panic_gap_threshold=floor_cfg.panic_gap_threshold,
        ridiculous_gap_threshold=floor_cfg.ridiculous_gap_threshold,
    )
    assert ref.used_fallback
    assert ref.fallback_reason == "panic_gap"
    assert ref.reference_eth == 1.00


def test_resolve_floor_ridiculous_gap(floor_cfg):
    # 1.0, 1.5, 1.6 — example from module 10. 33% gap.
    listings = [1.0, 1.5, 1.6]
    ref = resolve_floor(
        listings,
        top_n=floor_cfg.top_n_listings,
        panic_gap_threshold=floor_cfg.panic_gap_threshold,
        ridiculous_gap_threshold=floor_cfg.ridiculous_gap_threshold,
    )
    assert ref.used_fallback
    assert ref.fallback_reason == "ridiculous_gap"
    assert ref.reference_eth == 1.5
