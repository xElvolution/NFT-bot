from __future__ import annotations

import uuid
from dataclasses import dataclass

from app.config.loader import get_config, get_settings
from app.marketplaces.base import PlacedOrderResult
from app.marketplaces.reservoir import ReservoirClient
from app.utils.logger import get_logger

log = get_logger(__name__)


@dataclass(slots=True)
class BidIntent:
    chain: str
    contract_address: str
    price_eth: float
    expiry_seconds: int
    marketplace: str = "reservoir"


@dataclass(slots=True)
class ListingIntent:
    chain: str
    contract_address: str
    token_id: str
    price_eth: float
    expiry_seconds: int
    marketplace: str = "reservoir"


@dataclass(slots=True)
class CancelIntent:
    external_id: str
    marketplace: str = "reservoir"


class Executor:
    """Single seam between strategy code and on-chain order submission.

    Paper mode: produces deterministic fake order IDs and never touches the
        marketplace execute endpoints. All other components see identical
        return shapes so the strategy can be exercised end-to-end without
        a wallet.

    Live mode: routes to the configured marketplace's execute endpoint.
        Today only Reservoir is wired up; OpenSea/Blur direct execution
        can be added behind the same interface.
    """

    def __init__(self, reservoir: ReservoirClient | None = None) -> None:
        self._reservoir = reservoir or ReservoirClient()
        self._cfg = get_config()
        self._settings = get_settings()

    @property
    def is_paper(self) -> bool:
        return self._cfg.trading.mode == "paper"

    @property
    def is_live(self) -> bool:
        return self._cfg.trading.mode == "live"

    def _wallet(self) -> str | None:
        return self._settings.wallet_address

    async def close(self) -> None:
        await self._reservoir.close()

    # ----- Bids -----

    async def place_bid(self, intent: BidIntent) -> PlacedOrderResult:
        if self.is_paper:
            external_id = f"paper-bid-{uuid.uuid4().hex[:12]}"
            log.info(
                "paper_bid_placed",
                external_id=external_id,
                price_eth=intent.price_eth,
                collection=intent.contract_address,
            )
            return PlacedOrderResult(
                marketplace=intent.marketplace,
                external_id=external_id,
                success=True,
                paper=True,
            )

        if not self._wallet():
            return PlacedOrderResult(
                marketplace=intent.marketplace,
                external_id=None,
                success=False,
                paper=False,
                error="wallet_not_configured",
            )

        price_wei = int(intent.price_eth * 1e18)
        return await self._reservoir.execute_bid(
            maker=self._wallet(),  # type: ignore[arg-type]
            contract_address=intent.contract_address,
            price_wei=price_wei,
            expiration_seconds=intent.expiry_seconds,
        )

    async def cancel_bid(self, intent: CancelIntent) -> PlacedOrderResult:
        if self.is_paper:
            return PlacedOrderResult(
                marketplace=intent.marketplace,
                external_id=intent.external_id,
                success=True,
                paper=True,
            )
        # Live cancel via Reservoir execute/cancel endpoint requires user-signed
        # cancellations; left as a wired stub until signer is added.
        log.warning("live_cancel_not_implemented", external_id=intent.external_id)
        return PlacedOrderResult(
            marketplace=intent.marketplace,
            external_id=intent.external_id,
            success=False,
            paper=False,
            error="live_cancel_not_implemented",
        )

    # ----- Listings -----

    async def place_listing(self, intent: ListingIntent) -> PlacedOrderResult:
        if self.is_paper:
            external_id = f"paper-list-{uuid.uuid4().hex[:12]}"
            log.info(
                "paper_listing_placed",
                external_id=external_id,
                price_eth=intent.price_eth,
                collection=intent.contract_address,
                token_id=intent.token_id,
            )
            return PlacedOrderResult(
                marketplace=intent.marketplace,
                external_id=external_id,
                success=True,
                paper=True,
            )

        log.warning("live_listing_not_implemented", token_id=intent.token_id)
        return PlacedOrderResult(
            marketplace=intent.marketplace,
            external_id=None,
            success=False,
            paper=False,
            error="live_listing_not_implemented",
        )

    async def cancel_listing(self, intent: CancelIntent) -> PlacedOrderResult:
        if self.is_paper:
            return PlacedOrderResult(
                marketplace=intent.marketplace,
                external_id=intent.external_id,
                success=True,
                paper=True,
            )
        log.warning("live_listing_cancel_not_implemented", external_id=intent.external_id)
        return PlacedOrderResult(
            marketplace=intent.marketplace,
            external_id=intent.external_id,
            success=False,
            paper=False,
            error="live_cancel_not_implemented",
        )
