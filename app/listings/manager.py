from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.config.loader import get_config
from app.database.models import Listing, ListingStatus, Marketplace
from app.database.repositories import (
    active_listing_for,
    list_open_inventory,
    mark_listing_status,
    record_listing,
)
from app.database.session import session_scope
from app.events.bus import DomainEvent, EventBus, Events
from app.listings.pricing import minimum_profitable_price, target_listing_price
from app.marketplaces.executor import CancelIntent, Executor, ListingIntent
from app.marketplaces.reservoir import ReservoirClient
from app.pricing.floor import resolve_floor
from app.utils.logger import get_logger

log = get_logger(__name__)


class ListingManager:
    """Modules 6 (instant list), 7 (panic protection), 9 (reprice), 10 (ridiculous-floor)."""

    def __init__(
        self,
        bus: EventBus,
        executor: Executor | None = None,
        reservoir: ReservoirClient | None = None,
    ) -> None:
        self._bus = bus
        self._reservoir = reservoir or ReservoirClient()
        self._executor = executor or Executor(reservoir=self._reservoir)
        self._cfg = get_config()

    def attach(self) -> None:
        self._bus.subscribe(Events.NFT_ACQUIRED, self._on_nft_acquired)

    async def close(self) -> None:
        await self._reservoir.close()
        await self._executor.close()

    async def _on_nft_acquired(self, event: DomainEvent) -> None:
        """Module 6: list instantly after a buy."""
        payload = event.payload
        await self.list_one(
            inventory_id=payload["inventory_id"],
            chain=payload["chain"],
            contract_address=payload["contract_address"],
            token_id=payload["token_id"],
            cost_basis_eth=payload["cost_basis_eth"],
        )

    async def list_one(
        self,
        *,
        inventory_id: int,
        chain: str,
        contract_address: str,
        token_id: str,
        cost_basis_eth: float,
    ) -> Listing | None:
        listings_book = await self._reservoir.fetch_top_listings(
            chain, contract_address, limit=self._cfg.floor.top_n_listings
        )
        floor_ref = resolve_floor(
            [l.price_eth for l in listings_book],
            top_n=self._cfg.floor.top_n_listings,
            panic_gap_threshold=self._cfg.floor.panic_gap_threshold,
            ridiculous_gap_threshold=self._cfg.floor.ridiculous_gap_threshold,
        )
        if floor_ref.used_fallback:
            log.info(
                "listing_floor_fallback",
                contract=contract_address,
                reason=floor_ref.fallback_reason,
                raw=floor_ref.raw_lowest_eth,
                used=floor_ref.reference_eth,
            )

        profit_floor = minimum_profitable_price(
            cost_basis_eth=cost_basis_eth, cfg=self._cfg.listings
        )
        price = target_listing_price(
            reference_floor_eth=floor_ref.reference_eth,
            tick_size_eth=self._cfg.floor.tick_size_eth,
            profit_floor=profit_floor,
            cfg=self._cfg.listings,
        )
        if price is None:
            log.warning("listing_skipped_no_floor", contract=contract_address, token_id=token_id)
            return None

        result = await self._executor.place_listing(
            ListingIntent(
                chain=chain,
                contract_address=contract_address,
                token_id=token_id,
                price_eth=price,
                expiry_seconds=self._cfg.listings.expiry_seconds,
            )
        )
        if not result.success:
            log.warning(
                "listing_place_failed",
                contract=contract_address,
                token_id=token_id,
                error=result.error,
            )
            return None

        listing = Listing(
            inventory_id=inventory_id,
            marketplace=Marketplace.RESERVOIR,
            external_id=result.external_id,
            price_eth=price,
            status=ListingStatus.ACTIVE,
            expires_at=datetime.now(timezone.utc)
            + timedelta(seconds=self._cfg.listings.expiry_seconds),
        )
        with session_scope() as session:
            record_listing(session, listing)

        await self._bus.publish(
            DomainEvent(
                name=Events.NFT_LISTED,
                payload={
                    "inventory_id": inventory_id,
                    "contract_address": contract_address,
                    "token_id": token_id,
                    "price_eth": price,
                    "external_id": result.external_id,
                    "paper": result.paper,
                },
            )
        )
        return listing

    async def reprice_one(
        self,
        *,
        inventory_id: int,
        chain: str,
        contract_address: str,
        token_id: str,
        cost_basis_eth: float,
    ) -> Listing | None:
        """Module 9: continuously keep listings competitive without dipping below profit floor."""
        with session_scope() as session:
            existing = active_listing_for(session, inventory_id)
            existing_price = existing.price_eth if existing else None
            existing_id = existing.id if existing else None
            existing_external_id = existing.external_id if existing else None

        if existing is None:
            return await self.list_one(
                inventory_id=inventory_id,
                chain=chain,
                contract_address=contract_address,
                token_id=token_id,
                cost_basis_eth=cost_basis_eth,
            )

        listings_book = await self._reservoir.fetch_top_listings(
            chain, contract_address, limit=self._cfg.floor.top_n_listings
        )
        floor_ref = resolve_floor(
            [l.price_eth for l in listings_book],
            top_n=self._cfg.floor.top_n_listings,
            panic_gap_threshold=self._cfg.floor.panic_gap_threshold,
            ridiculous_gap_threshold=self._cfg.floor.ridiculous_gap_threshold,
        )
        market_floor = floor_ref.reference_eth
        if market_floor is None:
            return None

        # Are we already the floor or below it?
        if existing_price is not None and existing_price <= market_floor:
            return None

        profit_floor = minimum_profitable_price(
            cost_basis_eth=cost_basis_eth, cfg=self._cfg.listings
        )
        new_price = target_listing_price(
            reference_floor_eth=market_floor,
            tick_size_eth=self._cfg.floor.tick_size_eth,
            profit_floor=profit_floor,
            cfg=self._cfg.listings,
        )
        if new_price is None:
            return None
        if existing_price is not None and abs(new_price - existing_price) < self._cfg.floor.tick_size_eth / 2:
            return None
        if new_price < profit_floor.minimum_listing_eth - 1e-9:
            # Never go below cost + fees + royalty + min profit.
            return None

        # Cancel + repost.
        if existing_external_id:
            await self._executor.cancel_listing(
                CancelIntent(external_id=existing_external_id, marketplace="reservoir")
            )
            with session_scope() as session:
                if existing_id is not None:
                    mark_listing_status(session, existing_id, ListingStatus.REPRICED)

        result = await self._executor.place_listing(
            ListingIntent(
                chain=chain,
                contract_address=contract_address,
                token_id=token_id,
                price_eth=new_price,
                expiry_seconds=self._cfg.listings.expiry_seconds,
            )
        )
        if not result.success:
            log.warning("listing_reprice_failed", contract=contract_address, error=result.error)
            return None

        new_listing = Listing(
            inventory_id=inventory_id,
            marketplace=Marketplace.RESERVOIR,
            external_id=result.external_id,
            price_eth=new_price,
            status=ListingStatus.ACTIVE,
            expires_at=datetime.now(timezone.utc)
            + timedelta(seconds=self._cfg.listings.expiry_seconds),
        )
        with session_scope() as session:
            record_listing(session, new_listing)

        await self._bus.publish(
            DomainEvent(
                name=Events.REPRICE,
                payload={
                    "inventory_id": inventory_id,
                    "contract_address": contract_address,
                    "token_id": token_id,
                    "old_price_eth": existing_price,
                    "new_price_eth": new_price,
                    "paper": result.paper,
                },
            )
        )
        return new_listing

    async def reprice_all(self) -> int:
        with session_scope() as session:
            items = list_open_inventory(session)
            target = [
                (
                    it.id,
                    it.collection.chain,
                    it.collection.contract_address,
                    it.token_id,
                    it.cost_basis_eth,
                )
                for it in items
            ]
        repriced = 0
        for inventory_id, chain, contract, token_id, cost_basis in target:
            try:
                result = await self.reprice_one(
                    inventory_id=inventory_id,
                    chain=chain,
                    contract_address=contract,
                    token_id=token_id,
                    cost_basis_eth=cost_basis,
                )
                if result is not None:
                    repriced += 1
            except Exception as exc:  # noqa: BLE001
                log.error(
                    "reprice_failed",
                    inventory_id=inventory_id,
                    contract=contract,
                    error=str(exc),
                )
        return repriced
