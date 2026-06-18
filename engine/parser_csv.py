"""CSV → Contract parser.

Denormalized schema: one row per line item, contract-level fields repeated.
Rows are grouped by contract_id to produce one Contract per group.

Required columns:
  contract_id, customer_name, provider_name, signed_date, currency,
  billing_frequency, payment_terms_days, payment_method,
  sku, po_name, category, fee, ssp, service_start, recognition

Conditionally required:
  service_end       — required if recognition == 'over_time_ratable'
  milestones        — required if recognition == 'milestone'
                       format: 'YYYY-MM-DD:amount;YYYY-MM-DD:amount;...'

Optional:
  discount (default 0.0), distinct (default True), list_price
"""
from __future__ import annotations

import csv
import io
from datetime import date
from pathlib import Path
from typing import Iterable

from .contract import (
    BillingTerms,
    Contract,
    LineItem,
    Milestone,
    contract_from_dict,
)


REQUIRED_COLUMNS = {
    "contract_id", "customer_name", "provider_name", "signed_date", "currency",
    "billing_frequency", "payment_terms_days", "payment_method",
    "sku", "po_name", "category", "fee", "ssp", "service_start", "recognition",
}


class CSVParseError(ValueError):
    """Raised when the CSV cannot be parsed into Contracts."""


def _strip(v) -> str:
    return (v or "").strip()


def _is_blank(v) -> bool:
    return _strip(v) == ""


def _parse_milestones(raw: str, row_label: str) -> list[dict]:
    """`2025-11-15:9333.33;2025-12-15:9333.33` → list of milestone dicts."""
    out = []
    raw = _strip(raw)
    if not raw:
        return out
    for chunk in raw.split(";"):
        chunk = chunk.strip()
        if not chunk:
            continue
        if ":" not in chunk:
            raise CSVParseError(
                f"{row_label}: milestone '{chunk}' missing ':' "
                f"(expected 'YYYY-MM-DD:amount')"
            )
        ds, amt = chunk.split(":", 1)
        try:
            date.fromisoformat(ds.strip())
        except ValueError as e:
            raise CSVParseError(f"{row_label}: bad milestone date '{ds}': {e}") from e
        try:
            amount = float(amt.strip())
        except ValueError as e:
            raise CSVParseError(f"{row_label}: bad milestone amount '{amt}': {e}") from e
        out.append({"date": ds.strip(), "amount": amount})
    return out


def _parse_bool(raw: str, default: bool) -> bool:
    s = _strip(raw).lower()
    if s in ("", "none", "null"):
        return default
    if s in ("true", "t", "yes", "y", "1"):
        return True
    if s in ("false", "f", "no", "n", "0"):
        return False
    raise CSVParseError(f"Cannot parse boolean from {raw!r}")


def parse_csv_text(text: str) -> list[Contract]:
    """Parse CSV text into one or more Contract objects, grouped by contract_id."""
    reader = csv.DictReader(io.StringIO(text))
    if reader.fieldnames is None:
        raise CSVParseError("CSV has no header row")

    headers = {h.strip() for h in reader.fieldnames}
    missing = REQUIRED_COLUMNS - headers
    if missing:
        raise CSVParseError(f"Missing required columns: {sorted(missing)}")

    # group rows by contract_id, preserving first-occurrence order
    groups: dict[str, list[dict]] = {}
    order: list[str] = []
    for i, row in enumerate(reader, start=2):  # row 2 = first data row
        cid = _strip(row.get("contract_id", ""))
        if not cid:
            raise CSVParseError(f"Row {i}: blank contract_id")
        if cid not in groups:
            groups[cid] = []
            order.append(cid)
        row["_row_num"] = i
        groups[cid].append(row)

    return [_group_to_contract(cid, groups[cid]) for cid in order]


def parse_csv_file(path: str | Path) -> list[Contract]:
    return parse_csv_text(Path(path).read_text())


# ---------- internal: group → Contract ----------

_CONTRACT_FIELDS = (
    "customer_name", "provider_name", "signed_date", "currency",
    "billing_frequency", "payment_terms_days", "payment_method",
)


def _group_to_contract(contract_id: str, rows: list[dict]) -> Contract:
    if not rows:
        raise CSVParseError(f"Contract {contract_id}: no line items")

    # Validate contract-level fields are consistent across rows
    head = rows[0]
    for field in _CONTRACT_FIELDS:
        head_v = _strip(head.get(field, ""))
        if head_v == "":
            raise CSVParseError(
                f"Contract {contract_id}, row {head['_row_num']}: missing '{field}'"
            )
        for r in rows[1:]:
            v = _strip(r.get(field, ""))
            if v != head_v:
                raise CSVParseError(
                    f"Contract {contract_id}, row {r['_row_num']}: '{field}' "
                    f"differs from first row ({v!r} vs {head_v!r})"
                )

    # Build the contract dict consumable by contract_from_dict
    line_items = []
    for r in rows:
        recognition = _strip(r["recognition"])
        if recognition not in ("over_time_ratable", "milestone", "point_in_time"):
            raise CSVParseError(
                f"Contract {contract_id}, row {r['_row_num']}: unknown recognition "
                f"{recognition!r}"
            )

        service_end = _strip(r.get("service_end", ""))
        if recognition == "over_time_ratable" and not service_end:
            raise CSVParseError(
                f"Contract {contract_id}, row {r['_row_num']} (SKU {r['sku']}): "
                f"service_end required for over_time_ratable recognition"
            )

        milestones_raw = _strip(r.get("milestones", ""))
        if recognition == "milestone" and not milestones_raw:
            raise CSVParseError(
                f"Contract {contract_id}, row {r['_row_num']} (SKU {r['sku']}): "
                f"milestones required for milestone recognition"
            )

        try:
            fee = float(_strip(r["fee"]))
            ssp = float(_strip(r["ssp"]))
        except ValueError as e:
            raise CSVParseError(
                f"Contract {contract_id}, row {r['_row_num']}: bad fee/ssp ({e})"
            ) from e

        li = {
            "sku": _strip(r["sku"]),
            "po_name": _strip(r["po_name"]),
            "category": _strip(r["category"]),
            "fee": fee,
            "ssp": ssp,
            "service_start": _strip(r["service_start"]),
            "service_end": service_end or None,
            "recognition": recognition,
            "distinct": _parse_bool(r.get("distinct", ""), default=True),
        }
        if not _is_blank(r.get("discount", "")):
            li["discount"] = float(_strip(r["discount"]))
        if not _is_blank(r.get("list_price", "")):
            li["list_price"] = float(_strip(r["list_price"]))
        if milestones_raw:
            li["milestones"] = _parse_milestones(
                milestones_raw,
                row_label=f"Contract {contract_id}, row {r['_row_num']} (SKU {r['sku']})",
            )
        line_items.append(li)

    try:
        payment_terms_days = int(_strip(head["payment_terms_days"]))
    except ValueError as e:
        raise CSVParseError(
            f"Contract {contract_id}: bad payment_terms_days ({e})"
        ) from e

    contract_dict = {
        "contract_id": contract_id,
        "customer_name": _strip(head["customer_name"]),
        "provider_name": _strip(head["provider_name"]),
        "signed_date": _strip(head["signed_date"]),
        "currency": _strip(head["currency"]),
        "billing": {
            "frequency": _strip(head["billing_frequency"]),
            "payment_terms_days": payment_terms_days,
            "payment_method": _strip(head["payment_method"]),
        },
        "line_items": line_items,
        "variable_consideration": [],
    }
    return contract_from_dict(contract_dict)
