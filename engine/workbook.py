"""Write the 3-tab xlsx workbook matching the C-1001 template format.

Tabs:
  1. "Steps 1-4 + VC"
  2. "Step 5 - Schedule"
  3. "Journal Entries"
"""
from __future__ import annotations

from calendar import month_name
from datetime import date
from pathlib import Path
from typing import Optional

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from .allocation import AllocationRow
from .contract import Contract
from .journal import JournalEntry
from .schedule import ContractSchedule


# ---------- styles ----------

TITLE_FONT = Font(name="Calibri", size=14, bold=True, color="1F4E78")
SUBTITLE_FONT = Font(name="Calibri", size=10, italic=True, color="595959")
SECTION_FONT = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
SECTION_FILL = PatternFill("solid", fgColor="1F4E78")
HEADER_FONT = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
HEADER_FILL = PatternFill("solid", fgColor="305496")
SUBTOTAL_FONT = Font(name="Calibri", size=10, bold=True)
SUBTOTAL_FILL = PatternFill("solid", fgColor="D9E1F2")
THIN = Side(style="thin", color="BFBFBF")
BORDER_BOX = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
MONEY_FMT = '_($* #,##0.00_);_($* (#,##0.00);_($* "-"??_);_(@_)'
PCT_FMT = "0.00%"
DATE_FMT = "yyyy-mm-dd"


# ---------- helpers ----------

def _section_header(ws, row: int, title: str, span: int = 7) -> None:
    cell = ws.cell(row=row, column=1, value=title)
    cell.font = SECTION_FONT
    cell.fill = SECTION_FILL
    cell.alignment = Alignment(horizontal="left", vertical="center")
    ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=span)
    ws.row_dimensions[row].height = 22


def _table_header(ws, row: int, headers: list[str]) -> None:
    for i, h in enumerate(headers, start=1):
        c = ws.cell(row=row, column=i, value=h)
        c.font = HEADER_FONT
        c.fill = HEADER_FILL
        c.alignment = Alignment(horizontal="center", vertical="center")
        c.border = BORDER_BOX
    ws.row_dimensions[row].height = 18


def _set_widths(ws, widths: dict[int, int]) -> None:
    for col, w in widths.items():
        ws.column_dimensions[get_column_letter(col)].width = w


def _fmt_period(d: date) -> str:
    return f"{month_name[d.month]} {d.year}"


# ---------- Tab 1: Steps 1-4 + VC ----------

