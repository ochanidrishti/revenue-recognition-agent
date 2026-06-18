"""ASC 606 Step 4 — Allocate transaction price to performance obligations.

Rule: relative SSP allocation per ASC 606-10-32-29. When the total contract
price differs from the sum of SSPs (e.g., a bundle discount), allocate the
delta proportionally across POs in proportion to each PO's SSP.
"""
from __future__ import annotations

from dataclasses import dataclass

from .contract import Contract, LineItem


@dataclass
class AllocationRow:
    line_item: LineItem
    ssp: float
    ssp_pct: float          # share of total SSP
    allocated_tp: float     # post-allocation revenue to recognize


def allocate(contract: Contract) -> list[AllocationRow]:
    total_ssp = contract.total_ssp
    total_tp = contract.total_contract_value

    if total_ssp <= 0:
        raise ValueError("Total SSP must be positive for allocation")

    rows: list[AllocationRow] = []
    running = 0.0
    last_idx = len(contract.line_items) - 1

    for i, li in enumerate(contract.line_items):
        pct = li.ssp / total_ssp
        if i == last_idx:
            # absorb rounding into the last row so allocated TP sums exactly to total_tp
            allocated = round(total_tp - running, 2)
        else:
            allocated = round(total_tp * pct, 2)
            running += allocated
        rows.append(
            AllocationRow(
                line_item=li,
                ssp=li.ssp,
                ssp_pct=pct,
                allocated_tp=allocated,
            )
        )

    return rows
