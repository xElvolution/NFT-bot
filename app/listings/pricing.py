from __future__ import annotations

from dataclasses import dataclass

from app.config.schema import ListingsConfig


@dataclass(slots=True)
class ProfitFloor:
    """Lower bound for any listing price after fees + royalty + min profit."""

    minimum_listing_eth: float
    cost_basis_eth: float
    fee_eth: float
    royalty_eth: float
    min_profit_eth: float


def minimum_profitable_price(
    *,
    cost_basis_eth: float,
    cfg: ListingsConfig,
    royalty_percent_override: float | None = None,
) -> ProfitFloor:
    """Compute the lowest price that still meets `minimum_profit_eth` AND
    `minimum_profit_percent`, including marketplace fee and royalty.

    Marketplace fees + royalties are buyer-paid in display but seller-paid in
    proceeds: sale_proceeds = sale_price * (1 - fee - royalty). We solve for
    the sale price that nets cost_basis + min_profit.
    """
    fee_pct = cfg.marketplace_fee_percent / 100.0
    royalty_pct = (
        royalty_percent_override
        if royalty_percent_override is not None
        else cfg.royalty_percent_default
    ) / 100.0
    deductions = max(0.0, fee_pct + royalty_pct)
    if deductions >= 1.0:
        # Pathological config; refuse to list.
        return ProfitFloor(
            minimum_listing_eth=float("inf"),
            cost_basis_eth=cost_basis_eth,
            fee_eth=0.0,
            royalty_eth=0.0,
            min_profit_eth=cfg.minimum_profit_eth,
        )

    abs_floor = cost_basis_eth + cfg.minimum_profit_eth
    pct_floor = cost_basis_eth * (1.0 + cfg.minimum_profit_percent / 100.0)
    net_required = max(abs_floor, pct_floor)
    gross_required = net_required / (1.0 - deductions)

    fee_eth = gross_required * fee_pct
    royalty_eth = gross_required * royalty_pct
    return ProfitFloor(
        minimum_listing_eth=gross_required,
        cost_basis_eth=cost_basis_eth,
        fee_eth=fee_eth,
        royalty_eth=royalty_eth,
        min_profit_eth=cfg.minimum_profit_eth,
    )


def target_listing_price(
    *,
    reference_floor_eth: float | None,
    tick_size_eth: float,
    profit_floor: ProfitFloor,
    cfg: ListingsConfig,
) -> float | None:
    """List at floor - tick if profitable, otherwise list at the profit floor.

    Module 6 default behaviour: become floor by undercutting by one tick.
    Module 9 reprice rule then keeps us competitive without dipping below
    `profit_floor.minimum_listing_eth`.
    """
    if reference_floor_eth is None or reference_floor_eth <= 0:
        return None
    undercut = reference_floor_eth - tick_size_eth if cfg.undercut_floor_by_tick else reference_floor_eth
    if undercut < profit_floor.minimum_listing_eth:
        # Floor would force us below profit floor: list at profit floor instead.
        return profit_floor.minimum_listing_eth
    return undercut
