from __future__ import annotations

import enum
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class Marketplace(str, enum.Enum):
    RESERVOIR = "reservoir"
    OPENSEA = "opensea"
    BLUR = "blur"


class OfferStatus(str, enum.Enum):
    PENDING = "pending"
    ACTIVE = "active"
    OUTBID = "outbid"
    FILLED = "filled"
    EXPIRED = "expired"
    CANCELLED = "cancelled"
    REJECTED = "rejected"


class ListingStatus(str, enum.Enum):
    PENDING = "pending"
    ACTIVE = "active"
    SOLD = "sold"
    REPRICED = "repriced"
    EXPIRED = "expired"
    CANCELLED = "cancelled"


class IgnoredOfferReason(str, enum.Enum):
    ABNORMAL = "abnormal"
    INSUFFICIENT_BOOK = "insufficient_book"
    BLACKLISTED_COLLECTION = "blacklisted_collection"


class RiskEventType(str, enum.Enum):
    VOLUME_COLLAPSE = "volume_collapse"
    SALES_COLLAPSE = "sales_collapse"
    THIN_ORDER_BOOK = "thin_order_book"
    FLOOR_CRASH = "floor_crash"
    WASH_SUSPECTED = "wash_suspected"
    MANUAL_PAUSE = "manual_pause"


class Collection(Base):
    __tablename__ = "collections"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    chain: Mapped[str] = mapped_column(String(32), index=True)
    contract_address: Mapped[str] = mapped_column(String(64), index=True)
    slug: Mapped[str | None] = mapped_column(String(255), index=True)
    name: Mapped[str | None] = mapped_column(String(255))

    active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    blacklisted: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    paused_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    metrics_history: Mapped[list["CollectionMetric"]] = relationship(
        back_populates="collection", cascade="all, delete-orphan"
    )
    inventory: Mapped[list["InventoryItem"]] = relationship(back_populates="collection")

    __table_args__ = (
        UniqueConstraint("chain", "contract_address", name="uq_collection_chain_contract"),
    )


class CollectionMetric(Base):
    """Time-series snapshot of marketplace state for a collection."""

    __tablename__ = "collection_metrics"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    collection_id: Mapped[int] = mapped_column(
        ForeignKey("collections.id", ondelete="CASCADE"), index=True
    )

    floor_eth: Mapped[float | None] = mapped_column(Float)
    median_top_n_floor_eth: Mapped[float | None] = mapped_column(Float)
    best_offer_eth: Mapped[float | None] = mapped_column(Float)
    spread_percent: Mapped[float | None] = mapped_column(Float)

    volume_24h_eth: Mapped[float | None] = mapped_column(Float)
    volume_7d_eth: Mapped[float | None] = mapped_column(Float)
    sales_count_24h: Mapped[int | None] = mapped_column(Integer)
    holder_count: Mapped[int | None] = mapped_column(Integer)
    listing_count: Mapped[int | None] = mapped_column(Integer)
    offer_count: Mapped[int | None] = mapped_column(Integer)

    listing_concentration: Mapped[float | None] = mapped_column(Float)
    sales_velocity_per_hour: Mapped[float | None] = mapped_column(Float)
    score: Mapped[float | None] = mapped_column(Float)

    observed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )

    collection: Mapped[Collection] = relationship(back_populates="metrics_history")

    __table_args__ = (
        Index("ix_metrics_collection_observed", "collection_id", "observed_at"),
    )


class Offer(Base):
    __tablename__ = "offers"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    collection_id: Mapped[int] = mapped_column(
        ForeignKey("collections.id", ondelete="CASCADE"), index=True
    )
    marketplace: Mapped[Marketplace] = mapped_column(Enum(Marketplace))
    # External identifier returned by the marketplace once placed (Reservoir order hash, etc).
    external_id: Mapped[str | None] = mapped_column(String(255), index=True)

    price_eth: Mapped[float] = mapped_column(Float)
    quantity: Mapped[int] = mapped_column(Integer, default=1, server_default="1")

    status: Mapped[OfferStatus] = mapped_column(
        Enum(OfferStatus), default=OfferStatus.PENDING, index=True
    )
    is_ours: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")

    placed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    filled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    notes: Mapped[str | None] = mapped_column(Text)


