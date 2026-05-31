from __future__ import annotations

from app.risk.wash import evaluate_wash


def test_wash_skipped_when_volume_low(wash_cfg):
    signal = evaluate_wash(
        volume_24h_eth=5.0,
        unique_wallets=2,
        repeat_wallet_ratio=0.9,
        cfg=wash_cfg,
    )
    assert not signal.suspected


def test_wash_flags_few_wallets_and_high_repeat(wash_cfg):
    signal = evaluate_wash(
        volume_24h_eth=50.0,
        unique_wallets=5,
        repeat_wallet_ratio=0.5,
        cfg=wash_cfg,
    )
    assert signal.suspected
    assert len(signal.reasons) == 2


def test_wash_clean_at_high_volume(wash_cfg):
    signal = evaluate_wash(
        volume_24h_eth=200.0,
        unique_wallets=400,
        repeat_wallet_ratio=0.1,
        cfg=wash_cfg,
    )
    assert not signal.suspected
