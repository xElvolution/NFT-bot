from __future__ import annotations

from app.marketplaces.base import CollectionSnapshot
from app.scanner.filters import apply_filters


def _snap(**over) -> CollectionSnapshot:
    base = dict(
        chain="ethereum",
        contract_address="0xabc",
        slug="slug",
        name="Name",
        floor_eth=1.0,
        best_offer_eth=0.80,
        volume_24h_eth=10.0,
        volume_7d_eth=50.0,
        sales_count_24h=20,
        holder_count=500,
        listing_count=20,
        offer_count=10,
        top_listings_eth=[1.0, 1.01, 1.02],
        top_offers_eth=[0.80, 0.79],
    )
    base.update(over)
    return CollectionSnapshot(**base)


def test_passing_snapshot_is_eligible(filters_cfg):
    res = apply_filters(_snap(), filters_cfg)
    assert res.eligible
    assert res.spread_percent is not None
    assert abs(res.spread_percent - 20.0) < 1e-9


def test_low_volume_is_rejected(filters_cfg):
    res = apply_filters(_snap(volume_24h_eth=1.0), filters_cfg)
    assert not res.eligible
    assert any("24h_volume" in r for r in res.reasons)


def test_low_spread_is_rejected(filters_cfg):
    res = apply_filters(_snap(floor_eth=1.0, best_offer_eth=0.95), filters_cfg)
    assert not res.eligible
    assert any("spread" in r for r in res.reasons)


def test_blacklist_rejects(filters_cfg):
    filters_cfg.blacklist = ["0xabc"]
    res = apply_filters(_snap(), filters_cfg)
    assert not res.eligible
    assert "blacklisted" in res.reasons
