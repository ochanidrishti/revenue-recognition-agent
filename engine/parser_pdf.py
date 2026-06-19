"""PDF text → Contract JSON via Claude.

The LLM is used ONLY for the unstructured→structured boundary. Once
contract_from_dict succeeds, the engine takes over and produces the
workbook deterministically.

Model: claude-haiku-4-5 — cheap, fast, more than enough for this extraction.
"""
from __future__ import annotations

import json
import os
from typing import Optional

import anthropic

from .contract import Contract, contract_from_dict


MODEL = "claude-haiku-4-5"

EXTRACTION_TOOL = {
    "name": "record_contract",
    "description": (
        "Record the SaaS contract details in the canonical schema used by the "
        "ASC 606 engine."
    ),
    "input_schema": {
        "type": "object",
        "additionalProperties": False,
        "required": [
            "contract_id",
            "customer_name",
            "provider_name",
            "signed_date",
            "currency",
            "billing",
            "line_items",
        ],
        "properties": {
            "contract_id": {
                "type": "string",
                "description": (
                    "Short contract identifier (e.g. 'C-1001' or the agreement number). "
                    "Use the agreement number itself if no separate contract ID is present."
                ),
            },
            "customer_name": {"type": "string"},
            "provider_name": {"type": "string"},
            "signed_date": {
                "type": "string",
                "description": "Effective date, ISO format YYYY-MM-DD.",
            },
            "currency": {"type": "string", "description": "ISO currency code, e.g. USD."},
            "billing": {
                "type": "object",
                "additionalProperties": False,
                "required": ["frequency", "payment_terms_days", "payment_method"],
                "properties": {
                    "frequency": {
                        "type": "string",
                        "enum": [
                            "annual_upfront",
                            "monthly",
                            "quarterly",
                            "semi_annual",
                            "one_time",
                        ],
                    },
                    "payment_terms_days": {"type": "integer", "minimum": 0},
                    "payment_method": {"type": "string"},
                },
            },
            "line_items": {
                "type": "array",
                "minItems": 1,
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": [
                        "sku",
                        "po_name",
                        "category",
                        "fee",
                        "ssp",
                        "service_start",
                        "recognition",
                    ],
                    "properties": {
                        "sku": {"type": "string"},
                        "po_name": {
                            "type": "string",
                            "description": "Human-readable name of the performance obligation.",
                        },
                        "category": {
                            "type": "string",
                            "enum": [
                                "subscription",
                                "implementation",
                                "professional_services",
                                "training",
                                "support",
                                "usage",
                            ],
                        },
                        "fee": {"type": "number"},
                        "ssp": {
                            "type": "number",
                            "description": (
                                "Standalone selling price. Use the net fee if no separate "
                                "SSP is stated."
                            ),
                        },
                        "service_start": {"type": "string", "description": "YYYY-MM-DD."},
                        "service_end": {
                            "type": ["string", "null"],
                            "description": (
                                "YYYY-MM-DD. Required when recognition='over_time_ratable'. "
                                "Null for milestone or point_in_time."
                            ),
                        },
                        "recognition": {
                            "type": "string",
                            "enum": ["over_time_ratable", "milestone", "point_in_time"],
                            "description": (
                                "over_time_ratable for subscriptions; milestone for "
                                "implementation/PS billed at milestones; point_in_time for "
                                "one-shot deliverables."
                            ),
                        },
                        "milestones": {
                            "type": "array",
                            "description": "Required when recognition='milestone'.",
                            "items": {
                                "type": "object",
                                "additionalProperties": False,
                                "required": ["date", "amount"],
                                "properties": {
                                    "date": {"type": "string"},
                                    "amount": {"type": "number"},
                                    "description": {"type": "string"},
                                },
                            },
                        },
                        "discount": {"type": "number", "minimum": 0},
                        "distinct": {"type": "boolean"},
                    },
                },
            },
            "variable_consideration": {
                "type": "array",
                "description": (
                    "SLA credits, late-payment interest, usage overages, rebates, etc. "
                    "Empty array if the contract has none."
                ),
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["description", "vc_type"],
                    "properties": {
                        "description": {"type": "string"},
                        "vc_type": {
                            "type": "string",
                            "enum": [
                                "sla_credit",
                                "late_fee",
                                "usage_overage",
                                "rebate",
                                "other",
                            ],
                        },
                        "constrained": {"type": "boolean"},
                        "estimate": {"type": ["number", "null"]},
                        "notes": {"type": "string"},
                    },
                },
            },
            "notes": {"type": "string"},
        },
    },
}


SYSTEM_PROMPT = (
    "You extract SaaS contract terms from contract text into a strict JSON "
    "schema used by an ASC 606 revenue recognition engine.\n\n"
    "Rules:\n"
    "1. Use only facts present in the document. If a field isn't stated, "
    "omit optional fields and choose the most defensible value for required "
    "ones (e.g. ssp = fee when no separate SSP is given).\n"
    "2. Subscriptions are over_time_ratable with explicit service_start and "
    "service_end dates.\n"
    "3. Implementation / professional services / training: if the contract "
    "names milestones with dates, use recognition='milestone' and populate "
    "the milestones array (split amount evenly if individual amounts aren't "
    "stated). If the contract says services are delivered over a window with "
    "no milestones, use over_time_ratable with that window. Otherwise use "
    "point_in_time at service_start.\n"
    "4. Variable consideration: capture SLA credits, late-payment interest, "
    "usage overages, etc. Mark constrained=true by default (do not estimate).\n"
    "5. Dates must be ISO YYYY-MM-DD.\n"
    "6. Call the record_contract tool exactly once with the extracted data."
)


class PDFParseError(RuntimeError):
    pass


def parse_pdf_text(
    text: str,
    *,
    api_key: Optional[str] = None,
    model: str = MODEL,
) -> Contract:
    """Send extracted PDF text to Claude and return a validated Contract."""
    key = api_key or os.environ.get("ANTHROPIC_API_KEY")
    if not key:
        raise PDFParseError(
            "No Anthropic API key provided. Set ANTHROPIC_API_KEY or pass api_key=..."
        )

    client = anthropic.Anthropic(api_key=key)

    user_msg = (
        "Extract the contract terms from the document below into the "
        "record_contract tool. The document text:\n\n"
        f"<contract>\n{text}\n</contract>"
    )

    response = client.messages.create(
        model=model,
        max_tokens=4096,
        system=SYSTEM_PROMPT,
        tools=[EXTRACTION_TOOL],
        tool_choice={"type": "tool", "name": "record_contract"},
        messages=[{"role": "user", "content": user_msg}],
    )

    tool_use = next(
        (b for b in response.content if getattr(b, "type", None) == "tool_use"),
        None,
    )
    if tool_use is None:
        raise PDFParseError(
            f"Claude did not return a tool_use block. stop_reason={response.stop_reason}"
        )

    data = tool_use.input
    if isinstance(data, str):
        try:
            data = json.loads(data)
        except json.JSONDecodeError as e:
            raise PDFParseError(f"Tool input was not valid JSON: {e}") from e
    if not isinstance(data, dict):
        raise PDFParseError(f"Tool input was not a JSON object: {type(data).__name__}")

    data.setdefault("variable_consideration", [])

    try:
        return contract_from_dict(data)
    except (KeyError, ValueError, TypeError) as e:
        raise PDFParseError(f"Extracted JSON failed validation: {e}") from e
