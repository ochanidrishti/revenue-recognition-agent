"""Generate journal entries for the contract lifecycle.

Three JE families:
  1. Invoice  — on signing date for annual_upfront; Dr AR, Cr Deferred Revenue (split by PO category)
  2. Recognition — month-end; Dr Deferred Revenue, Cr Revenue (one entry per PO per month)
  3. Payment — signed_date + payment_terms_days; Dr Bank, Cr AR

Posting keys (SAP-style):
  01 — Customer Invoice Debit
  15 — Customer Payment Credit
  40 — Debit
  50 — Credit

Chart of accounts (defaults; overridable):
  1010 Bank - Operating
  1100 Accounts Receivable
  2300 Deferred Revenue - Subscription
  2310 Deferred Revenue - Services
  4010 Revenue - Subscription
  4020 Revenue - Professional Services
  4030 Revenue - Other
"""
from __future__ import annotations

from calendar import monthrange
from dataclasses import dataclass, field
from datetime import date, timedelta

from .contract import Contract, LineItem
from .schedule import ContractSchedule


# ---------- Chart of accounts ----------

DEFAULT_COA = {
    "bank":        ("1010", "Bank - SVB Operating"),
    "ar":          ("1100", "Accounts Receivable"),
    "def_sub":     ("2300", "Deferred Revenue - Subscription"),
    "def_svc":     ("2310", "Deferred Revenue - Services"),
    "rev_sub":     ("4010", "Revenue - Subscription"),
    "rev_ps":      ("4020", "Revenue - Professional Services"),
    "rev_other":   ("4030", "Revenue - Other"),
}


def _deferred_account(category: str, coa: dict) -> tuple[str, str]:
    if category == "subscription":
        return coa["def_sub"]
    return coa["def_svc"]


def _revenue_account(category: str, coa: dict) -> tuple[str, str]:
    if category == "subscription":
        return coa["rev_sub"]
    if category in ("implementation", "professional_services", "training"):
        return coa["rev_ps"]
    return coa["rev_other"]


# ---------- JE data model ----------

@dataclass
class JELine:
    posting_key: str
    account: str
    account_name: str
    customer: str
    memo: str
    debit: float = 0.0
    credit: float = 0.0


@dataclass
class JournalEntry:
    doc_id: str
    je_date: date
    lines: list[JELine] = field(default_factory=list)

    @property
    def total_debit(self) -> float:
        return round(sum(l.debit for l in self.lines), 2)

    @property
    def total_credit(self) -> float:
        return round(sum(l.credit for l in self.lines), 2)

    def is_balanced(self) -> bool:
        return abs(self.total_debit - self.total_credit) < 0.01


# ---------- helpers ----------

def _month_end(month_start: date) -> date:
    last = monthrange(month_start.year, month_start.month)[1]
    return date(month_start.year, month_start.month, last)


# ---------- JE builders ----------

def _invoice_je(contract: Contract, allocated_by_sku: dict[str, float], coa: dict) -> JournalEntry:
    customer = contract.customer_name
    cid = contract.contract_id
    doc_id = f"JE-ASC606-{cid}-INV-01"
    je = JournalEntry(doc_id=doc_id, je_date=contract.signed_date)

    total = round(sum(allocated_by_sku.values()), 2)
    ar_acct, ar_name = coa["ar"]
    je.lines.append(
        JELine(
            posting_key="01",
            account=ar_acct,
            account_name=ar_name,
            customer=customer,
            memo=f"Invoice {doc_id} — {customer}",
            debit=total,
        )
    )

    # group deferred revenue lines by deferred account (subscription vs services)
    by_def_acct: dict[tuple[str, str], list[tuple[str, float]]] = {}
    for li in contract.line_items:
        amt = allocated_by_sku.get(li.sku, 0.0)
        if amt <= 0:
            continue
        def_acct, def_name = _deferred_account(li.category, coa)
        by_def_acct.setdefault((def_acct, def_name), []).append((li.sku, amt))

    for (def_acct, def_name), entries in by_def_acct.items():
        bucket_total = round(sum(amt for _, amt in entries), 2)
        memo_label = "subscription" if def_acct == coa["def_sub"][0] else "services"
        je.lines.append(
            JELine(
                posting_key="50",
                account=def_acct,
                account_name=def_name,
                customer=customer,
                memo=f"Defer {memo_label} — {cid}",
                credit=bucket_total,
            )
        )
    return je


