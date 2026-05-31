from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable

from app.config.loader import get_config
from app.events.bus import EventBus
from app.events.listener import ReservoirWebsocketListener
from app.inventory.manager import InventoryManager
from app.listings.manager import ListingManager
from app.marketplaces.reservoir import ReservoirClient
from app.offers.manager import OfferManager
from app.risk.engine import RiskEngine
from app.scanner.discovery import DiscoveryEngine
from app.utils.logger import get_logger

log = get_logger(__name__)


async def _every(name: str, interval_seconds: int, fn: Callable[[], Awaitable[None]]) -> None:
    log.info("loop_started", loop=name, interval_seconds=interval_seconds)
    while True:
        try:
            await fn()
        except asyncio.CancelledError:
            log.info("loop_cancelled", loop=name)
            raise
        except Exception as exc:  # noqa: BLE001
            log.error("loop_iteration_failed", loop=name, error=str(exc))
        await asyncio.sleep(interval_seconds)


class SchedulerSupervisor:
    """Owns the background async tasks and the shared component instances."""

    def __init__(self) -> None:
        cfg = get_config()
        self._cfg_scheduler = cfg.scheduler

        self.bus = EventBus()
        self.reservoir = ReservoirClient()
        self.discovery = DiscoveryEngine(reservoir=self.reservoir)
        self.offers = OfferManager(reservoir=self.reservoir)
        self.listings = ListingManager(bus=self.bus, reservoir=self.reservoir)
        self.inventory = InventoryManager(bus=self.bus, reservoir=self.reservoir)
        self.risk = RiskEngine(bus=self.bus)
        self.ws_listener = ReservoirWebsocketListener(bus=self.bus)

        self._tasks: list[asyncio.Task] = []

    def attach_reactors(self, *, telegram_attach, purchase_attach) -> None:
        """Wire bus subscribers. Caller owns the notifier + purchase detector
        so the scheduler doesn't depend on the FastAPI layer."""
        telegram_attach()
        purchase_attach()
        self.listings.attach()

    async def start(self) -> None:
        cfg = self._cfg_scheduler
        self._tasks = [
            asyncio.create_task(
                _every("scanner", cfg.scanner_interval_seconds, self._scan_tick),
                name="loop.scanner",
            ),
            asyncio.create_task(
                _every("offers", cfg.offer_loop_interval_seconds, self._offer_tick),
                name="loop.offers",
            ),
            asyncio.create_task(
                _every("reprice", cfg.reprice_loop_interval_seconds, self._reprice_tick),
                name="loop.reprice",
            ),
            asyncio.create_task(
                _every("risk", cfg.risk_loop_interval_seconds, self._risk_tick),
                name="loop.risk",
            ),
            asyncio.create_task(
                _every("inventory", cfg.inventory_loop_interval_seconds, self._inventory_tick),
                name="loop.inventory",
            ),
            asyncio.create_task(self.ws_listener.run(), name="ws.listener"),
        ]

    async def stop(self) -> None:
        await self.ws_listener.stop()
        for t in self._tasks:
            t.cancel()
        for t in self._tasks:
            try:
                await t
            except (asyncio.CancelledError, Exception):
                pass
        await self.discovery.close()
        await self.offers.close()
        await self.listings.close()
        await self.inventory.close()

    async def _scan_tick(self) -> None:
        await self.discovery.scan_all()

    async def _offer_tick(self) -> None:
        await self.offers.run_once()

    async def _reprice_tick(self) -> None:
        await self.listings.reprice_all()

    async def _risk_tick(self) -> None:
        await self.risk.evaluate_all()

    async def _inventory_tick(self) -> None:
        await self.inventory.reconcile_sales()
