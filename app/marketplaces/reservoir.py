from __future__ import annotations

from datetime import datetime, timezone

import httpx
from tenacity import retry, stop_after_attempt, wait_exponential

from app.config.loader import get_settings
from app.marketplaces.base import (
    CollectionSnapshot,
    MarketplaceReadClient,
    OrderbookListing,
    OrderbookOffer,
    PlacedOrderResult,
)
from app.utils.logger import get_logger

log = get_logger(__name__)


def _from_ts(value: int | float | str | None) -> datetime | None:
    if value is None:
        return None
    try:
        return datetime.fromtimestamp(float(value), tz=timezone.utc)
    except (ValueError, TypeError):
        return None


class ReservoirClient(MarketplaceReadClient):
    """Reservoir aggregator client.

    Reservoir wraps OpenSea/LooksRare/X2Y2/Blur orderbooks under one API and
    is the bot's primary read + execute surface. Endpoint shape:
    https://docs.reservoir.tools/reference
    """

    name = "reservoir"

    def __init__(self, http: httpx.AsyncClient | None = None) -> None:
        s = get_settings()
        self._base = s.reservoir_base_url.rstrip("/")
        self._api_key = s.reservoir_api_key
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
        # /collections/v7
        params = {
            "sortBy": sort_by,
            "limit": min(limit, 20),
            "includeTopBid": "true",
        }
        out: list[CollectionSnapshot] = []
        continuation: str | None = None
        fetched = 0
        while fetched < limit:
            if continuation:
                params["continuation"] = continuation
            data = await self._get("/collections/v7", params=params)
            for c in data.get("collections", []):
                snap = self._parse_collection(chain, c)
                if snap:
                    out.append(snap)
                    fetched += 1
                    if fetched >= limit:
                        break
            continuation = data.get("continuation")
            if not continuation:
                break
        return out

    async def fetch_collection_snapshot(
        self, chain: str, contract_address: str
    ) -> CollectionSnapshot | None:
        data = await self._get(
            "/collections/v7",
            params={"contract": contract_address, "includeTopBid": "true"},
        )
        items = data.get("collections", [])
        if not items:
            return None
        return self._parse_collection(chain, items[0])

    def _parse_collection(self, chain: str, c: dict) -> CollectionSnapshot | None:
        contract = (c.get("primaryContract") or c.get("id") or "").lower()
        if not contract:
            return None
        floor = c.get("floorAsk", {}).get("price", {}).get("amount", {}).get("native")
        best_offer = c.get("topBid", {}).get("price", {}).get("amount", {}).get("native")
        volume = c.get("volume", {}) or {}
        sales = c.get("salesCount", {}) or {}
        return CollectionSnapshot(
            chain=chain,
            contract_address=contract,
            slug=c.get("slug"),
            name=c.get("name"),
            floor_eth=float(floor) if floor is not None else None,
            best_offer_eth=float(best_offer) if best_offer is not None else None,
            volume_24h_eth=_as_float(volume.get("1day")),
            volume_7d_eth=_as_float(volume.get("7day")),
            sales_count_24h=_as_int(sales.get("1day")),
            holder_count=_as_int(c.get("ownerCount")),
            listing_count=_as_int(c.get("onSaleCount")),
            offer_count=_as_int(c.get("bidCount")),
        )

    async def fetch_top_offers(
        self, chain: str, contract_address: str, *, limit: int
    ) -> list[OrderbookOffer]:
        # /orders/bids/v6
        params = {
            "contracts": contract_address,
            "sortBy": "price",
            "limit": min(limit, 50),
            "status": "active",
        }
        data = await self._get("/orders/bids/v6", params=params)
        return [
            OrderbookOffer(
                marketplace=o.get("source", {}).get("name", "reservoir") or "reservoir",
                external_id=o.get("id"),
                price_eth=float(o.get("price", {}).get("amount", {}).get("native") or 0.0),
                maker=o.get("maker"),
                expires_at=_from_ts(o.get("validUntil")),
            )
            for o in data.get("orders", [])
        ]

    async def fetch_top_listings(
        self, chain: str, contract_address: str, *, limit: int
    ) -> list[OrderbookListing]:
        # /orders/asks/v5
        params = {
            "contracts": contract_address,
            "sortBy": "price",
            "limit": min(limit, 50),
            "status": "active",
        }
        data = await self._get("/orders/asks/v5", params=params)
        out: list[OrderbookListing] = []
        for o in data.get("orders", []):
            token_id = (o.get("criteria", {}).get("data", {}).get("token", {}) or {}).get("tokenId")
            out.append(
                OrderbookListing(
                    marketplace=o.get("source", {}).get("name", "reservoir") or "reservoir",
                    external_id=o.get("id"),
                    token_id=str(token_id) if token_id is not None else "",
                    price_eth=float(o.get("price", {}).get("amount", {}).get("native") or 0.0),
                    seller=o.get("maker"),
                    expires_at=_from_ts(o.get("validUntil")),
                )
            )
        return out

    # ----- Execute side (live mode) -----

    async def execute_bid(
        self,
        *,
        maker: str,
        contract_address: str,
        price_wei: int,
        expiration_seconds: int,
    ) -> PlacedOrderResult:
        """Submit a collection-wide bid via Reservoir's execute API.

        Note: full live execution requires returned step signing with eth-account
        and re-posting the signed payload. This method posts the order request;
        callers in live mode must wire it to a signer. In paper mode the
        PaperExecutor short-circuits this path entirely.
        """
        body = {
            "maker": maker,
            "params": [
                {
                    "collection": contract_address,
                    "weiPrice": str(price_wei),
                    "orderbook": "reservoir",
                    "orderKind": "seaport-v1.5",
                    "expirationTime": str(expiration_seconds),
                }
            ],
        }
        try:
            resp = await self._http.post(
                f"{self._base}/execute/bid/v5",
                json=body,
                headers=self._headers(),
            )
            resp.raise_for_status()
            data = resp.json()
            order_id = None
            for step in data.get("steps", []):
                for item in step.get("items", []):
                    if "orderId" in item:
                        order_id = item["orderId"]
            return PlacedOrderResult(
                marketplace=self.name,
                external_id=order_id,
                success=True,
                paper=False,
                raw=data,
            )
        except httpx.HTTPError as exc:
            log.warning("reservoir_execute_bid_failed", error=str(exc))
            return PlacedOrderResult(
                marketplace=self.name,
                external_id=None,
                success=False,
                paper=False,
                error=str(exc),
            )


def _as_float(v) -> float | None:
    try:
        return float(v) if v is not None else None
    except (TypeError, ValueError):
        return None


def _as_int(v) -> int | None:
    try:
        return int(v) if v is not None else None
    except (TypeError, ValueError):
        return None