class IgnoredOffer(Base):
    """Persistence for offers the bot deliberately ignored (audit + analytics)."""

    __tablename__ = "ignored_offers"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    collection_id: Mapped[int] = mapped_column(
        ForeignKey("collections.id", ondelete="CASCADE"), index=True
    )
    marketplace: Mapped[Marketplace | None] = mapped_column(Enum(Marketplace))
    external_id: Mapped[str | None] = mapped_column(String(255))
    price_eth: Mapped[float] = mapped_column(Float)
    floor_at_observation_eth: Mapped[float | None] = mapped_column(Float)
    reason: Mapped[IgnoredOfferReason] = mapped_column(Enum(IgnoredOfferReason))
    observed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class InventoryItem(Base):
    __tablename__ = "inventory"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    collection_id: Mapped[int] = mapped_column(
        ForeignKey("collections.id", ondelete="CASCADE"), index=True
    )
    token_id: Mapped[str] = mapped_column(String(128), index=True)

    cost_basis_eth: Mapped[float] = mapped_column(Float)
    acquired_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    acquired_via_offer_id: Mapped[int | None] = mapped_column(
        ForeignKey("offers.id", ondelete="SET NULL")
    )

    sold: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false", index=True)
    sold_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sale_price_eth: Mapped[float | None] = mapped_column(Float)
    realized_pnl_eth: Mapped[float | None] = mapped_column(Float)

    collection: Mapped[Collection] = relationship(back_populates="inventory")
    listings: Mapped[list["Listing"]] = relationship(back_populates="inventory_item")

    __table_args__ = (
        UniqueConstraint("collection_id", "token_id", "acquired_at", name="uq_inventory_token"),
    )


class Listing(Base):
    __tablename__ = "listings"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    inventory_id: Mapped[int] = mapped_column(
        ForeignKey("inventory.id", ondelete="CASCADE"), index=True
    )
    marketplace: Mapped[Marketplace] = mapped_column(Enum(Marketplace))
    external_id: Mapped[str | None] = mapped_column(String(255), index=True)

    price_eth: Mapped[float] = mapped_column(Float)
    status: Mapped[ListingStatus] = mapped_column(
        Enum(ListingStatus), default=ListingStatus.PENDING, index=True
    )

    listed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sold_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    inventory_item: Mapped[InventoryItem] = relationship(back_populates="listings")


class Trade(Base):
    """Realised buy or sell event (closed-form trade record for analytics)."""

    __tablename__ = "trades"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    collection_id: Mapped[int] = mapped_column(
        ForeignKey("collections.id", ondelete="CASCADE"), index=True
    )
    token_id: Mapped[str] = mapped_column(String(128))
    side: Mapped[str] = mapped_column(String(8))  # "buy" | "sell"
    price_eth: Mapped[float] = mapped_column(Float)
    fees_eth: Mapped[float] = mapped_column(Float, default=0.0, server_default="0")
    royalty_eth: Mapped[float] = mapped_column(Float, default=0.0, server_default="0")
    marketplace: Mapped[Marketplace] = mapped_column(Enum(Marketplace))
    external_id: Mapped[str | None] = mapped_column(String(255))
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )
    pnl_eth: Mapped[float | None] = mapped_column(Float)
    inventory_id: Mapped[int | None] = mapped_column(
        ForeignKey("inventory.id", ondelete="SET NULL")
    )


class RiskEvent(Base):
    __tablename__ = "risk_events"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    collection_id: Mapped[int | None] = mapped_column(
        ForeignKey("collections.id", ondelete="CASCADE"), index=True
    )
    event_type: Mapped[RiskEventType] = mapped_column(Enum(RiskEventType))
    severity: Mapped[str] = mapped_column(String(16), default="warn")  # info|warn|critical
    details: Mapped[str | None] = mapped_column(Text)
    paused_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )
