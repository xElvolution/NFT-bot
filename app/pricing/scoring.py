from __future__ import annotations

from dataclasses import dataclass

from app.config.schema import ScoringConfig


@dataclass(slots=True)
class ScoreInputs:
    spread_percent: float
    volume_24h_eth: float
    valid_offer_count: int
    sales_velocity_per_hour: float


@dataclass(slots=True)
class ScoreBreakdown:
    spread_component: float
    volume_score: float
    liquidity_score: float
    sales_velocity_score: float
    total: float


def _clip(x: float, low: float = 0.0, high: float = 1.0) -> float:
    if x < low:
        return low
    if x > high:
        return high
    return x


def compute_score(inputs: ScoreInputs, cfg: ScoringConfig) -> ScoreBreakdown:
    """spread_score = spread_percent * volume_score * liquidity_score * velocity_score.

    Each non-spread factor is normalised into [0, 1] against the configured
    reference points so a tiny low-volume collection with a 100% spread
    doesn't drown out a real opportunity. Weights from config let an operator
    tilt the ranking without code changes.
    """
    spread_component = max(0.0, inputs.spread_percent) * cfg.spread_weight

    volume_score = _clip(inputs.volume_24h_eth / cfg.volume_reference_eth) * cfg.volume_weight
    liquidity_score = (
        _clip(inputs.valid_offer_count / cfg.liquidity_reference_offers)
        * cfg.liquidity_weight
    )
    sales_velocity_score = (
        _clip(inputs.sales_velocity_per_hour / cfg.sales_velocity_reference_per_hour)
        * cfg.sales_velocity_weight
    )

    total = spread_component * volume_score * liquidity_score * sales_velocity_score
    return ScoreBreakdown(
        spread_component=spread_component,
        volume_score=volume_score,
        liquidity_score=liquidity_score,
        sales_velocity_score=sales_velocity_score,
        total=total,
    )
