from __future__ import annotations

from datetime import datetime, timezone

from app.marketplaces.base import OrderbookOffer
from app.offers.validator import filter_offers


def _o(price: float) -> OrderbookOffer:
    return OrderbookOffer(
        marketplace="reservoir",
        external_id=f"ext-{price}",
        price_eth=price,
        maker="0x" + "ab" * 20,
        expires_at=datetime.now(timezone.utc),
    )


def test_filter_offers_drops_abnormal(offers_cfg):
    # floor 1.0, abnormal threshold 0.85 → reject 0.90 and 0.98.
    book = [
        _o(0.98),
        _o(0.90),
        _o(0.84),
        _o(0.75),
    ]
    view = filter_offers(book, floor_eth=1.0, cfg=offers_cfg)
    valid_prices = [o.price_eth for o in view.valid_offers]
    assert 0.98 not in valid_prices and 0.90 not in valid_prices
    assert view.best_valid_offer_eth == 0.84
    assert view.next_valid_offer_eth == 0.75
    assert len(view.ignored_offers) == 2


def test_filter_offers_keeps_all_when_no_floor(offers_cfg):
    book = [_o(0.5), _o(0.3)]
    view = filter_offers(book, floor_eth=None, cfg=offers_cfg)
    assert view.best_valid_offer_eth == 0.5
    assert view.next_valid_offer_eth == 0.3
    assert not view.ignored_offers


def test_filter_offers_empty_book(offers_cfg):
    view = filter_offers([], floor_eth=1.0, cfg=offers_cfg)
    assert view.best_valid_offer_eth is None
    assert view.next_valid_offer_eth is None
