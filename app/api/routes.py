from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.schemas import (
    CollectionOut,
    HealthOut,
    InventoryOut,
    ListingOut,
    MetricOut,
    OfferOut,
    OpportunityOut,
    PnLOut,
    RiskEventOut,
    TradeOut,
)
from app.config.loader import get_config
from app.database.models import (
    Collection,
    CollectionMetric,
    InventoryItem,
    Listing,
    ListingStatus,
    Offer,
    OfferStatus,
)
from app.database.repositories import (
    list_active_collections,
    list_open_inventory,
    list_recent_trades,
    recent_risk_events,
)
from app.database.session import get_session

router = APIRouter(prefix="/api/v1", tags=["dashboard"])


@router.get("/health", response_model=HealthOut)
def health(session: Session = Depends(get_session)) -> HealthOut:
    cfg = get_config()
    active = len(list_active_collections(session))
    open_inv = len(list_open_inventory(session))
    return HealthOut(
        status="ok",
        trading_mode=cfg.trading.mode,
        active_collections=active,
        open_inventory=open_inv,
    )


@router.get("/collections", response_model=list[CollectionOut])
def list_collections(session: Session = Depends(get_session)) -> list[CollectionOut]:
    rows = list_active_collections(session)
    return [
        CollectionOut(
            id=c.id,
            chain=c.chain,
            contract_address=c.contract_address,
            slug=c.slug,
            name=c.name,
            active=c.active,
            blacklisted=c.blacklisted,
            paused_until=c.paused_until,
        )
        for c in rows
    ]


@router.get("/collections/{collection_id}/metrics", response_model=list[MetricOut])
def metrics_for(
    collection_id: int,
    limit: int = 100,
    session: Session = Depends(get_session),
) -> list[MetricOut]:
    stmt = (
        select(CollectionMetric)
        .where(CollectionMetric.collection_id == collection_id)
        .order_by(CollectionMetric.observed_at.desc())
        .limit(limit)
    )
    rows = list(session.scalars(stmt).all())
    return [
        MetricOut(
            floor_eth=m.floor_eth,
            median_top_n_floor_eth=m.median_top_n_floor_eth,
            best_offer_eth=m.best_offer_eth,
            spread_percent=m.spread_percent,
            volume_24h_eth=m.volume_24h_eth,
            volume_7d_eth=m.volume_7d_eth,
            sales_count_24h=m.sales_count_24h,
            holder_count=m.holder_count,
            listing_count=m.listing_count,
            offer_count=m.offer_count,
            score=m.score,
            observed_at=m.observed_at,
        )
        for m in rows
    ]


@router.get("/opportunities", response_model=list[OpportunityOut])
def opportunities(
    limit: int = 25, session: Session = Depends(get_session)
) -> list[OpportunityOut]:
    # Latest metric per collection joined with collection metadata, sorted by score.
    sub = (
        select(
            CollectionMetric.collection_id,
            CollectionMetric.id,
            CollectionMetric.score,
            CollectionMetric.floor_eth,
            CollectionMetric.best_offer_eth,
            CollectionMetric.spread_percent,
            CollectionMetric.observed_at,
        )
        .order_by(CollectionMetric.collection_id, CollectionMetric.observed_at.desc())
    )
    rows = list(session.execute(sub).all())
    seen: set[int] = set()
    latest_per_collection: list = []
    for row in rows:
        if row.collection_id in seen:
            continue
        seen.add(row.collection_id)
        latest_per_collection.append(row)
    latest_per_collection.sort(key=lambda r: (r.score or 0.0), reverse=True)
    top = latest_per_collection[:limit]
    if not top:
        return []
    ids = [r.collection_id for r in top]
    collections = {
        c.id: c for c in session.scalars(select(Collection).where(Collection.id.in_(ids))).all()
    }
    out: list[OpportunityOut] = []
    for r in top:
        c = collections.get(r.collection_id)
        if not c:
            continue
        out.append(
            OpportunityOut(
                collection_id=c.id,
                contract_address=c.contract_address,
                name=c.name,
                floor_eth=r.floor_eth,
                best_offer_eth=r.best_offer_eth,
                spread_percent=r.spread_percent,
                score=r.score or 0.0,
            )
        )
    return out


