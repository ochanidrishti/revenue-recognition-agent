"""Canonical Contract schema shared by all parsers and consumed by the engine.

CSV parser, PDF parser, and direct JSON input all produce a Contract.
The engine only knows about Contract, keeping math deterministic and
parsers swappable.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Literal, Optional

LineCategory = Literal[
    "subscription",
    "implementation",
    "professional_services",
    "training",
    "support",
    "usage",
]

RecognitionPattern = Literal[
    "over_time_ratable",
    "milestone",
    "point_in_time",
]

BillingFrequency = Literal[
    "annual_upfront",
    "monthly",
    "quarterly",
    "semi_annual",
    "one_time",
]


@dataclass
class Milestone:
    date: date
    amount: float
    description: str = ""


@dataclass
class LineItem:
    sku: str
    po_name: str
    category: LineCategory
    fee: float                       # net price (post-discount)
    ssp: float                       # standalone selling price
    service_start: date
    service_end: Optional[date]      # None for point_in_time / milestone with no defined window
    recognition: RecognitionPattern
    list_price: Optional[float] = None
    discount: float = 0.0
    milestones: list[Milestone] = field(default_factory=list)
    distinct: bool = True            # ASC 606-10-25-19


@dataclass
class VariableConsideration:
    description: str
    vc_type: str                     # 'sla_credit', 'usage_overage', 'late_fee', 'rebate', etc.
    constrained: bool = True         # if True, not estimated in TP (conservative default)
    estimate: Optional[float] = None
    notes: str = ""


@dataclass
class BillingTerms:
    frequency: BillingFrequency
    payment_terms_days: int = 30     # Net 30 default
    payment_method: str = "ACH"


@dataclass
class Contract:
    contract_id: str
    customer_name: str
    provider_name: str
    signed_date: date
    currency: str
    billing: BillingTerms
    line_items: list[LineItem]
    variable_consideration: list[VariableConsideration] = field(default_factory=list)
    notes: str = ""

    @property
    def total_contract_value(self) -> float:
        return round(sum(li.fee for li in self.line_items), 2)

    @property
    def total_ssp(self) -> float:
        return round(sum(li.ssp for li in self.line_items), 2)


# ---------- JSON loading ----------

def _parse_date(s: str) -> date:
    return date.fromisoformat(s)


def load_contract(path: str | Path) -> Contract:
    data = json.loads(Path(path).read_text())
    return contract_from_dict(data)


def contract_from_dict(data: dict) -> Contract:
    billing = BillingTerms(
        frequency=data["billing"]["frequency"],
        payment_terms_days=data["billing"].get("payment_terms_days", 30),
        payment_method=data["billing"].get("payment_method", "ACH"),
    )

    line_items = []
    for li in data["line_items"]:
        milestones = [
            Milestone(
                date=_parse_date(m["date"]),
                amount=float(m["amount"]),
                description=m.get("description", ""),
            )
            for m in li.get("milestones", [])
        ]
        line_items.append(
            LineItem(
                sku=li["sku"],
                po_name=li["po_name"],
                category=li["category"],
                fee=float(li["fee"]),
                ssp=float(li.get("ssp", li["fee"])),
                service_start=_parse_date(li["service_start"]),
                service_end=_parse_date(li["service_end"]) if li.get("service_end") else None,
                recognition=li["recognition"],
                list_price=float(li["list_price"]) if li.get("list_price") is not None else None,
                discount=float(li.get("discount", 0.0)),
                milestones=milestones,
                distinct=li.get("distinct", True),
            )
        )

    vc = [
        VariableConsideration(
            description=v["description"],
            vc_type=v.get("vc_type", "other"),
            constrained=v.get("constrained", True),
            estimate=float(v["estimate"]) if v.get("estimate") is not None else None,
            notes=v.get("notes", ""),
        )
        for v in data.get("variable_consideration", [])
    ]

    return Contract(
        contract_id=data["contract_id"],
        customer_name=data["customer_name"],
        provider_name=data["provider_name"],
        signed_date=_parse_date(data["signed_date"]),
        currency=data.get("currency", "USD"),
        billing=billing,
        line_items=line_items,
        variable_consideration=vc,
        notes=data.get("notes", ""),
    )
