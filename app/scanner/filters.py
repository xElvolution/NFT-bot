from __future__ import annotations

from dataclasses import dataclass

from app.config.schema import FiltersConfig
from app.marketplaces.base import CollectionSnapshot


@dataclass(slots=True)
class FilterResult:
    eligible: bool
    reasons: list[str]
    spread_percent: float | None
    listing_concentration: float | None


def spread_percent(floor_eth: float | None, best_offer_eth: float | None) -> float | None:
    if not floor_eth or floor_eth <= 0 or best_offer_eth is None:
        return None
    return (floor_eth - best_offer_eth) / floor_eth * 100.0


def listing_concentration(top_listings: list[float], total_listings: int | None) -> float | None:
    """Fraction of the orderbook held by the top 10% of listings (by count).

    Higher numbers mean a small set of listings dominates supply and the
    floor is more easily manipulated.
    """
    if not top_listings or not total_listings or total_listings <= 0:
        return None
    head = max(1, total_listings // 10)
    cohort = top_listings[:head]
    if not cohort:
        return None
    # We don't have full book value; use cohort_count / total as a proxy.
    return min(1.0, len(cohort) / total_listings)


def apply_filters(
    snap: CollectionSnapshot, cfg: FiltersConfig
) -> FilterResult:
    reasons: list[str] = []

    contract = snap.contract_address.lower()
    if contract in {b.lower() for b in cfg.blacklist}:
        reasons.append("blacklisted")

    if snap.volume_24h_eth is None or snap.volume_24h_eth < cfg.min_24h_volume:
        reasons.append(f"24h_volume<{cfg.min_24h_volume}")
    if snap.volume_7d_eth is None or snap.volume_7d_eth < cfg.min_7d_volume:
        reasons.append(f"7d_volume<{cfg.min_7d_volume}")
    if snap.sales_count_24h is None or snap.sales_count_24h < cfg.min_sales_count_24h:
        reasons.append(f"sales_24h<{cfg.min_sales_count_24h}")
    if snap.holder_count is None or snap.holder_count < cfg.min_holder_count:
        reasons.append(f"holders<{cfg.min_holder_count}")
    if snap.listing_count is None or snap.listing_count < cfg.min_listing_count:
        reasons.append(f"listings<{cfg.min_listing_count}")

    sp = spread_percent(snap.floor_eth, snap.best_offer_eth)
    if sp is None or sp < cfg.min_spread_percent:
        reasons.append(f"spread<{cfg.min_spread_percent}%")

    conc = listing_concentration(snap.top_listings_eth, snap.listing_count)
    if conc is not None and conc > cfg.max_listing_concentration:
        reasons.append(f"concentration>{cfg.max_listing_concentration}")

    return FilterResult(
        eligible=not reasons,
        reasons=reasons,
        spread_percent=sp,
        listing_concentration=conc,
    )
