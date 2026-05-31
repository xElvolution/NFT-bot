from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select

from app.config.loader import get_config
from app.database.models import (
    Collection,
    InventoryItem,
    Marketplace,
    Offer,
    OfferStatus,
    Trade,
)
from app.database.repositories import (
    mark_offer_status,
    record_inventory,
    record_trade,
)
from app.database.session import session_scope
from app.events.bus import DomainEvent, EventBus, Events
from app.utils.logger import get_logger

log = get_logger(__name__)


class PurchaseDetector:
    """Reacts to OFFER_FILLED events: records acquisition, cost basis,
    and republishes NFT_ACQUIRED so the listing engine can fire instantly.

    Module 5 in the spec.
    """

    def __init__(self, bus: EventBus) -> None:
        self._bus = bus
        self._cfg = get_config()

    def attach(self) -> None:
        self._bus.subscribe(Events.OFFER_FILLED, self._on_offer_filled)

    async def _on_offer_filled(self, event: DomainEvent) -> None:
        payload = event.payload
        order_id = payload.get("order_id")
        # We only care when one of OUR bids was hit. side == "bid" means the
        # filled order was a bid, and we tag our own bids in the DB.
        if payload.get("side") != "bid":
            return
        if not order_id:
            return

        price_native = (payload.get("price") or {}).get("amount", {}).get("native")
        if price_native is None:
            return
        price_eth = float(price_native)

        token = payload.get("token") or {}
        token_id = str(token.get("tokenId") or "")
        contract = (token.get("contract") or "").lower()
        if not contract:
            return

        with session_scope() as session:
            offer = session.scalar(
                select(Offer).where(Offer.external_id == order_id, Offer.is_ours.is_(True))
            )
            if not offer:
                # Not one of our bids.
                return
            collection = session.get(Collection, offer.collection_id)
            if not collection:
                return

            mark_offer_status(session, offer.id, OfferStatus.FILLED)

            inventory = InventoryItem(
                collection_id=collection.id,
                token_id=token_id,
                cost_basis_eth=price_eth,
                acquired_at=datetime.now(timezone.utc),
                acquired_via_offer_id=offer.id,
            )
            record_inventory(session, inventory)

            trade = Trade(
                collection_id=collection.id,
                token_id=token_id,
                side="buy",
                price_eth=price_eth,
                marketplace=offer.marketplace or Marketplace.RESERVOIR,
                external_id=order_id,
                inventory_id=inventory.id,
            )
            record_trade(session, trade)

            log.info(
                "offer_filled_recorded",
                contract=contract,
                token_id=token_id,
                cost_basis_eth=price_eth,
                inventory_id=inventory.id,
            )
            acquired_payload = {
                "inventory_id": inventory.id,
                "collection_id": collection.id,
                "chain": collection.chain,
                "contract_address": collection.contract_address,
                "token_id": token_id,
                "cost_basis_eth": price_eth,
            }

        # Publish after the transaction commits so listing logic sees the row.
        await self._bus.publish(
            DomainEvent(name=Events.NFT_ACQUIRED, payload=acquired_payload)
        )
