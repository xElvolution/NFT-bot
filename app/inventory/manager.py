from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config.loader import get_config
from app.database.models import (
    Collection,
    InventoryItem,
    Listing,
    ListingStatus,
    Marketplace,
    Trade,
)
from app.database.repositories import (
    list_open_inventory,
    mark_inventory_sold,
    open_inventory_for_collection,
    record_trade,
)
from app.database.session import session_scope
from app.events.bus import DomainEvent, EventBus, Events
from app.marketplaces.reservoir import ReservoirClient
from app.utils.logger import get_logger

log = get_logger(__name__)


@dataclass(slots=True)
class InventorySummary:
    open_count: int
    open_capital_eth: float
    realized_pnl_eth: float
    unrealized_pnl_eth: float


@dataclass(slots=True)
class CapacityCheck:
    allowed: bool
    reasons: list[str]


class InventoryManager:
    """Module 12: caps, PnL, holding duration, stale-cleanup hooks."""

    def __init__(self, bus: EventBus, reservoir: ReservoirClient | None = None) -> None:
        self._bus = bus
        self._reservoir = reservoir or ReservoirClient()
        self._cfg = get_config()

    async def close(self) -> None:
        await self._reservoir.close()

    def check_capacity(
        self,
        *,
        collection_id: int,
        prospective_cost_eth: float,
    ) -> CapacityCheck:
        cfg = self._cfg.inventory
        with session_scope() as session:
            per_collection = open_inventory_for_collection(session, collection_id)
            all_open = list_open_inventory(session)

        reasons: list[str] = []
        if len(per_collection) >= cfg.max_inventory_per_collection:
            reasons.append(f"per_collection>={cfg.max_inventory_per_collection}")
        per_collection_capital = sum(it.cost_basis_eth for it in per_collection)
        if per_collection_capital + prospective_cost_eth > cfg.max_capital_per_collection_eth:
            reasons.append(
                f"per_collection_capital>{cfg.max_capital_per_collection_eth}"
            )
        if len(all_open) >= cfg.max_total_inventory:
            reasons.append(f"total>{cfg.max_total_inventory}")
        total_capital = sum(it.cost_basis_eth for it in all_open)
        if total_capital + prospective_cost_eth > cfg.max_total_capital_eth:
            reasons.append(f"total_capital>{cfg.max_total_capital_eth}")
        return CapacityCheck(allowed=not reasons, reasons=reasons)

    def summary(self) -> InventorySummary:
        with session_scope() as session:
            open_items = list_open_inventory(session)
            open_count = len(open_items)
            open_capital = sum(it.cost_basis_eth for it in open_items)
            realized = session.scalar(
                select(func.coalesce(func.sum(InventoryItem.realized_pnl_eth), 0.0)).where(
                    InventoryItem.sold.is_(True)
                )
            ) or 0.0

            # Unrealized: mark to current best collection-offer per collection.
            collection_ids = {it.collection_id for it in open_items}
            best_bid_by_collection: dict[int, float] = {}
            for cid in collection_ids:
                # Use the latest snapshot stored in metrics (best_offer_eth).
                stmt = (
                    select(Collection)
                    .where(Collection.id == cid)
                )
                collection = session.scalar(stmt)
                if not collection or not collection.metrics_history:
                    continue
                latest_metric = max(
                    collection.metrics_history,
                    key=lambda m: m.observed_at or datetime.min.replace(tzinfo=timezone.utc),
                )
                if latest_metric.best_offer_eth:
                    best_bid_by_collection[cid] = latest_metric.best_offer_eth

            unrealized = 0.0
            for it in open_items:
                mark = best_bid_by_collection.get(it.collection_id)
                if mark is not None:
                    unrealized += mark - it.cost_basis_eth

        return InventorySummary(
            open_count=open_count,
            open_capital_eth=open_capital,
            realized_pnl_eth=float(realized),
            unrealized_pnl_eth=unrealized,
        )

    async def reconcile_sales(self) -> int:
        """Mark inventory sold when a listing transitions to SOLD.

        In paper mode we approximate this by treating expired listings as
        held (no fake fills). In live mode the websocket sales feed updates
        listing status to SOLD; we propagate that into inventory + Trade rows.
        """
        sold = 0
        now = datetime.now(timezone.utc)
        with session_scope() as session:
            # Listings recently marked SOLD that don't yet have a Trade row.
            stmt = (
                select(Listing, InventoryItem)
                .join(InventoryItem, Listing.inventory_id == InventoryItem.id)
                .where(
                    Listing.status == ListingStatus.SOLD,
                    InventoryItem.sold.is_(False),
                )
            )
            for listing, item in session.execute(stmt).all():
                pnl = listing.price_eth - item.cost_basis_eth
                mark_inventory_sold(
                    session,
                    item.id,
                    sale_price_eth=listing.price_eth,
                    realized_pnl_eth=pnl,
                )
                record_trade(
                    session,
                    Trade(
                        collection_id=item.collection_id,
                        token_id=item.token_id,
                        side="sell",
                        price_eth=listing.price_eth,
                        marketplace=listing.marketplace or Marketplace.RESERVOIR,
                        external_id=listing.external_id,
                        occurred_at=listing.sold_at or now,
                        pnl_eth=pnl,
                        inventory_id=item.id,
                    ),
                )
                sold += 1
                await self._bus.publish(
                    DomainEvent(
                        name=Events.NFT_SOLD,
                        payload={
                            "inventory_id": item.id,
                            "collection_id": item.collection_id,
                            "token_id": item.token_id,
                            "price_eth": listing.price_eth,
                            "pnl_eth": pnl,
                        },
                    )
                )
        return sold