@router.get("/offers", response_model=list[OfferOut])
def offers(
    active_only: bool = True,
    limit: int = 50,
    session: Session = Depends(get_session),
) -> list[OfferOut]:
    stmt = select(Offer).where(Offer.is_ours.is_(True))
    if active_only:
        stmt = stmt.where(Offer.status.in_({OfferStatus.PENDING, OfferStatus.ACTIVE}))
    stmt = stmt.order_by(Offer.placed_at.desc()).limit(limit)
    rows = list(session.scalars(stmt).all())
    return [
        OfferOut(
            id=o.id,
            collection_id=o.collection_id,
            marketplace=o.marketplace.value,
            external_id=o.external_id,
            price_eth=o.price_eth,
            status=o.status.value,
            placed_at=o.placed_at,
            expires_at=o.expires_at,
            filled_at=o.filled_at,
        )
        for o in rows
    ]


@router.get("/inventory", response_model=list[InventoryOut])
def inventory(
    open_only: bool = True,
    session: Session = Depends(get_session),
) -> list[InventoryOut]:
    stmt = select(InventoryItem)
    if open_only:
        stmt = stmt.where(InventoryItem.sold.is_(False))
    stmt = stmt.order_by(InventoryItem.acquired_at.desc())
    rows = list(session.scalars(stmt).all())
    return [
        InventoryOut(
            id=it.id,
            collection_id=it.collection_id,
            token_id=it.token_id,
            cost_basis_eth=it.cost_basis_eth,
            acquired_at=it.acquired_at,
            sold=it.sold,
            sale_price_eth=it.sale_price_eth,
            realized_pnl_eth=it.realized_pnl_eth,
        )
        for it in rows
    ]


@router.get("/listings", response_model=list[ListingOut])
def listings(
    active_only: bool = True,
    limit: int = 50,
    session: Session = Depends(get_session),
) -> list[ListingOut]:
    stmt = select(Listing)
    if active_only:
        stmt = stmt.where(Listing.status.in_({ListingStatus.PENDING, ListingStatus.ACTIVE}))
    stmt = stmt.order_by(Listing.listed_at.desc()).limit(limit)
    rows = list(session.scalars(stmt).all())
    return [
        ListingOut(
            id=l.id,
            inventory_id=l.inventory_id,
            marketplace=l.marketplace.value,
            external_id=l.external_id,
            price_eth=l.price_eth,
            status=l.status.value,
            listed_at=l.listed_at,
            expires_at=l.expires_at,
        )
        for l in rows
    ]


@router.get("/trades", response_model=list[TradeOut])
def trades(limit: int = 50, session: Session = Depends(get_session)) -> list[TradeOut]:
    rows = list_recent_trades(session, limit=limit)
    return [
        TradeOut(
            id=t.id,
            collection_id=t.collection_id,
            token_id=t.token_id,
            side=t.side,
            price_eth=t.price_eth,
            marketplace=t.marketplace.value,
            occurred_at=t.occurred_at,
            pnl_eth=t.pnl_eth,
        )
        for t in rows
    ]


@router.get("/risk-events", response_model=list[RiskEventOut])
def risk_events(limit: int = 50, session: Session = Depends(get_session)) -> list[RiskEventOut]:
    rows = recent_risk_events(session, limit=limit)
    return [
        RiskEventOut(
            id=r.id,
            collection_id=r.collection_id,
            event_type=r.event_type.value,
            severity=r.severity,
            details=r.details,
            paused_until=r.paused_until,
            created_at=r.created_at,
        )
        for r in rows
    ]


@router.get("/pnl", response_model=PnLOut)
def pnl(session: Session = Depends(get_session)) -> PnLOut:
    # Realized: sum of inventory.realized_pnl_eth where sold.
    realized = 0.0
    open_capital = 0.0
    open_count = 0
    unrealized = 0.0
    for it in session.scalars(select(InventoryItem)).all():
        if it.sold:
            realized += it.realized_pnl_eth or 0.0
        else:
            open_count += 1
            open_capital += it.cost_basis_eth
            # Mark to latest best_offer.
            latest = max(
                (m for m in it.collection.metrics_history),
                key=lambda m: m.observed_at,
                default=None,
            )
            if latest and latest.best_offer_eth is not None:
                unrealized += latest.best_offer_eth - it.cost_basis_eth
    return PnLOut(
        realized_pnl_eth=realized,
        unrealized_pnl_eth=unrealized,
        open_count=open_count,
        open_capital_eth=open_capital,
    )


@router.post("/collections/{collection_id}/blacklist")
def blacklist(collection_id: int, session: Session = Depends(get_session)) -> dict:
    coll = session.get(Collection, collection_id)
    if not coll:
        raise HTTPException(status_code=404, detail="not found")
    coll.blacklisted = True
    session.commit()
    return {"ok": True, "collection_id": collection_id}
