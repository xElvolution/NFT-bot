from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.routes import router as api_router
from app.config.loader import get_config, get_settings
from app.events.purchase import PurchaseDetector
from app.notifications.telegram import TelegramNotifier
from app.scheduler.loops import SchedulerSupervisor
from app.utils.logger import get_logger, setup_logging


@asynccontextmanager
async def lifespan(app: FastAPI):
    setup_logging()
    log = get_logger(__name__)
    settings = get_settings()
    cfg = get_config()

    log.info(
        "boot",
        env=settings.app_env,
        trading_mode=cfg.trading.mode,
        marketplaces=cfg.trading.enabled_marketplaces,
    )

    supervisor = SchedulerSupervisor()
    notifier = TelegramNotifier(bus=supervisor.bus)
    detector = PurchaseDetector(bus=supervisor.bus)

    supervisor.attach_reactors(
        telegram_attach=notifier.attach,
        purchase_attach=detector.attach,
    )
    await supervisor.start()

    app.state.supervisor = supervisor
    app.state.notifier = notifier

    try:
        yield
    finally:
        log.info("shutdown_begin")
        await supervisor.stop()
        await notifier.close()
        log.info("shutdown_done")


app = FastAPI(
    title="NFT Spread Arbitrage Bot",
    version="0.1.0",
    description=(
        "Trades collection-offer / floor-listing spread across Reservoir-supported "
        "marketplaces. Paper-trading mode by default; switch to live via TRADING_MODE=live."
    ),
    lifespan=lifespan,
)

app.include_router(api_router)


@app.get("/")
def root() -> dict:
    return {"name": "nft-arb-bot", "docs": "/docs", "health": "/api/v1/health"}