def _write_tab1(ws, contract: Contract, allocation: list[AllocationRow]) -> None:
    # Title
    ws.cell(row=1, column=1, value=f"{contract.contract_id} — {contract.customer_name}").font = TITLE_FONT
    plan_blurb = ", ".join(li.po_name for li in contract.line_items)
    ws.cell(
        row=2,
        column=1,
        value=(
            f"Plan: {plan_blurb} | Signed: {contract.signed_date.isoformat()} | "
            f"TP: ${contract.total_contract_value:,.2f} | Currency: {contract.currency}"
        ),
    ).font = SUBTITLE_FONT

    # Step 1
    _section_header(ws, 4, "STEP 1 — IDENTIFY THE CONTRACT")
    criteria = [
        "Approved & committed",
        "Rights identified",
        "Payment terms identified",
        "Commercial substance",
        "Collection probable",
    ]
    for i, crit in enumerate(criteria):
        ws.cell(row=5 + i, column=1, value="✓").alignment = Alignment(horizontal="center")
        ws.cell(row=5 + i, column=2, value=crit)

    # Step 2
    row = 5 + len(criteria) + 1
    _section_header(ws, row, "STEP 2 — PERFORMANCE OBLIGATIONS")
    row += 1
    _table_header(ws, row, ["#", "SKU", "PO Name", "Distinct?", "Pattern", "Service Period", "Category"])
    row += 1
    for i, li in enumerate(contract.line_items, start=1):
        period = (
            f"{li.service_start.isoformat()} → {li.service_end.isoformat()}"
            if li.service_end
            else f"{li.service_start.isoformat()} (point-in-time / milestones)"
        )
        ws.cell(row=row, column=1, value=i).alignment = Alignment(horizontal="center")
        ws.cell(row=row, column=2, value=li.sku)
        ws.cell(row=row, column=3, value=li.po_name)
        ws.cell(row=row, column=4, value="Yes" if li.distinct else "No").alignment = Alignment(horizontal="center")
        ws.cell(row=row, column=5, value=li.recognition.replace("_", "-"))
        ws.cell(row=row, column=6, value=period)
        ws.cell(row=row, column=7, value=li.category)
        for c in range(1, 8):
            ws.cell(row=row, column=c).border = BORDER_BOX
        row += 1

    # Step 3
    row += 1
    has_vc = bool(contract.variable_consideration)
    step3_title = (
        "STEP 3 — TRANSACTION PRICE & VARIABLE CONSIDERATION"
        if has_vc else "STEP 3 — TRANSACTION PRICE"
    )
    _section_header(ws, row, step3_title)
    row += 1

    # Fixed price block
    sub_total = sum(li.fee for li in contract.line_items if li.category == "subscription")
    svc_total = sum(
        li.fee for li in contract.line_items
        if li.category in ("implementation", "professional_services", "training", "support")
    )
    other_total = sum(
        li.fee for li in contract.line_items
        if li.category not in ("subscription", "implementation", "professional_services", "training", "support")
    )
    if sub_total > 0:
        ws.cell(row=row, column=1, value="Subscription (ARR)")
        ws.cell(row=row, column=5, value=round(sub_total, 2)).number_format = MONEY_FMT
        row += 1
    if svc_total > 0:
        ws.cell(row=row, column=1, value="Services (one-time)")
        ws.cell(row=row, column=5, value=round(svc_total, 2)).number_format = MONEY_FMT
        row += 1
    if other_total > 0:
        ws.cell(row=row, column=1, value="Other")
        ws.cell(row=row, column=5, value=round(other_total, 2)).number_format = MONEY_FMT
        row += 1

    c = ws.cell(row=row, column=1, value="Total Fixed")
    c.font = SUBTOTAL_FONT
    c.fill = SUBTOTAL_FILL
    c = ws.cell(row=row, column=5, value=round(contract.total_contract_value, 2))
    c.font = SUBTOTAL_FONT
    c.fill = SUBTOTAL_FILL
    c.number_format = MONEY_FMT
    row += 2

    # Variable consideration — only when contract has VC items
    if has_vc:
        c = ws.cell(
            row=row, column=1,
            value="Variable Considerations (informational; constrained per ASC 606-10-32-11)",
        )
        c.font = SUBTOTAL_FONT
        row += 1
        for vc in contract.variable_consideration:
            ws.cell(row=row, column=1, value=vc.description)
            if vc.estimate is not None and not vc.constrained:
                ws.cell(row=row, column=5, value=round(vc.estimate, 2)).number_format = MONEY_FMT
            else:
                cc = ws.cell(row=row, column=5, value="constrained — not booked")
                cc.alignment = Alignment(horizontal="right")
            row += 1

        # Total Transaction Price line only adds value when VC exists alongside fixed fees
        c = ws.cell(row=row, column=1, value="Total Transaction Price")
        c.font = SUBTOTAL_FONT
        c.fill = SUBTOTAL_FILL
        c = ws.cell(row=row, column=5, value=round(contract.total_contract_value, 2))
        c.font = SUBTOTAL_FONT
        c.fill = SUBTOTAL_FILL
        c.number_format = MONEY_FMT
        row += 2
    else:
        row += 1

    # Step 4
    _section_header(ws, row, "STEP 4 — ALLOCATION (Relative SSP per ASC 606-10-32-29)")
    row += 1
    _table_header(ws, row, ["#", "PO Name", "SSP", "% of SSP", "Allocated TP", "", ""])
    row += 1

    ssp_first_row = row
    for i, ar in enumerate(allocation, start=1):
        ws.cell(row=row, column=1, value=i).alignment = Alignment(horizontal="center")
        ws.cell(row=row, column=2, value=ar.line_item.po_name)
        ws.cell(row=row, column=3, value=round(ar.ssp, 2)).number_format = MONEY_FMT
        ws.cell(row=row, column=4, value=ar.ssp_pct).number_format = PCT_FMT
        ws.cell(row=row, column=5, value=round(ar.allocated_tp, 2)).number_format = MONEY_FMT
        for col in range(1, 6):
            ws.cell(row=row, column=col).border = BORDER_BOX
        row += 1

    # Totals row
    ssp_last_row = row - 1
    c = ws.cell(row=row, column=2, value="Total")
    c.font = SUBTOTAL_FONT
    c.fill = SUBTOTAL_FILL
    c = ws.cell(row=row, column=3, value=f"=SUM(C{ssp_first_row}:C{ssp_last_row})")
    c.font = SUBTOTAL_FONT
    c.fill = SUBTOTAL_FILL
    c.number_format = MONEY_FMT
    c = ws.cell(row=row, column=5, value=f"=SUM(E{ssp_first_row}:E{ssp_last_row})")
    c.font = SUBTOTAL_FONT
    c.fill = SUBTOTAL_FILL
    c.number_format = MONEY_FMT

    _set_widths(ws, {1: 5, 2: 22, 3: 38, 4: 12, 5: 16, 6: 32, 7: 18})


# ---------- Tab 2: Step 5 - Schedule ----------

