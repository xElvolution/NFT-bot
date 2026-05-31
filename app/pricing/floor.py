from __future__ import annotations

from dataclasses import dataclass
from statistics import median


@dataclass(slots=True)
class FloorRef:
    """Resolved floor reference after panic/ridiculous protection."""

    raw_lowest_eth: float | None
    reference_eth: float | None  # what the bot uses for decisions
    second_floor_eth: float | None
    median_top_n_eth: float | None
    used_fallback: bool
    fallback_reason: str | None


def median_top_n(listings_eth: list[float], top_n: int) -> float | None:
    if not listings_eth:
        return None
    head = sorted(listings_eth)[: max(1, top_n)]
    return float(median(head))


def gap_ratio(lower: float, higher: float) -> float | None:
    """Relative gap between two prices: (higher - lower) / higher."""
    if higher <= 0:
        return None
    return (higher - lower) / higher


def resolve_floor(
    listings_eth: list[float],
    *,
    top_n: int,
    panic_gap_threshold: float,
    ridiculous_gap_threshold: float,
) -> FloorRef:
    """Pick the floor the bot should treat as real.

    Rules from the spec:
    - If the gap between the lowest listing and the second floor exceeds
      `panic_gap_threshold`, treat the lowest as a panic-list and use the
      second floor instead. (Module 7)
    - If that gap also exceeds `ridiculous_gap_threshold`, log it as a
      ridiculous-floor event but still fall back to the second floor.
      (Module 10)
    - Otherwise use the lowest listing as the floor.
    - Median-of-top-N is computed regardless for downstream dynamic-pricing
      use (Module 8).
    """
    if not listings_eth:
        return FloorRef(None, None, None, None, False, None)
    sorted_l = sorted(listings_eth)
    lowest = sorted_l[0]
    second = sorted_l[1] if len(sorted_l) > 1 else None
    med = median_top_n(sorted_l, top_n)

    used_fallback = False
    fallback_reason: str | None = None
    reference = lowest

    if second is not None:
        gap = gap_ratio(lowest, second)
        if gap is not None:
            if gap >= ridiculous_gap_threshold:
                used_fallback = True
                fallback_reason = "ridiculous_gap"
                reference = second
            elif gap >= panic_gap_threshold:
                used_fallback = True
                fallback_reason = "panic_gap"
                reference = second

    return FloorRef(
        raw_lowest_eth=lowest,
        reference_eth=reference,
        second_floor_eth=second,
        median_top_n_eth=med,
        used_fallback=used_fallback,
        fallback_reason=fallback_reason,
    )
