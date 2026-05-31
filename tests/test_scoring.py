from __future__ import annotations

from app.pricing.scoring import ScoreInputs, compute_score


def test_score_total_is_product_of_components(scoring_cfg):
    inputs = ScoreInputs(
        spread_percent=20.0,
        volume_24h_eth=50.0,
        valid_offer_count=10,
        sales_velocity_per_hour=2.5,
    )
    breakdown = compute_score(inputs, scoring_cfg)

    expected = (
        20.0
        * (50.0 / 100.0)
        * (10 / 25)
        * (2.5 / 5.0)
    )
    assert abs(breakdown.total - expected) < 1e-9


def test_score_clips_components_at_one(scoring_cfg):
    inputs = ScoreInputs(
        spread_percent=100.0,
        volume_24h_eth=10_000.0,  # blown past the 100 reference
        valid_offer_count=1_000,
        sales_velocity_per_hour=1_000.0,
    )
    breakdown = compute_score(inputs, scoring_cfg)
    # All three non-spread components clip to 1.0, so total == spread.
    assert breakdown.volume_score == 1.0
    assert breakdown.liquidity_score == 1.0
    assert breakdown.sales_velocity_score == 1.0
    assert breakdown.total == 100.0


def test_zero_liquidity_zeros_score(scoring_cfg):
    inputs = ScoreInputs(
        spread_percent=30.0,
        volume_24h_eth=50.0,
        valid_offer_count=0,
        sales_velocity_per_hour=2.0,
    )
    assert compute_score(inputs, scoring_cfg).total == 0.0
