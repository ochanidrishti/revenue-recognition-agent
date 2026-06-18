"""ASC 606 Step 5 — Recognize revenue.

Builds a monthly recognition schedule per performance obligation, then
aggregates into a contract-level schedule with a cumulative total.

Recognition patterns:
- over_time_ratable: straight-line by day, bucketed by calendar month.
    The first and last months get a daily prorated amount based on actual
    days served in that month. Internal months get (days_in_month / total_days)
    of the allocated TP.
- milestone: allocated TP is distributed across milestones using either
    the milestone amounts (if provided) or split evenly across milestone dates.
    Each milestone amount is recognized point-in-time in the month of its date.
- point_in_time: full allocated TP recognized in the month of service_start.
"""
from __future__ import annotations

from calendar import monthrange
from dataclasses import dataclass, field
from datetime import date, timedelta

from .allocation import AllocationRow
from .contract import Contract


@dataclass
class POSchedule:
    sku: str
    po_name: str
    category: str
    by_month: dict[date, float] = field(default_factory=dict)   # month-start date → amount


@dataclass
class ContractSchedule:
    contract: Contract
    allocation: list[AllocationRow]
    months: list[date]                        # ordered month-start dates
    per_po: list[POSchedule]
    totals_by_month: dict[date, float]
    cumulative_by_month: dict[date, float]


# ---------- helpers ----------

def _month_start(d: date) -> date:
    return date(d.year, d.month, 1)


def _next_month(d: date) -> date:
    if d.month == 12:
        return date(d.year + 1, 1, 1)
    return date(d.year, d.month + 1, 1)


def _month_end(d: date) -> date:
    last = monthrange(d.year, d.month)[1]
    return date(d.year, d.month, last)


def _month_range(start: date, end: date) -> list[date]:
    """All month-start dates from the month containing `start` through the
    month containing `end` (inclusive)."""
    months = []
    cur = _month_start(start)
    last = _month_start(end)
    while cur <= last:
        months.append(cur)
        cur = _next_month(cur)
    return months


def _days_in_window(month_start: date, win_start: date, win_end: date) -> int:
    """Number of days in [win_start, win_end] that fall inside the calendar
    month starting at month_start (inclusive on both ends)."""
    m_end = _month_end(month_start)
    lo = max(month_start, win_start)
    hi = min(m_end, win_end)
    if hi < lo:
        return 0
    return (hi - lo).days + 1


# ---------- per-PO scheduling ----------

def _schedule_over_time_ratable(row: AllocationRow) -> POSchedule:
    li = row.line_item
    if li.service_end is None:
        raise ValueError(
            f"Line item {li.sku} is over_time_ratable but has no service_end"
        )
    if li.service_end < li.service_start:
        raise ValueError(
            f"Line item {li.sku} has service_end before service_start"
        )

    total_days = (li.service_end - li.service_start).days + 1
    months = _month_range(li.service_start, li.service_end)

    by_month: dict[date, float] = {}
    running = 0.0
    last_idx = len(months) - 1
    daily_rate = row.allocated_tp / total_days

    for i, m in enumerate(months):
        days = _days_in_window(m, li.service_start, li.service_end)
        if i == last_idx:
            # absorb rounding to ensure exact total
            amount = round(row.allocated_tp - running, 2)
        else:
            amount = round(daily_rate * days, 2)
            running += amount
        by_month[m] = amount

    return POSchedule(
        sku=li.sku, po_name=li.po_name, category=li.category, by_month=by_month
    )


def _schedule_milestone(row: AllocationRow) -> POSchedule:
    li = row.line_item
    if not li.milestones:
        raise ValueError(
            f"Line item {li.sku} is milestone but has no milestones specified"
        )

    # If milestone amounts sum to fee exactly, scale them to allocated_tp
    # (the contract fee and allocated TP can differ when there's a bundle discount).
    milestone_sum = sum(m.amount for m in li.milestones)
    if milestone_sum <= 0:
        # split evenly if no amounts provided
        even = row.allocated_tp / len(li.milestones)
        scaled = [even] * len(li.milestones)
    else:
        scaled = [m.amount / milestone_sum * row.allocated_tp for m in li.milestones]

    by_month: dict[date, float] = {}
    running = 0.0
    last_idx = len(li.milestones) - 1
    for i, (m, amt) in enumerate(zip(li.milestones, scaled)):
        month_key = _month_start(m.date)
        if i == last_idx:
            amount = round(row.allocated_tp - running, 2)
        else:
            amount = round(amt, 2)
            running += amount
        by_month[month_key] = by_month.get(month_key, 0.0) + amount

    return POSchedule(
        sku=li.sku, po_name=li.po_name, category=li.category, by_month=by_month
    )


def _schedule_point_in_time(row: AllocationRow) -> POSchedule:
    li = row.line_item
    month_key = _month_start(li.service_start)
    return POSchedule(
        sku=li.sku,
        po_name=li.po_name,
        category=li.category,
        by_month={month_key: round(row.allocated_tp, 2)},
    )


def _schedule_po(row: AllocationRow) -> POSchedule:
    li = row.line_item
    if li.recognition == "over_time_ratable":
        return _schedule_over_time_ratable(row)
    if li.recognition == "milestone":
        return _schedule_milestone(row)
    if li.recognition == "point_in_time":
        return _schedule_point_in_time(row)
    raise ValueError(f"Unknown recognition pattern: {li.recognition}")


# ---------- public ----------

def build_schedule(contract: Contract, allocation: list[AllocationRow]) -> ContractSchedule:
    per_po = [_schedule_po(row) for row in allocation]

    # Union of months across all POs, sorted
    all_months_set: set[date] = set()
    for sched in per_po:
        all_months_set.update(sched.by_month.keys())
    months = sorted(all_months_set)

    totals_by_month: dict[date, float] = {}
    for m in months:
        total = sum(sched.by_month.get(m, 0.0) for sched in per_po)
        totals_by_month[m] = round(total, 2)

    cumulative_by_month: dict[date, float] = {}
    running = 0.0
    for m in months:
        running += totals_by_month[m]
        cumulative_by_month[m] = round(running, 2)

    return ContractSchedule(
        contract=contract,
        allocation=allocation,
        months=months,
        per_po=per_po,
        totals_by_month=totals_by_month,
        cumulative_by_month=cumulative_by_month,
    )
