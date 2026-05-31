from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel


class CollectionOut(BaseModel):
    id: int
    chain: str
    contract_address: str
    slug: str | None
    name: str | None
    active: bool
    blacklisted: bool
    paused_until: datetime | None


class MetricOut(BaseModel):
    floor_eth: float | None
    median_top_n_floor_eth: float | None
    best_offer_eth: float | None
    spread_percent: float | None
    volume_24h_eth: float | None
    volume_7d_eth: float | None
    sales_count_24h: int | None
    holder_count: int | None
    listing_count: int | None
    offer_count: int | None
    score: float | None
    observed_at: datetime


class OpportunityOut(BaseModel):
    collection_id: int
    contract_address: str
    name: str | None
    floor_eth: float | None
    best_offer_eth: float | None
    spread_percent: float | None
    score: float


class OfferOut(BaseModel):
    id: int
    collection_id: int
    marketplace: str
    external_id: str | None
    price_eth: float
    status: str
    placed_at: datetime
    expires_at: datetime | None
    filled_at: datetime | None


class InventoryOut(BaseModel):
    id: int
    collection_id: int
    token_id: str
    cost_basis_eth: float
    acquired_at: datetime
    sold: bool
    sale_price_eth: float | None
    realized_pnl_eth: float | None


class ListingOut(BaseModel):
    id: int
    inventory_id: int
    marketplace: str
    external_id: str | None
    price_eth: float
    status: str
    listed_at: datetime
    expires_at: datetime | None


class TradeOut(BaseModel):
    id: int
    collection_id: int
    token_id: str
    side: str
    price_eth: float
    marketplace: str
    occurred_at: datetime
    pnl_eth: float | None


class RiskEventOut(BaseModel):
    id: int
    collection_id: int | None
    event_type: str
    severity: str
    details: str | None
    paused_until: datetime | None
    created_at: datetime


class PnLOut(BaseModel):
    realized_pnl_eth: float
    unrealized_pnl_eth: float
    open_count: int
    open_capital_eth: float


class HealthOut(BaseModel):
    status: str
    trading_mode: str
    active_collections: int
    open_inventory: int
