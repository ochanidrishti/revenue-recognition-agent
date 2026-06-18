"""Run the engine end-to-end against a sample contract JSON and emit xlsx."""
from __future__ import annotations

import sys
from pathlib import Path

from engine import (
    allocate,
    build_journal_entries,
    build_schedule,
    load_contract,
    write_workbook,
)


def main(json_path: str, out_path: str) -> None:
    contract = load_contract(json_path)
    print(f"Loaded contract {contract.contract_id} — {contract.customer_name}")
    print(f"  Signed: {contract.signed_date}   TCV: ${contract.total_contract_value:,.2f}")
    print(f"  Line items: {len(contract.line_items)}")
    for li in contract.line_items:
        print(f"    - {li.sku}: ${li.fee:,.2f}  ({li.recognition})")

    allocation = allocate(contract)
    print("\nAllocation:")
    for ar in allocation:
        print(f"  {ar.line_item.sku}: ssp={ar.ssp:,.2f} ({ar.ssp_pct:.2%}) → TP={ar.allocated_tp:,.2f}")

    sched = build_schedule(contract, allocation)
    print(f"\nSchedule: {len(sched.months)} months from {sched.months[0]} to {sched.months[-1]}")
    print(f"  Total recognized = ${sched.cumulative_by_month[sched.months[-1]]:,.2f}")

    jes = build_journal_entries(contract, sched)
    print(f"\nJournal entries: {len(jes)}")
    total_dr = sum(je.total_debit for je in jes)
    total_cr = sum(je.total_credit for je in jes)
    all_balanced = all(je.is_balanced() for je in jes)
    print(f"  Total debits=${total_dr:,.2f}  credits=${total_cr:,.2f}  balanced={all_balanced}")

    out = write_workbook(contract, allocation, sched, jes, out_path)
    print(f"\nWrote: {out}")


if __name__ == "__main__":
    json_path = sys.argv[1] if len(sys.argv) > 1 else "samples/c1001_northwind.json"
    out_path = sys.argv[2] if len(sys.argv) > 2 else "output/C-1001_Northwind_ASC606.xlsx"
    main(json_path, out_path)
