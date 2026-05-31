from __future__ import annotations

from dataclasses import dataclass

from app.config.schema import WashConfig


@dataclass(slots=True)
class WashSignal:
    suspected: bool
    reasons: list[str]
    unique_wallets: int
    volume_eth: float
    repeat_ratio: float | None


def evaluate_wash(
    *,
    volume_24h_eth: float,
    unique_wallets: int,
    repeat_wallet_ratio: float | None,
    cfg: WashConfig,
) -> WashSignal:
    """Heuristic only — flags collections with high volume but a tiny set of
    repeating wallets. Acts as a soft signal: the risk engine combines this
    with other pause triggers before deciding."""
    if volume_24h_eth < cfg.min_volume_for_check_eth:
        return WashSignal(False, [], unique_wallets, volume_24h_eth, repeat_wallet_ratio)

    reasons: list[str] = []
    if unique_wallets < cfg.suspicious_unique_wallets:
        reasons.append(f"unique_wallets<{cfg.suspicious_unique_wallets}")
    if repeat_wallet_ratio is not None and repeat_wallet_ratio >= cfg.repeat_wallet_ratio:
        reasons.append(f"repeat_ratio>={cfg.repeat_wallet_ratio}")

    return WashSignal(
        suspected=bool(reasons),
        reasons=reasons,
        unique_wallets=unique_wallets,
        volume_eth=volume_24h_eth,
        repeat_ratio=repeat_wallet_ratio,
    )
