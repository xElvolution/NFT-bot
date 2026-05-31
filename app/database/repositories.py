from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.database.models import (
    Collection,
    CollectionMetric,
    IgnoredOffer,
    IgnoredOfferReason,
    InventoryItem,
    Listing,
    ListingStatus,
    Marketplace,
    Offer,
    OfferStatus,
    RiskEvent,
    RiskEventType,
    Trade,
)


# ---------- Collections ----------


def upsert_collection(
    session: Session,
    *,
    chain: str,
    contract_address: str,
    slug: str | None,
    name: str | None,
) -> Collection:
    contract_address = contract_address.lower()
    existing = session.scalar(
        select(Collection).where(
            Collection.chain == chain, Collection.contract_address == contract_address
        )
    )
    if existing:
        if slug and existing.slug != slug:
            existing.slug = slug
        if name and existing.name != name:
            existing.name = name
        return existing
    coll = Collection(chain=chain, contract_address=contract_address, slug=slug, name=name)
    session.add(coll)
    session.flush()
    return coll


def list_active_collections(session: Session) -> list[Collection]:
    now = datetime.now(timezone.utc)
    stmt = select(Collection).where(
        Collection.active.is_(True),
        Collection.blacklisted.is_(False),
    )
    rows = session.scalars(stmt).all()
    return [c for c in rows if not c.paused_until or c.paused_until < now]


def pause_collection(session: Session, collection_id: int, minutes: int) -> None:
    until = datetime.now(timezone.utc) + timedelta(minutes=minutes)
    session.execute(
        update(Collection).where(Collection.id == collection_id).values(paused_until=until)
    )


def blacklist_collection(session: Session, collection_id: int) -> None:
    session.execute(
        update(Collection).where(Collection.id == collection_id).values(blacklisted=True)
    )


# ---------- Metrics ----------


def record_metric(session: Session, metric: CollectionMetric) -> CollectionMetric:
    session.add(metric)
    session.flush()
    return metric


def latest_metric(session: Session, collection_id: int) -> CollectionMetric | None:
    stmt = (
        select(CollectionMetric)
        .where(CollectionMetric.collection_id == collection_id)
        .order_by(CollectionMetric.observed_at.desc())
        .limit(1)
    )
    return session.scalars(stmt).first()


def metrics_since(
    session: Session, collection_id: int, since: datetime
) -> list[CollectionMetric]:
    stmt = (
        select(CollectionMetric)
        .where(
            CollectionMetric.collection_id == collection_id,
            CollectionMetric.observed_at >= since,
        )
        .order_by(CollectionMetric.observed_at.asc())
    )
    return list(session.scalars(stmt).all())


# ---------- Offers ----------


def record_offer(session: Session, offer: Offer) -> Offer:
    session.add(offer)
    session.flush()
    return offer


def active_offer_for(
    session: Session, collection_id: int, marketplace: Marketplace
) -> Offer | None:
    stmt = (
        select(Offer)
        .where(
            Offer.collection_id == collection_id,
            Offer.marketplace == marketplace,
            Offer.is_ours.is_(True),
            Offer.status.in_({OfferStatus.PENDING, OfferStatus.ACTIVE}),
        )
        .order_by(Offer.placed_at.desc())
        .limit(1)
    )
    return session.scalars(stmt).first()


def mark_offer_status(
    session: Session, offer_id: int, status: OfferStatus, *, when: datetime | None = None
) -> None:
    values: dict = {"status": status}
    now = when or datetime.now(timezone.utc)
    if status == OfferStatus.FILLED:
        values["filled_at"] = now
    elif status == OfferStatus.CANCELLED:
        values["cancelled_at"] = now
    session.execute(update(Offer).where(Offer.id == offer_id).values(**values))


def record_ignored_offer(
    session: Session,
    *,
    collection_id: int,
    marketplace: Marketplace | None,
    external_id: str | None,
    price_eth: float,
    floor_eth: float | None,
    reason: IgnoredOfferReason,
) -> IgnoredOffer:
    rec = IgnoredOffer(
        collection_id=collection_id,
        marketplace=marketplace,
        external_id=external_id,
        price_eth=price_eth,
        floor_at_observation_eth=floor_eth,
        reason=reason,
    )
    session.add(rec)
    return rec


# ---------- Inventory ----------


def record_inventory(session: Session, item: InventoryItem) -> InventoryItem:
    session.add(item)
    session.flush()
    return item


def list_open_inventory(session: Session) -> list[InventoryItem]:
    stmt = select(InventoryItem).where(InventoryItem.sold.is_(False))
    return list(session.scalars(stmt).all())


def open_inventory_for_collection(
    session: Session, collection_id: int
) -> list[InventoryItem]:
    stmt = select(InventoryItem).where(
        InventoryItem.collection_id == collection_id,
        InventoryItem.sold.is_(False),
    )
    return list(session.scalars(stmt).all())


def mark_inventory_sold(
    session: Session,
    inventory_id: int,
    sale_price_eth: float,
    realized_pnl_eth: float,
) -> None:
    session.execute(
        update(InventoryItem)
        .where(InventoryItem.id == inventory_id)
        .values(
            sold=True,
            sold_at=datetime.now(timezone.utc),
            sale_price_eth=sale_price_eth,
            realized_pnl_eth=realized_pnl_eth,
        )
    )


# ---------- Listings ----------


def record_listing(session: Session, listing: Listing) -> Listing:
    session.add(listing)
    session.flush()
    return listing


def active_listing_for(session: Session, inventory_id: int) -> Listing | None:
    stmt = (
        select(Listing)
        .where(
            Listing.inventory_id == inventory_id,
            Listing.status.in_({ListingStatus.PENDING, ListingStatus.ACTIVE}),
        )
        .order_by(Listing.listed_at.desc())
        .limit(1)
    )
    return session.scalars(stmt).first()


def mark_listing_status(
    session: Session, listing_id: int, status: ListingStatus
) -> None:
    values: dict = {"status": status}
    now = datetime.now(timezone.utc)
    if status == ListingStatus.SOLD:
        values["sold_at"] = now
    elif status == ListingStatus.CANCELLED:
        values["cancelled_at"] = now
    session.execute(update(Listing).where(Listing.id == listing_id).values(**values))


# ---------- Trades ----------


def record_trade(session: Session, trade: Trade) -> Trade:
    session.add(trade)
    session.flush()
    return trade


def list_recent_trades(session: Session, limit: int = 50) -> list[Trade]:
    stmt = select(Trade).order_by(Trade.occurred_at.desc()).limit(limit)
    return list(session.scalars(stmt).all())


# ---------- Risk events ----------


def record_risk_event(
    session: Session,
    *,
    collection_id: int | None,
    event_type: RiskEventType,
    severity: str,
    details: str,
    paused_until: datetime | None = None,
) -> RiskEvent:
    event = RiskEvent(
        collection_id=collection_id,
        event_type=event_type,
        severity=severity,
        details=details,
        paused_until=paused_until,
    )
    session.add(event)
    session.flush()
    return event


def recent_risk_events(session: Session, limit: int = 50) -> list[RiskEvent]:
    stmt = select(RiskEvent).order_by(RiskEvent.created_at.desc()).limit(limit)
    return list(session.scalars(stmt).all())
