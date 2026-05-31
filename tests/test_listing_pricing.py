from __future__ import annotations

from app.listings.pricing import minimum_profitable_price, target_listing_price


def test_minimum_profit_includes_fee_and_royalty(listings_cfg):
    pf = minimum_profitable_price(cost_basis_eth=1.0, cfg=listings_cfg)
    # cost 1.0 + min profit 0.005 (abs) vs 1.05 (5% pct) → floor net is 1.05.
    # Then we gross it up for 0.5% fee + 5% royalty: 1.05 / (1 - 0.055) ≈ 1.1111.
    assert pf.minimum_listing_eth > 1.1
    assert pf.minimum_listing_eth < 1.13


def test_target_listing_undercuts_floor(listings_cfg):
    pf = minimum_profitable_price(cost_basis_eth=0.5, cfg=listings_cfg)
    target = target_listing_price(
        reference_floor_eth=1.0,
        tick_size_eth=0.0001,
        profit_floor=pf,
        cfg=listings_cfg,
    )
    assert target is not None
    assert abs(target - (1.0 - 0.0001)) < 1e-9


def test_target_respects_profit_floor(listings_cfg):
    pf = minimum_profitable_price(cost_basis_eth=1.0, cfg=listings_cfg)
    # Market floor below profit floor → bot should NOT chase it; it sits at profit floor.
    target = target_listing_price(
        reference_floor_eth=1.05,
        tick_size_eth=0.0001,
        profit_floor=pf,
        cfg=listings_cfg,
    )
    assert target is not None
    assert target >= pf.minimum_listing_eth


def test_target_none_when_no_floor(listings_cfg):
    pf = minimum_profitable_price(cost_basis_eth=1.0, cfg=listings_cfg)
    assert target_listing_price(
        reference_floor_eth=None,
        tick_size_eth=0.0001,
        profit_floor=pf,
        cfg=listings_cfg,
    ) is None
