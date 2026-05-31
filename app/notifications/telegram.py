from __future__ import annotations

import asyncio
from time import monotonic

import httpx

from app.config.loader import get_config, get_settings
from app.events.bus import DomainEvent, EventBus, Events
from app.utils.logger import get_logger

log = get_logger(__name__)


class TelegramNotifier:
    """Module 14: route domain events to a Telegram chat.

    Uses the bot HTTP API directly via httpx to keep dependencies thin.
    Per-event toggles and a duplicate-suppression window come from config.
    """

    def __init__(self, bus: EventBus) -> None:
        self._bus = bus
        self._settings = get_settings()
        self._cfg = get_config().notifications.telegram
        self._http = httpx.AsyncClient(timeout=10.0)
        self._lock = asyncio.Lock()
        self._dedup: dict[tuple[str, str], float] = {}

    @property
    def enabled(self) -> bool:
        return (
            self._cfg.enabled
            and bool(self._settings.telegram_bot_token)
            and bool(self._settings.telegram_chat_id)
        )

    def attach(self) -> None:
        if not self._cfg.enabled:
            log.info("telegram_disabled_by_config")
            return
        self._bus.subscribe(Events.OFFER_PLACED, self._offer_placed)
        self._bus.subscribe(Events.OFFER_OUTBID, self._offer_outbid)
        self._bus.subscribe(Events.OFFER_FILLED, self._offer_filled)
        self._bus.subscribe(Events.NFT_LISTED, self._nft_listed)
        self._bus.subscribe(Events.NFT_SOLD, self._nft_sold)
        self._bus.subscribe(Events.REPRICE, self._reprice)
        self._bus.subscribe(Events.RISK_PAUSE, self._risk_pause)
        self._bus.subscribe(Events.COLLECTION_BLACKLISTED, self._blacklisted)

    async def close(self) -> None:
        await self._http.aclose()

    async def _send(self, key: tuple[str, str], text: str) -> None:
        if not self.enabled:
            return
        async with self._lock:
            last = self._dedup.get(key)
            now = monotonic()
            if last is not None and (now - last) < self._cfg.min_seconds_between_duplicates:
                return
            self._dedup[key] = now

        url = f"https://api.telegram.org/bot{self._settings.telegram_bot_token}/sendMessage"
        try:
            await self._http.post(
                url,
                json={
                    "chat_id": self._settings.telegram_chat_id,
                    "text": text,
                    "parse_mode": "Markdown",
                    "disable_web_page_preview": True,
                },
            )
        except httpx.HTTPError as exc:
            log.warning("telegram_send_failed", error=str(exc))

    # ---- Handlers ----

    async def _offer_placed(self, event: DomainEvent) -> None:
        if not self._cfg.events.offer_placed:
            return
        p = event.payload
        key = ("offer_placed", str(p.get("contract_address") or ""))
        await self._send(
            key,
            f"*Offer placed*\n`{p.get('contract_address')}`\nPrice: {p.get('price_eth')} ETH",
        )

    async def _offer_outbid(self, event: DomainEvent) -> None:
        if not self._cfg.events.offer_outbid:
            return
        p = event.payload
        key = ("offer_outbid", str(p.get("contract_address") or ""))
        await self._send(
            key,
            f"*Outbid*\n`{p.get('contract_address')}`\nNew best: {p.get('new_best_eth')} ETH",
        )

    async def _offer_filled(self, event: DomainEvent) -> None:
        if not self._cfg.events.offer_filled:
            return
        p = event.payload
        token = (p.get("token") or {})
        contract = (token.get("contract") or "").lower()
        if not contract:
            return
        key = ("offer_filled", f"{contract}:{token.get('tokenId')}")
        price = (p.get("price") or {}).get("amount", {}).get("native")
        await self._send(
            key,
            f"*Offer filled*\n`{contract}` #{token.get('tokenId')}\nFill: {price} ETH",
        )

    async def _nft_listed(self, event: DomainEvent) -> None:
        if not self._cfg.events.nft_listed:
            return
        p = event.payload
        key = ("nft_listed", f"{p.get('contract_address')}:{p.get('token_id')}")
        await self._send(
            key,
            f"*Listed*\n`{p.get('contract_address')}` #{p.get('token_id')}\nPrice: {p.get('price_eth')} ETH",
        )

    async def _nft_sold(self, event: DomainEvent) -> None:
        if not self._cfg.events.nft_sold:
            return
        p = event.payload
        key = ("nft_sold", f"{p.get('collection_id')}:{p.get('token_id')}")
        await self._send(
            key,
            f"*Sold*\n#{p.get('token_id')}\nPrice: {p.get('price_eth')} ETH\nPnL: {p.get('pnl_eth')} ETH",
        )

    async def _reprice(self, event: DomainEvent) -> None:
        if not self._cfg.events.reprice:
            return
        p = event.payload
        key = ("reprice", f"{p.get('contract_address')}:{p.get('token_id')}")
        await self._send(
            key,
            f"*Repriced*\n`{p.get('contract_address')}` #{p.get('token_id')}\n"
            f"{p.get('old_price_eth')} -> {p.get('new_price_eth')} ETH",
        )

    async def _risk_pause(self, event: DomainEvent) -> None:
        if not self._cfg.events.risk_pause:
            return
        p = event.payload
        key = ("risk_pause", str(p.get("contract_address") or p.get("collection_id")))
        reasons = ", ".join(p.get("reasons") or [])
        await self._send(
            key,
            f"*Risk pause*\n`{p.get('contract_address')}`\nReasons: {reasons}\n"
            f"Cooldown: {p.get('cooldown_minutes')}m",
        )

    async def _blacklisted(self, event: DomainEvent) -> None:
        if not self._cfg.events.collection_blacklisted:
            return
        p = event.payload
        key = ("blacklisted", str(p.get("contract_address") or ""))
        await self._send(
            key,
            f"*Blacklisted*\n`{p.get('contract_address')}`\nReason: {p.get('reason')}",
        )
