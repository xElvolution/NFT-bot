from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from app.config.loader import get_config
from app.database.models import Collection, CollectionMetric, RiskEventType
from app.database.repositories import (
    list_active_collections,
    metrics_since,
    pause_collection,
    record_risk_event,
)
from app.database.session import session_scope
from app.events.bus import DomainEvent, EventBus, Events
from app.risk.wash import evaluate_wash
from app.utils.logger import get_logger

log = get_logger(__name__)


@dataclass(slots=True)
class RiskVerdict:
    collection_id: int
    contract_address: str
    pause: bool
    reasons: list[str]


class RiskEngine:
    """Module 11: pause/blacklist collections that look unsafe.

    Triggers:
      * Volume collapse — 24h volume below ratio * 7d-average
      * Sales collapse — sales_velocity_per_hour below configured floor
      * Thin order book — offer_count below minimum
      * Floor crash — floor drops more than X% within Y minutes
      * Wash trading — heuristic on metrics history
    """

    def __init__(self, bus: EventBus) -> None:
        self._bus = bus
        self._cfg = get_config()

    async def evaluate_all(self) -> list[RiskVerdict]:
        verdicts: list[RiskVerdict] = []
        with session_scope() as session:
            collections = list_active_collections(session)
            window = self._cfg.risk.floor_crash_window_minutes
            for collection in collections:
                history = metrics_since(
                    session,
                    collection.id,
                    datetime.now(timezone.utc) - timedelta(minutes=max(window, 60)),
                )
                if not history:
                    continue
                latest = history[-1]
                verdict = self._evaluate(collection, latest, history)
                if verdict.pause:
                    self._pause(session, collection, verdict)
                verdicts.append(verdict)

        for verdict in verdicts:
            if verdict.pause:
                await self._bus.publish(
                    DomainEvent(
                        name=Events.RISK_PAUSE,
                        payload={
                            "collection_id": verdict.collection_id,
                            "contract_address": verdict.contract_address,
                            "reasons": verdict.reasons,
                            "cooldown_minutes": self._cfg.risk.pause_cooldown_minutes,
                        },
                    )
                )
        return verdicts

    def _evaluate(
        self,
        collection: Collection,
        latest: CollectionMetric,
        history: list[CollectionMetric],
    ) -> RiskVerdict:
        reasons: list[str] = []
        risk_cfg = self._cfg.risk

        # Volume collapse: 24h vs 7d average.
        if latest.volume_7d_eth and latest.volume_7d_eth > 0 and latest.volume_24h_eth is not None:
            seven_day_avg_daily = latest.volume_7d_eth / 7.0
            if (
                seven_day_avg_daily > 0
                and latest.volume_24h_eth / seven_day_avg_daily
                < risk_cfg.volume_collapse_ratio
            ):
                reasons.append(
                    f"volume_collapse:{latest.volume_24h_eth:.2f}/{seven_day_avg_daily:.2f}"
                )

        # Sales velocity floor.
        if latest.sales_velocity_per_hour is not None and (
            latest.sales_velocity_per_hour < risk_cfg.sales_velocity_floor_per_hour
        ):
            reasons.append(f"sales_velocity<{risk_cfg.sales_velocity_floor_per_hour}")

        # Thin order book.
        if latest.offer_count is not None and latest.offer_count < risk_cfg.min_valid_offers:
            reasons.append(f"thin_book:{latest.offer_count}<{risk_cfg.min_valid_offers}")

        # Floor crash within configured window.
        window = timedelta(minutes=risk_cfg.floor_crash_window_minutes)
        if latest.observed_at and latest.floor_eth is not None:
            cutoff = latest.observed_at - window
            window_history = [
                m for m in history if m.observed_at and m.observed_at >= cutoff and m.floor_eth
            ]
            if len(window_history) >= 2:
                start_floor = window_history[0].floor_eth or 0.0
                if start_floor > 0:
                    drop_pct = (start_floor - latest.floor_eth) / start_floor * 100.0
                    if drop_pct >= risk_cfg.floor_crash_percent:
                        reasons.append(f"floor_crash:{drop_pct:.1f}%")

        # Wash heuristic — fed by metrics-history derived quantities.
        if latest.volume_24h_eth is not None and latest.holder_count is not None:
            # We don't have unique-wallet trade data here; approximate using
            # holder_count as a lower bound. A dedicated indexer can replace
            # this signal later.
            wash = evaluate_wash(
                volume_24h_eth=latest.volume_24h_eth,
                unique_wallets=latest.holder_count,
                repeat_wallet_ratio=None,
                cfg=risk_cfg.wash,
            )
            if wash.suspected:
                reasons.append("wash_suspected:" + ",".join(wash.reasons))

        return RiskVerdict(
            collection_id=collection.id,
            contract_address=collection.contract_address,
            pause=bool(reasons),
            reasons=reasons,
        )

    def _pause(
        self,
        session,
        collection: Collection,
        verdict: RiskVerdict,
    ) -> None:
        cooldown = self._cfg.risk.pause_cooldown_minutes
        until = datetime.now(timezone.utc) + timedelta(minutes=cooldown)
        pause_collection(session, collection.id, cooldown)

        # Pick the canonical event type for the headline reason.
        first = verdict.reasons[0]
        event_type = RiskEventType.MANUAL_PAUSE
        if first.startswith("volume_collapse"):
            event_type = RiskEventType.VOLUME_COLLAPSE
        elif first.startswith("sales_velocity"):
            event_type = RiskEventType.SALES_COLLAPSE
        elif first.startswith("thin_book"):
            event_type = RiskEventType.THIN_ORDER_BOOK
        elif first.startswith("floor_crash"):
            event_type = RiskEventType.FLOOR_CRASH
        elif first.startswith("wash_suspected"):
            event_type = RiskEventType.WASH_SUSPECTED

        record_risk_event(
            session,
            collection_id=collection.id,
            event_type=event_type,
            severity="critical" if "floor_crash" in first else "warn",
            details="; ".join(verdict.reasons),
            paused_until=until,
        )
        log.warning(
            "collection_paused",
            contract=collection.contract_address,
            reasons=verdict.reasons,
            until=until.isoformat(),
        )