def _write_tab2(ws, sched: ContractSchedule) -> None:
    ws.cell(
        row=1,
        column=1,
        value=f"Revenue Recognition Schedule — {sched.contract.customer_name}",
    ).font = TITLE_FONT

    # Determine column structure: one column per PO + Total + Cumulative
    po_names = [p.po_name for p in sched.per_po]
    headers = ["Period"] + po_names + ["Total", "Cumulative"]
    _table_header(ws, 3, headers)

    row = 4
    for m in sched.months:
        ws.cell(row=row, column=1, value=_fmt_period(m))
        col = 2
        for p in sched.per_po:
            v = round(p.by_month.get(m, 0.0), 2)
            ws.cell(row=row, column=col, value=v).number_format = MONEY_FMT
            col += 1
        ws.cell(row=row, column=col, value=round(sched.totals_by_month[m], 2)).number_format = MONEY_FMT
        col += 1
        ws.cell(row=row, column=col, value=round(sched.cumulative_by_month[m], 2)).number_format = MONEY_FMT
        for c in range(1, col + 1):
            ws.cell(row=row, column=c).border = BORDER_BOX
        row += 1

    # Total row
    first_data = 4
    last_data = row - 1
    c = ws.cell(row=row, column=1, value="TOTAL")
    c.font = SUBTOTAL_FONT
    c.fill = SUBTOTAL_FILL
    col = 2
    for _ in sched.per_po:
        letter = get_column_letter(col)
        c = ws.cell(row=row, column=col, value=f"=SUM({letter}{first_data}:{letter}{last_data})")
        c.number_format = MONEY_FMT
        c.font = SUBTOTAL_FONT
        c.fill = SUBTOTAL_FILL
        col += 1
    letter = get_column_letter(col)
    c = ws.cell(row=row, column=col, value=f"=SUM({letter}{first_data}:{letter}{last_data})")
    c.number_format = MONEY_FMT
    c.font = SUBTOTAL_FONT
    c.fill = SUBTOTAL_FILL

    widths = {1: 18}
    for i in range(2, 2 + len(po_names) + 2):
        widths[i] = 22
    _set_widths(ws, widths)


# ---------- Tab 3: Journal Entries ----------

def _write_tab3(ws, contract: Contract, jes: list[JournalEntry]) -> None:
    ws.cell(
        row=1, column=1, value=f"Journal Entries — {contract.customer_name}"
    ).font = TITLE_FONT

    headers = ["Doc #", "Date", "PK", "Account", "Account Name", "Customer", "Memo", "Debit", "Credit"]
    _table_header(ws, 3, headers)

    row = 4
    for je in jes:
        for i, line in enumerate(je.lines):
            ws.cell(row=row, column=1, value=je.doc_id if i == 0 else "")
            d = ws.cell(row=row, column=2, value=je.je_date if i == 0 else None)
            d.number_format = DATE_FMT
            ws.cell(row=row, column=3, value=line.posting_key)
            ws.cell(row=row, column=4, value=line.account)
            ws.cell(row=row, column=5, value=line.account_name)
            ws.cell(row=row, column=6, value=line.customer)
            ws.cell(row=row, column=7, value=line.memo)
            if line.debit:
                ws.cell(row=row, column=8, value=round(line.debit, 2)).number_format = MONEY_FMT
            if line.credit:
                ws.cell(row=row, column=9, value=round(line.credit, 2)).number_format = MONEY_FMT
            for c in range(1, 10):
                ws.cell(row=row, column=c).border = BORDER_BOX
            row += 1

    # Posting key legend
    row += 2
    c = ws.cell(row=row, column=1, value="Posting Key Legend")
    c.font = SUBTOTAL_FONT
    c.fill = SUBTOTAL_FILL
    row += 1
    for pk, label in [
        ("01", "Customer Invoice Debit"),
        ("15", "Customer Payment Credit"),
        ("40", "Debit"),
        ("50", "Credit"),
    ]:
        ws.cell(row=row, column=1, value=pk)
        ws.cell(row=row, column=2, value=label)
        row += 1

    _set_widths(ws, {1: 42, 2: 12, 3: 5, 4: 10, 5: 30, 6: 32, 7: 38, 8: 14, 9: 14})


# ---------- public ----------

def write_workbook(
    contract: Contract,
    allocation: list[AllocationRow],
    sched: ContractSchedule,
    jes: list[JournalEntry],
    out_path: str | Path,
) -> Path:
    wb = Workbook()

    ws1 = wb.active
    ws1.title = "Steps 1-4 + VC" if contract.variable_consideration else "Steps 1-4"
    _write_tab1(ws1, contract, allocation)

    ws2 = wb.create_sheet("Step 5 - Schedule")
    _write_tab2(ws2, sched)

    ws3 = wb.create_sheet("Journal Entries")
    _write_tab3(ws3, contract, jes)

    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(out_path)
    return out_path
