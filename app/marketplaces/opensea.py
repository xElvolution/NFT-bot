from __future__ import annotations

import httpx
from tenacity import retry, stop_after_attempt, wait_exponential

from app.config.loader import get_settings
from app.marketplaces.base import (
    CollectionSnapshot,
    MarketplaceReadClient,
    OrderbookListing,
    OrderbookOffer,
)
from app.utils.logger import get_logger

log = get_logger(__name__)


class OpenSeaClient(MarketplaceReadClient):
    """OpenSea API client (read-side complement to Reservoir).

    Reservoir already aggregates OpenSea data, so this client is used
    primarily as a sanity check and for OpenSea-specific endpoints
    (collection stats, slug resolution) when the Reservoir mirror lags.
    """

    name = "opensea"

    def __init__(self, http: httpx.AsyncClient | None = None) -> None:
        s = get_settings()
        self._base = s.opensea_base_url.rstrip("/")
        self._api_key = s.opensea_api_key
        self._http = http or httpx.AsyncClient(
            timeout=httpx.Timeout(15.0, connect=5.0),
            headers=self._headers(),
        )

    def _headers(self) -> dict[str, str]:
        h = {"accept": "application/json"}
        if self._api_key:
            h["x-api-key"] = self._api_key
        return h

    async def close(self) -> None:
        await self._http.aclose()

    @retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=0.5, max=5))
    async def _get(self, path: str, params: dict | None = None) -> dict:
        url = f"{self._base}{path}"
        resp = await self._http.get(url, params=params)
        resp.raise_for_status()
        return resp.json()

    async def fetch_collections(
        self, chain: str, *, limit: int, sort_by: str = "1DayVolume"
    ) -> list[CollectionSnapshot]:
        # OpenSea v2 doesn't expose a single "top collections" endpoint with this shape.
        # We return an empty list here and rely on Reservoir for discovery —
        # OpenSea is reserved for per-collection enrichment.
        return []

    async def fetch_collection_snapshot(
        self, chain: str, contract_address: str
    ) -> CollectionSnapshot | None:
        if not self._api_key:
            return None
        try:
            data = await self._get(f"/api/v2/chain/{chain}/contract/{contract_address}")
        except httpx.HTTPError as exc:
            log.warning("opensea_snapshot_failed", error=str(exc))
            return None
        stats = data.get("stats", {}) or {}
        return CollectionSnapshot(
            chain=chain,
            contract_address=contract_address.lower(),
            slug=data.get("collection"),
            name=data.get("name"),
            floor_eth=_f(stats.get("floor_price")),
            best_offer_eth=None,
            volume_24h_eth=_f(stats.get("one_day_volume")),
            volume_7d_eth=_f(stats.get("seven_day_volume")),
            sales_count_24h=_i(stats.get("one_day_sales")),
            holder_count=_i(stats.get("num_owners")),
            listing_count=None,
            offer_count=None,
        )

    async def fetch_top_offers(
        self, chain: str, contract_address: str, *, limit: int
    ) -> list[OrderbookOffer]:
        return []

    async def fetch_top_listings(
        self, chain: str, contract_address: str, *, limit: int
    ) -> list[OrderbookListing]:
        return []


def _f(v) -> float | None:
    try:
        return float(v) if v is not None else None
    except (TypeError, ValueError):
        return None


def _i(v) -> int | None:
    try:
        return int(v) if v is not None else None
    except (TypeError, ValueError):
        return None
