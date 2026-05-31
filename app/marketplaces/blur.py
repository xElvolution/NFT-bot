from __future__ import annotations

from app.config.loader import get_settings
from app.marketplaces.base import (
    CollectionSnapshot,
    MarketplaceReadClient,
    OrderbookListing,
    OrderbookOffer,
)
from app.utils.logger import get_logger

log = get_logger(__name__)


class BlurClient(MarketplaceReadClient):
    """Blur integration stub.

    Blur's API is partner-gated; without a partner key the bot relies on
    Reservoir's aggregated Blur orders. When BLUR_API_KEY is present the
    direct endpoints can be wired in here.
    """

    name = "blur"

    def __init__(self) -> None:
        self._api_key = get_settings().blur_api_key
        if not self._api_key:
            log.info("blur_client_disabled", reason="no_api_key")

    @property
    def enabled(self) -> bool:
        return bool(self._api_key)

    async def fetch_collections(
        self, chain: str, *, limit: int, sort_by: str = "1DayVolume"
    ) -> list[CollectionSnapshot]:
        return []

    async def fetch_collection_snapshot(
        self, chain: str, contract_address: str
    ) -> CollectionSnapshot | None:
        return None

    async def fetch_top_offers(
        self, chain: str, contract_address: str, *, limit: int
    ) -> list[OrderbookOffer]:
        return []

    async def fetch_top_listings(
        self, chain: str, contract_address: str, *, limit: int
    ) -> list[OrderbookListing]:
        return []
