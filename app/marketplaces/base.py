from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol


@dataclass(slots=True)
class CollectionSnapshot:
    """Aggregated marketplace view of a single collection at a point in time."""

    chain: str
    contract_address: str
    slug: str | None
    name: str | None
    floor_eth: float | None
    best_offer_eth: float | None
    volume_24h_eth: float | None
    volume_7d_eth: float | None
    sales_count_24h: int | None
    holder_count: int | None
    listing_count: int | None
    offer_count: int | None
    top_listings_eth: list[float] = field(default_factory=list)
    top_offers_eth: list[float] = field(default_factory=list)


@dataclass(slots=True)
class OrderbookOffer:
    marketplace: str
    external_id: str | None
    price_eth: float
    maker: str | None
    expires_at: datetime | None


@dataclass(slots=True)
class OrderbookListing:
    marketplace: str
    external_id: str | None
    token_id: str
    price_eth: float
    seller: str | None
    expires_at: datetime | None


@dataclass(slots=True)
class PlacedOrderResult:
    marketplace: str
    external_id: str | None
    success: bool
    paper: bool
    raw: dict | None = None
    error: str | None = None


class MarketplaceReadClient(Protocol):
    """Read-side marketplace operations: pricing, orderbook, history."""

    name: str

    async def fetch_collections(
        self, chain: str, *, limit: int, sort_by: str = "1DayVolume"
    ) -> list[CollectionSnapshot]: ...

    async def fetch_collection_snapshot(
        self, chain: str, contract_address: str
    ) -> CollectionSnapshot | None: ...

    async def fetch_top_offers(
        self, chain: str, contract_address: str, *, limit: int
    ) -> list[OrderbookOffer]: ...

    async def fetch_top_listings(
        self, chain: str, contract_address: str, *, limit: int
    ) -> list[OrderbookListing]: ...
