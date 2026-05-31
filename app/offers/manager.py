from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from app.config.loader import get_config
from app.database.models import (
    IgnoredOfferReason,
    Marketplace,
    Offer,
    OfferStatus,
)
from app.database.repositories import (
    active_offer_for,
    list_active_collections,
    mark_offer_status,
    record_ignored_offer,
    record_offer,
)
from app.database.session import session_scope
from app.marketplaces.executor import BidIntent, CancelIntent, Executor
from app.marketplaces.reservoir import ReservoirClient
from app.offers.validator import filter_offers
from app.utils.logger import get_logger

log = get_logger(__name__)


@dataclass(slots=True)
class OfferDecision:
    chain: str
    contract_address: str
    place: bool
    new_price_eth: float | None
    reason: str
    best_competing_eth: float | None
    floor_eth: float | None


class OfferManager:
    """Module 3: place + maintain competitive collection offers, capped by max_offer_ratio."""

    def __init__(
        self,
        executor: Executor | None = None,
        reservoir: ReservoirClient | None = None,
    ) -> None:
        self._reservoir = reservoir or ReservoirClient()
        self._executor = executor or Executor(reservoir=self._reservoir)
        self._cfg = get_config()

    async def close(self) -> None:
        await self._reservoir.close()
        await self._executor.close()

    async def decide(
        self,
        *,
        chain: str,
        contract_address: str,
        floor_eth: float | None,
        collection_id: int,
    ) -> OfferDecision:
        offers_cfg = self._cfg.offers

        raw_offers = await self._reservoir.fetch_top_offers(
            chain, contract_address, limit=20
        )
        view = filter_offers(raw_offers, floor_eth=floor_eth, cfg=offers_cfg)

        # Persist ignored offers for audit.
        with session_scope() as session:
            for ig in view.ignored_offers:
                record_ignored_offer(
                    session,
                    collection_id=collection_id,
                    marketplace=_to_marketplace(ig.marketplace),
                    external_id=ig.external_id,
                    price_eth=ig.price_eth,
                    floor_eth=floor_eth,
                    reason=IgnoredOfferReason.ABNORMAL,
                )

        valid_count = len(view.valid_offers)
        if valid_count < offers_cfg.min_competing_offers:
            return OfferDecision(
                chain=chain,
                contract_address=contract_address,
                place=False,
                new_price_eth=None,
                reason=f"thin_book_{valid_count}<{offers_cfg.min_competing_offers}",
                best_competing_eth=view.best_valid_offer_eth,
                floor_eth=floor_eth,
            )

        if floor_eth is None or floor_eth <= 0:
            return OfferDecision(
                chain, contract_address, False, None,
                "no_floor", view.best_valid_offer_eth, floor_eth,
            )

        max_offer = floor_eth * offers_cfg.max_offer_ratio
        target = (view.best_valid_offer_eth or 0.0) + offers_cfg.outbid_increment_eth

        if target > max_offer:
            return OfferDecision(
                chain, contract_address, False, None,
                f"target_{target:.4f}>cap_{max_offer:.4f}",
                view.best_valid_offer_eth, floor_eth,
            )

        # Don't re-place if our existing offer is already at or above target.
        with session_scope() as session:
            current = active_offer_for(session, collection_id, Marketplace.RESERVOIR)
            if current and current.price_eth + 1e-9 >= target:
                return OfferDecision(
                    chain, contract_address, False, current.price_eth,
                    "already_competitive", view.best_valid_offer_eth, floor_eth,
                )

        return OfferDecision(
            chain=chain,
            contract_address=contract_address,
            place=True,
            new_price_eth=target,
            reason="outbid",
            best_competing_eth=view.best_valid_offer_eth,
            floor_eth=floor_eth,
        )

    async def apply(self, decision: OfferDecision, *, collection_id: int) -> Offer | None:
        if not decision.place or decision.new_price_eth is None:
            return None

        # Cancel existing offer first (best-effort), then submit the new one.
        with session_scope() as session:
            current = active_offer_for(session, collection_id, Marketplace.RESERVOIR)
            current_external_id = current.external_id if current else None
            current_id = current.id if current else None

        if current_external_id:
            await self._executor.cancel_bid(
                CancelIntent(external_id=current_external_id, marketplace="reservoir")
            )
            with session_scope() as session:
                if current_id is not None:
                    mark_offer_status(session, current_id, OfferStatus.CANCELLED)

        result = await self._executor.place_bid(
            BidIntent(
                chain=decision.chain,
                contract_address=decision.contract_address,
                price_eth=decision.new_price_eth,
                expiry_seconds=self._cfg.offers.expiry_seconds,
            )
        )
        if not result.success:
            log.warning(
                "offer_place_failed",
                contract=decision.contract_address,
                error=result.error,
            )
            return None

        offer = Offer(
            collection_id=collection_id,
            marketplace=Marketplace.RESERVOIR,
            external_id=result.external_id,
            price_eth=decision.new_price_eth,
            status=OfferStatus.ACTIVE,
            is_ours=True,
            expires_at=datetime.now(timezone.utc)
            + timedelta(seconds=self._cfg.offers.expiry_seconds),
            notes=(
                f"paper={result.paper};"
                f"best_competing={decision.best_competing_eth};"
                f"floor={decision.floor_eth};"
                f"reason={decision.reason}"
            ),
        )
        with session_scope() as session:
            record_offer(session, offer)
        log.info(
            "offer_placed",
            external_id=result.external_id,
            contract=decision.contract_address,
            price_eth=decision.new_price_eth,
            paper=result.paper,
        )
        return offer

    async def run_once(self) -> list[OfferDecision]:
        """Single sweep of the active watchlist."""
        with session_scope() as session:
            collections = list_active_collections(session)
            targets = [
                (
                    c.id,
                    c.chain,
                    c.contract_address,
                )
                for c in collections
            ]

        decisions: list[OfferDecision] = []
        for collection_id, chain, contract in targets:
            try:
                snap = await self._reservoir.fetch_collection_snapshot(chain, contract)
                floor_eth = snap.floor_eth if snap else None
                decision = await self.decide(
                    chain=chain,
                    contract_address=contract,
                    floor_eth=floor_eth,
                    collection_id=collection_id,
                )
                decisions.append(decision)
                await self.apply(decision, collection_id=collection_id)
            except Exception as exc:  # noqa: BLE001
                log.error(
                    "offer_loop_collection_failed",
                    contract=contract,
                    error=str(exc),
                )
        return decisions


def _to_marketplace(name: str | None) -> Marketplace | None:
    if not name:
        return None
    name = name.lower()
    if "blur" in name:
        return Marketplace.BLUR
    if "opensea" in name:
        return Marketplace.OPENSEA
    return Marketplace.RESERVOIR
