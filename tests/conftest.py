from __future__ import annotations

import pytest

from app.config.schema import (
    FiltersConfig,
    FloorConfig,
    ListingsConfig,
    OffersConfig,
    ScoringConfig,
    WashConfig,
)


@pytest.fixture
def scoring_cfg() -> ScoringConfig:
    return ScoringConfig(
        spread_weight=1.0,
        volume_weight=1.0,
        liquidity_weight=1.0,
        sales_velocity_weight=1.0,
        volume_reference_eth=100.0,
        liquidity_reference_offers=25,
        sales_velocity_reference_per_hour=5.0,
    )


@pytest.fixture
def floor_cfg() -> FloorConfig:
    return FloorConfig(
        top_n_listings=10,
        tick_size_eth=0.0001,
        panic_gap_threshold=0.15,
        ridiculous_gap_threshold=0.30,
    )


@pytest.fixture
def offers_cfg() -> OffersConfig:
    return OffersConfig(
        outbid_increment_eth=0.001,
        max_offer_ratio=0.80,
        abnormal_offer_threshold=0.85,
        refresh_interval_seconds=30,
        expiry_seconds=900,
        min_competing_offers=2,
    )


@pytest.fixture
def listings_cfg() -> ListingsConfig:
    return ListingsConfig(
        undercut_floor_by_tick=True,
        minimum_profit_eth=0.005,
        minimum_profit_percent=5.0,
        marketplace_fee_percent=0.5,
        royalty_percent_default=5.0,
        reprice_interval_seconds=45,
        expiry_seconds=86400,
    )


@pytest.fixture
def filters_cfg() -> FiltersConfig:
    return FiltersConfig(
        min_24h_volume=5.0,
        min_7d_volume=25.0,
        min_sales_count_24h=10,
        min_holder_count=200,
        min_listing_count=5,
        min_spread_percent=15.0,
        max_listing_concentration=0.35,
        blacklist=[],
    )


@pytest.fixture
def wash_cfg() -> WashConfig:
    return WashConfig(
        min_volume_for_check_eth=20.0,
        suspicious_unique_wallets=10,
        repeat_wallet_ratio=0.40,
    )
