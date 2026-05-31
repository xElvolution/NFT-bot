from __future__ import annotations

from pydantic import BaseModel, Field, field_validator


class ScannerConfig(BaseModel):
    refresh_interval_seconds: int = Field(gt=0)
    watchlist_size: int = Field(gt=0)
    page_size: int = Field(gt=0, le=200)
    chains: list[str]


class FiltersConfig(BaseModel):
    min_24h_volume: float = Field(ge=0)
    min_7d_volume: float = Field(ge=0)
    min_sales_count_24h: int = Field(ge=0)
    min_holder_count: int = Field(ge=0)
    min_listing_count: int = Field(ge=0)
    min_spread_percent: float = Field(ge=0)
    max_listing_concentration: float = Field(ge=0, le=1)
    blacklist: list[str] = []


class ScoringConfig(BaseModel):
    spread_weight: float = Field(ge=0)
    volume_weight: float = Field(ge=0)
    liquidity_weight: float = Field(ge=0)
    sales_velocity_weight: float = Field(ge=0)
    volume_reference_eth: float = Field(gt=0)
    liquidity_reference_offers: int = Field(gt=0)
    sales_velocity_reference_per_hour: float = Field(gt=0)


class FloorConfig(BaseModel):
    top_n_listings: int = Field(gt=0)
    tick_size_eth: float = Field(gt=0)
    panic_gap_threshold: float = Field(ge=0, le=1)
    ridiculous_gap_threshold: float = Field(ge=0, le=1)


class OffersConfig(BaseModel):
    outbid_increment_eth: float = Field(gt=0)
    max_offer_ratio: float = Field(gt=0, le=1)
    abnormal_offer_threshold: float = Field(gt=0, le=1)
    refresh_interval_seconds: int = Field(gt=0)
    expiry_seconds: int = Field(gt=0)
    min_competing_offers: int = Field(ge=0)

    @field_validator("abnormal_offer_threshold")
    @classmethod
    def abnormal_must_exceed_max_offer(cls, v: float, info) -> float:
        # Abnormal threshold rejects offers ABOVE floor * v. It must be at
        # least as high as the bot's own max bid ratio, otherwise the bot
        # would consider its own legitimate offers "abnormal".
        max_ratio = info.data.get("max_offer_ratio")
        if max_ratio is not None and v < max_ratio:
            raise ValueError(
                f"abnormal_offer_threshold ({v}) must be >= max_offer_ratio ({max_ratio})"
            )
        return v


class ListingsConfig(BaseModel):
    undercut_floor_by_tick: bool
    minimum_profit_eth: float = Field(ge=0)
    minimum_profit_percent: float = Field(ge=0)
    marketplace_fee_percent: float = Field(ge=0, le=100)
    royalty_percent_default: float = Field(ge=0, le=100)
    reprice_interval_seconds: int = Field(gt=0)
    expiry_seconds: int = Field(gt=0)


class InventoryConfig(BaseModel):
    max_inventory_per_collection: int = Field(ge=0)
    max_capital_per_collection_eth: float = Field(ge=0)
    max_total_inventory: int = Field(ge=0)
    max_total_capital_eth: float = Field(ge=0)
    stale_holding_hours: int = Field(ge=0)


class WashConfig(BaseModel):
    min_volume_for_check_eth: float = Field(ge=0)
    suspicious_unique_wallets: int = Field(ge=0)
    repeat_wallet_ratio: float = Field(ge=0, le=1)


class RiskConfig(BaseModel):
    volume_collapse_ratio: float = Field(ge=0, le=1)
    sales_velocity_floor_per_hour: float = Field(ge=0)
    min_valid_offers: int = Field(ge=0)
    floor_crash_percent: float = Field(ge=0)
    floor_crash_window_minutes: int = Field(gt=0)
    wash: WashConfig
    pause_cooldown_minutes: int = Field(ge=0)


class TelegramEvents(BaseModel):
    offer_placed: bool = True
    offer_outbid: bool = True
    offer_filled: bool = True
    nft_listed: bool = True
    nft_sold: bool = True
    reprice: bool = True
    risk_pause: bool = True
    collection_blacklisted: bool = True


class TelegramConfig(BaseModel):
    enabled: bool
    min_seconds_between_duplicates: int = Field(ge=0)
    events: TelegramEvents


class NotificationsConfig(BaseModel):
    telegram: TelegramConfig


class TradingConfig(BaseModel):
    mode: str
    enabled_marketplaces: list[str]
    strict_safety: bool

    @field_validator("mode")
    @classmethod
    def validate_mode(cls, v: str) -> str:
        v = v.lower()
        if v not in {"paper", "live"}:
            raise ValueError("trading.mode must be 'paper' or 'live'")
        return v


class SchedulerConfig(BaseModel):
    scanner_interval_seconds: int = Field(gt=0)
    offer_loop_interval_seconds: int = Field(gt=0)
    listing_loop_interval_seconds: int = Field(gt=0)
    reprice_loop_interval_seconds: int = Field(gt=0)
    risk_loop_interval_seconds: int = Field(gt=0)
    inventory_loop_interval_seconds: int = Field(gt=0)


class AppConfig(BaseModel):
    scanner: ScannerConfig
    filters: FiltersConfig
    scoring: ScoringConfig
    floor: FloorConfig
    offers: OffersConfig
    listings: ListingsConfig
    inventory: InventoryConfig
    risk: RiskConfig
    notifications: NotificationsConfig
    trading: TradingConfig
    scheduler: SchedulerConfig
