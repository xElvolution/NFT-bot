from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from app.utils.logger import get_logger

log = get_logger(__name__)

Handler = Callable[["DomainEvent"], Awaitable[None]]


@dataclass(slots=True)
class DomainEvent:
    name: str
    payload: dict


class EventBus:
    """Tiny in-process pub/sub. Decouples listeners (websocket, scheduler)
    from reactors (listing engine, telegram dispatcher, risk hooks).
    """

    def __init__(self) -> None:
        self._handlers: dict[str, list[Handler]] = {}
        self._lock = asyncio.Lock()

    def subscribe(self, event_name: str, handler: Handler) -> None:
        self._handlers.setdefault(event_name, []).append(handler)

    async def publish(self, event: DomainEvent) -> None:
        handlers = list(self._handlers.get(event.name, []))
        if not handlers:
            return
        async with self._lock:
            for handler in handlers:
                try:
                    await handler(event)
                except Exception as exc:  # noqa: BLE001
                    log.error(
                        "event_handler_failed",
                        event=event.name,
                        handler=getattr(handler, "__name__", str(handler)),
                        error=str(exc),
                    )


# Canonical event names — single source of truth.
class Events:
    OFFER_PLACED = "offer.placed"
    OFFER_OUTBID = "offer.outbid"
    OFFER_FILLED = "offer.filled"
    NFT_ACQUIRED = "nft.acquired"
    NFT_LISTED = "nft.listed"
    NFT_SOLD = "nft.sold"
    REPRICE = "listing.repriced"
    RISK_PAUSE = "risk.pause"
    COLLECTION_BLACKLISTED = "collection.blacklisted"
