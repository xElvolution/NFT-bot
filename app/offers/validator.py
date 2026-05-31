from __future__ import annotations

from dataclasses import dataclass

from app.config.schema import OffersConfig
from app.marketplaces.base import OrderbookOffer


@dataclass(slots=True)
class OfferBookView:
    """Validated competing offer book after irregular-offer protection (module 4)."""

    valid_offers: list[OrderbookOffer]
    ignored_offers: list[OrderbookOffer]
    best_valid_offer_eth: float | None
    next_valid_offer_eth: float | None  # second best — useful for laddering


def filter_offers(
    offers: list[OrderbookOffer],
    *,
    floor_eth: float | None,
    cfg: OffersConfig,
) -> OfferBookView:
    """Drop offers above the abnormal-offer threshold (module 4).

    Example from the spec: floor 1.0, offer 0.98, threshold 0.85 ⇒ 0.98 > 0.85 ⇒ ignore.
    The bot then references the next valid offer for outbid decisions.
    """
    if not floor_eth or floor_eth <= 0:
        sorted_ = sorted(offers, key=lambda o: o.price_eth, reverse=True)
        return OfferBookView(
            valid_offers=sorted_,
            ignored_offers=[],
            best_valid_offer_eth=sorted_[0].price_eth if sorted_ else None,
            next_valid_offer_eth=sorted_[1].price_eth if len(sorted_) > 1 else None,
        )

    cap = floor_eth * cfg.abnormal_offer_threshold
    valid: list[OrderbookOffer] = []
    ignored: list[OrderbookOffer] = []
    for o in offers:
        if o.price_eth > cap:
            ignored.append(o)
        else:
            valid.append(o)

    valid.sort(key=lambda o: o.price_eth, reverse=True)
    return OfferBookView(
        valid_offers=valid,
        ignored_offers=ignored,
        best_valid_offer_eth=valid[0].price_eth if valid else None,
        next_valid_offer_eth=valid[1].price_eth if len(valid) > 1 else None,
    )