def _recognition_jes(contract: Contract, sched: ContractSchedule, coa: dict) -> list[JournalEntry]:
    cid = contract.contract_id
    customer = contract.customer_name
    jes: list[JournalEntry] = []

    # iterate months in order, then POs in original line-item order for stable output
    sku_to_po = {p.sku: p for p in sched.per_po}
    line_items_order = [li for li in contract.line_items if li.sku in sku_to_po]

    for month in sched.months:
        ym = f"{month.year:04d}-{month.month:02d}"
        je_dt = _month_end(month)
        for li in line_items_order:
            amt = sku_to_po[li.sku].by_month.get(month, 0.0)
            if amt <= 0:
                continue
            doc_id = f"JE-ASC606-{cid}-REV-{ym}-{li.sku}"
            je = JournalEntry(doc_id=doc_id, je_date=je_dt)
            def_acct, def_name = _deferred_account(li.category, coa)
            rev_acct, rev_name = _revenue_account(li.category, coa)
            je.lines.append(
                JELine(
                    posting_key="40",
                    account=def_acct,
                    account_name=def_name,
                    customer=customer,
                    memo=f"Release deferred — {li.sku}",
                    debit=round(amt, 2),
                )
            )
            je.lines.append(
                JELine(
                    posting_key="50",
                    account=rev_acct,
                    account_name=rev_name,
                    customer=customer,
                    memo=f"Recognize revenue — {li.sku}",
                    credit=round(amt, 2),
                )
            )
            jes.append(je)
    return jes


def _payment_je(contract: Contract, allocated_by_sku: dict[str, float], coa: dict) -> JournalEntry:
    customer = contract.customer_name
    cid = contract.contract_id
    pay_date = contract.signed_date + timedelta(days=contract.billing.payment_terms_days)
    doc_id = f"JE-ASC606-{cid}-PMT-01"
    je = JournalEntry(doc_id=doc_id, je_date=pay_date)

    total = round(sum(allocated_by_sku.values()), 2)
    bank_acct, bank_name = coa["bank"]
    ar_acct, ar_name = coa["ar"]
    je.lines.append(
        JELine(
            posting_key="40",
            account=bank_acct,
            account_name=bank_name,
            customer=customer,
            memo=f"{contract.billing.payment_method} receipt — {cid}",
            debit=total,
        )
    )
    je.lines.append(
        JELine(
            posting_key="15",
            account=ar_acct,
            account_name=ar_name,
            customer=customer,
            memo=f"Apply payment to AR — {cid}",
            credit=total,
        )
    )
    return je


# ---------- public ----------

def build_journal_entries(
    contract: Contract,
    sched: ContractSchedule,
    coa: dict | None = None,
) -> list[JournalEntry]:
    coa = coa or DEFAULT_COA

    # Total recognition per SKU = invoiced/deferred amount per SKU.
    # Use allocated TP from allocation rows (not raw fee) so bundle discounts
    # flow through to deferred-revenue balances correctly.
    allocated_by_sku = {row.line_item.sku: row.allocated_tp for row in sched.allocation}

    jes: list[JournalEntry] = []
    # 1. Invoice on signing date
    jes.append(_invoice_je(contract, allocated_by_sku, coa))
    # 2. Monthly recognition entries
    jes.extend(_recognition_jes(contract, sched, coa))
    # 3. Payment entry
    jes.append(_payment_je(contract, allocated_by_sku, coa))

    # Sort by date for presentation (stable within same date due to deterministic build order)
    jes.sort(key=lambda j: (j.je_date, j.doc_id))
    return jes
