from __future__ import annotations

import asyncio
from dataclasses import dataclass

from app.config.loader import get_config
from app.database.models import CollectionMetric
from app.database.repositories import (
    record_metric,
    upsert_collection,
)
from app.database.session import session_scope
from app.marketplaces.base import CollectionSnapshot
from app.marketplaces.reservoir import ReservoirClient
from app.pricing.floor import resolve_floor
from app.pricing.scoring import ScoreInputs, compute_score
from app.scanner.filters import apply_filters, listing_concentration, spread_percent
from app.utils.logger import get_logger

log = get_logger(__name__)


@dataclass(slots=True)
class Opportunity:
    collection_id: int
    chain: str
    contract_address: str
    name: str | None
    floor_eth: float | None
    median_top_n_floor_eth: float | None
    best_offer_eth: float | None
    spread_percent: float | None
    score: float


class DiscoveryEngine:
    """Module 1 + 2 + 8: scan, record metrics, rank, surface opportunities."""

    def __init__(self, reservoir: ReservoirClient | None = None) -> None:
        self._reservoir = reservoir or ReservoirClient()
        self._cfg = get_config()

    async def close(self) -> None:
        await self._reservoir.close()

    async def scan_chain(self, chain: str) -> list[Opportunity]:
        snapshots = await self._reservoir.fetch_collections(
            chain, limit=self._cfg.scanner.watchlist_size
        )
        if not snapshots:
            log.warning("scanner_empty_chain", chain=chain)
            return []

        # Enrich with orderbook depth in parallel — cap concurrency to be a polite client.
        sem = asyncio.Semaphore(8)

        async def _enrich(snap: CollectionSnapshot) -> CollectionSnapshot:
            async with sem:
                offers, listings = await asyncio.gather(
                    self._reservoir.fetch_top_offers(chain, snap.contract_address, limit=10),
                    self._reservoir.fetch_top_listings(chain, snap.contract_address, limit=20),
                    return_exceptions=True,
                )
            snap.top_offers_eth = (
                [o.price_eth for o in offers] if isinstance(offers, list) else []
            )
            snap.top_listings_eth = (
                [l.price_eth for l in listings] if isinstance(listings, list) else []
            )
            return snap

        enriched = await asyncio.gather(*(_enrich(s) for s in snapshots))

        opportunities: list[Opportunity] = []
        with session_scope() as session:
            for snap in enriched:
                collection = upsert_collection(
                    session,
                    chain=chain,
                    contract_address=snap.contract_address,
                    slug=snap.slug,
                    name=snap.name,
                )

                floor_ref = resolve_floor(
                    snap.top_listings_eth,
                    top_n=self._cfg.floor.top_n_listings,
                    panic_gap_threshold=self._cfg.floor.panic_gap_threshold,
                    ridiculous_gap_threshold=self._cfg.floor.ridiculous_gap_threshold,
                )
                # Override the raw lowest-listing floor on the snapshot with the
                # protection-adjusted reference so all downstream maths uses the
                # corrected value.
                snap.floor_eth = floor_ref.reference_eth or snap.floor_eth

                filt = apply_filters(snap, self._cfg.filters)

                sales_velocity = (
                    (snap.sales_count_24h or 0) / 24.0 if snap.sales_count_24h is not None else 0.0
                )
                sp = filt.spread_percent if filt.spread_percent is not None else (
                    spread_percent(snap.floor_eth, snap.best_offer_eth) or 0.0
                )
                score = compute_score(
                    ScoreInputs(
                        spread_percent=sp,
                        volume_24h_eth=snap.volume_24h_eth or 0.0,
                        valid_offer_count=len(snap.top_offers_eth),
                        sales_velocity_per_hour=sales_velocity,
                    ),
                    self._cfg.scoring,
                )

                conc = filt.listing_concentration
                if conc is None:
                    conc = listing_concentration(snap.top_listings_eth, snap.listing_count)

                metric = CollectionMetric(
                    collection_id=collection.id,
                    floor_eth=snap.floor_eth,
                    median_top_n_floor_eth=floor_ref.median_top_n_eth,
                    best_offer_eth=snap.best_offer_eth,
                    spread_percent=sp,
                    volume_24h_eth=snap.volume_24h_eth,
                    volume_7d_eth=snap.volume_7d_eth,
                    sales_count_24h=snap.sales_count_24h,
                    holder_count=snap.holder_count,
                    listing_count=snap.listing_count,
                    offer_count=snap.offer_count or len(snap.top_offers_eth),
                    listing_concentration=conc,
                    sales_velocity_per_hour=sales_velocity,
                    score=score.total,
                )
                record_metric(session, metric)

                if not filt.eligible:
                    log.debug(
                        "scanner_filtered",
                        contract=snap.contract_address,
                        reasons=filt.reasons,
                    )
                    continue

                opportunities.append(
                    Opportunity(
                        collection_id=collection.id,
                        chain=chain,
                        contract_address=snap.contract_address,
                        name=snap.name,
                        floor_eth=snap.floor_eth,
                        median_top_n_floor_eth=floor_ref.median_top_n_eth,
                        best_offer_eth=snap.best_offer_eth,
                        spread_percent=sp,
                        score=score.total,
                    )
                )

        opportunities.sort(key=lambda o: o.score, reverse=True)
        log.info(
            "scanner_completed",
            chain=chain,
            total=len(enriched),
            eligible=len(opportunities),
        )
        return opportunities

    async def scan_all(self) -> dict[str, list[Opportunity]]:
        results: dict[str, list[Opportunity]] = {}
        for chain in self._cfg.scanner.chains:
            try:
                results[chain] = await self.scan_chain(chain)
            except Exception as exc:  # noqa: BLE001
                log.error("scanner_chain_failed", chain=chain, error=str(exc))
                results[chain] = []
        return results
