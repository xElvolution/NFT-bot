from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone

import websockets

from app.config.loader import get_settings
from app.events.bus import DomainEvent, EventBus, Events
from app.utils.logger import get_logger

log = get_logger(__name__)


class ReservoirWebsocketListener:
    """Subscribes to Reservoir's websocket and republishes interesting events.

    Channels of interest:
      * `sales.created` — fires when an order is filled. We use this for
        offer-fill detection (module 5).
      * `bids.updates` — used to opportunistically refresh competing-offer
        state when our top spot changes.
    """

    def __init__(self, bus: EventBus) -> None:
        self._bus = bus
        self._settings = get_settings()
        self._stop = asyncio.Event()

    async def stop(self) -> None:
        self._stop.set()

    async def run(self) -> None:
        url = self._settings.reservoir_ws_url
        if not url:
            log.warning("ws_listener_disabled", reason="no_url")
            return

        backoff = 1.0
        while not self._stop.is_set():
            try:
                async with websockets.connect(
                    url,
                    additional_headers=self._headers(),
                    ping_interval=30,
                    ping_timeout=15,
                ) as ws:
                    log.info("ws_connected", url=url)
                    await self._subscribe(ws)
                    backoff = 1.0
                    async for raw in ws:
                        if self._stop.is_set():
                            break
                        await self._handle(raw)
            except Exception as exc:  # noqa: BLE001
                log.warning("ws_disconnected", error=str(exc), retry_in=backoff)
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 60)

    def _headers(self) -> list[tuple[str, str]]:
        if self._settings.reservoir_api_key:
            return [("x-api-key", self._settings.reservoir_api_key)]
        return []

    async def _subscribe(self, ws) -> None:
        for event in ("sales.created", "bids.updates", "asks.updates"):
            await ws.send(json.dumps({"type": "subscribe", "event": event}))

    async def _handle(self, raw: str | bytes) -> None:
        try:
            msg = json.loads(raw)
        except json.JSONDecodeError:
            return

        event_type = msg.get("event")
        data = msg.get("data", {}) or {}

        if event_type == "sales.created":
            await self._bus.publish(
                DomainEvent(
                    name=Events.OFFER_FILLED,
                    payload={
                        "order_id": data.get("orderId"),
                        "order_source": data.get("orderSource"),
                        "order_kind": data.get("orderKind"),
                        "side": data.get("orderSide"),  # "bid" if our offer filled
                        "token": data.get("token", {}) or {},
                        "price": data.get("price", {}) or {},
                        "buyer": data.get("from"),
                        "seller": data.get("to"),
                        "tx_hash": data.get("txHash"),
                        "occurred_at": _ts(data.get("timestamp")),
                    },
                )
            )
        elif event_type in {"bids.updates", "asks.updates"}:
            await self._bus.publish(
                DomainEvent(
                    name="orderbook.update",
                    payload={"event_type": event_type, **data},
                )
            )


def _ts(v) -> str:
    if v is None:
        return datetime.now(timezone.utc).isoformat()
    try:
        return datetime.fromtimestamp(float(v), tz=timezone.utc).isoformat()
    except (TypeError, ValueError):
        return datetime.now(timezone.utc).isoformat()
