"""ASC 606 Workbench — Streamlit web app.

Upload a CSV → engine produces a 3-tab xlsx workbook (Steps 1-4 + VC,
Step 5 Schedule, Journal Entries).

Run locally:
    streamlit run app.py
"""
from __future__ import annotations

import io
import zipfile
from pathlib import Path

import streamlit as st

from engine import (
    CSVParseError,
    allocate,
    build_journal_entries,
    build_schedule,
    parse_csv_text,
    write_workbook,
)


# ---------- page setup ----------

st.set_page_config(
    page_title="ASC 606 Workbench",
    page_icon="📒",
    layout="wide",
)

ROOT = Path(__file__).parent
SAMPLE_CSV = ROOT / "samples" / "c1001_northwind.csv"


# ---------- sidebar ----------

with st.sidebar:
    st.markdown("### ASC 606 Workbench")
    st.caption("Contract → workbook in three deterministic steps")
    st.markdown(
        "1. **Upload** a CSV of contracts\n"
        "2. **Preview** how each contract was parsed\n"
        "3. **Download** the 3-tab Excel workbook"
    )
    st.divider()
    st.markdown("**CSV schema**")
    st.caption(
        "One row per line item. Contract-level fields repeat per row "
        "and must match within a `contract_id`."
    )
    if SAMPLE_CSV.exists():
        st.download_button(
            "Download sample CSV (Northwind)",
            data=SAMPLE_CSV.read_bytes(),
            file_name="c1001_northwind.csv",
            mime="text/csv",
            use_container_width=True,
        )
    st.divider()
    st.caption(
        "Engine logic encodes ASC 606 (allocation per §32-29, "
        "recognition per §25-27). Math is deterministic — same CSV in, "
        "same workbook out."
    )


# ---------- header ----------

st.title("📒 ASC 606 Workbench")
st.caption(
    "SaaS revenue recognition: contract CSV → audit-ready workbook with "
    "PO breakdown, deferred-revenue schedule, and journal entries."
)

tab_csv, tab_pdf = st.tabs(["Upload CSV", "Upload PDF (coming soon)"])


# ---------- helpers ----------

def _process_contracts(contracts) -> tuple[bytes, list[dict]]:
    """Run each contract through the engine and return (zipped xlsx bytes, summaries)."""
    summaries = []
    if len(contracts) == 1:
        c = contracts[0]
        alloc = allocate(c)
        sched = build_schedule(c, alloc)
        jes = build_journal_entries(c, sched)
        buf = io.BytesIO()
        # write to a temp path then read bytes — openpyxl writes paths cleanly
        tmp = ROOT / "output" / f"{c.contract_id}_{c.customer_name.replace(' ', '_')}_ASC606.xlsx"
        write_workbook(c, alloc, sched, jes, tmp)
        buf = tmp.read_bytes()
        summaries.append({
            "contract_id": c.contract_id,
            "customer": c.customer_name,
            "tcv": c.total_contract_value,
            "months": len(sched.months),
            "je_count": len(jes),
            "balanced": all(je.is_balanced() for je in jes),
        })
        return buf, summaries

    # Multi-contract: zip together
    zip_buf = io.BytesIO()
    with zipfile.ZipFile(zip_buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for c in contracts:
            alloc = allocate(c)
            sched = build_schedule(c, alloc)
            jes = build_journal_entries(c, sched)
            tmp = ROOT / "output" / f"{c.contract_id}_{c.customer_name.replace(' ', '_')}_ASC606.xlsx"
            write_workbook(c, alloc, sched, jes, tmp)
            zf.write(tmp, arcname=tmp.name)
            summaries.append({
                "contract_id": c.contract_id,
                "customer": c.customer_name,
                "tcv": c.total_contract_value,
                "months": len(sched.months),
                "je_count": len(jes),
                "balanced": all(je.is_balanced() for je in jes),
            })
    return zip_buf.getvalue(), summaries


def _render_contract_preview(contracts):
    for c in contracts:
        with st.expander(
            f"📄  {c.contract_id} — {c.customer_name}   ·   "
            f"TCV ${c.total_contract_value:,.2f}",
            expanded=(len(contracts) == 1),
        ):
            meta_cols = st.columns(4)
            meta_cols[0].metric("Signed", c.signed_date.isoformat())
            meta_cols[1].metric("Currency", c.currency)
            meta_cols[2].metric("Billing", c.billing.frequency)
            meta_cols[3].metric("Payment terms", f"Net {c.billing.payment_terms_days}")
            st.markdown("**Performance obligations**")
            st.dataframe(
                [
                    {
                        "SKU": li.sku,
                        "PO Name": li.po_name,
                        "Category": li.category,
                        "Recognition": li.recognition,
                        "Fee": f"${li.fee:,.2f}",
                        "SSP": f"${li.ssp:,.2f}",
                        "Start": li.service_start.isoformat(),
                        "End": li.service_end.isoformat() if li.service_end else "—",
                        "Milestones": len(li.milestones) if li.milestones else "—",
                    }
                    for li in c.line_items
                ],
                use_container_width=True,
                hide_index=True,
            )


# ---------- CSV tab ----------

with tab_csv:
    st.subheader("1. Upload a CSV")
    upload = st.file_uploader(
        "Drag a contract CSV here, or click to browse",
        type=["csv"],
        key="csv_upload",
    )

    if upload is None:
        st.info(
            "Drop a CSV to begin. Use the **sample CSV** in the sidebar to see "
            "the expected format — one row per line item, contract-level fields "
            "repeated on each row.",
            icon="ℹ️",
        )
    else:
        try:
            text = upload.getvalue().decode("utf-8")
        except UnicodeDecodeError:
            st.error("Could not decode the file as UTF-8. Re-save as UTF-8 and retry.")
            st.stop()

        try:
            contracts = parse_csv_text(text)
        except CSVParseError as e:
            st.error(f"**CSV parse error:** {e}")
            st.stop()

        st.success(
            f"Parsed **{len(contracts)}** contract"
            f"{'s' if len(contracts) != 1 else ''} "
            f"({sum(len(c.line_items) for c in contracts)} line items total)."
        )

        st.subheader("2. Preview parsed contracts")
        _render_contract_preview(contracts)

        st.subheader("3. Generate workbook")
        if st.button("Generate ASC 606 workbook(s)", type="primary", use_container_width=True):
            with st.spinner("Running engine..."):
                data, summaries = _process_contracts(contracts)

            st.markdown("**Engine results**")
            st.dataframe(
                [
                    {
                        "Contract": s["contract_id"],
                        "Customer": s["customer"],
                        "TCV": f"${s['tcv']:,.2f}",
                        "Months": s["months"],
                        "JEs": s["je_count"],
                        "All balanced": "✓" if s["balanced"] else "✗",
                    }
                    for s in summaries
                ],
                use_container_width=True,
                hide_index=True,
            )

            if len(contracts) == 1:
                c = contracts[0]
                file_name = f"{c.contract_id}_{c.customer_name.replace(' ', '_')}_ASC606.xlsx"
                mime = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            else:
                file_name = "asc606_workbooks.zip"
                mime = "application/zip"

            st.download_button(
                "⬇  Download workbook",
                data=data,
                file_name=file_name,
                mime=mime,
                use_container_width=True,
                type="primary",
            )


# ---------- PDF tab ----------

with tab_pdf:
    st.info(
        "**PDF upload — coming soon.** Phase 1.5 will parse signed contract "
        "PDFs into the same workbook output. For now, hand-transcribe the "
        "key terms into the CSV.",
        icon="🚧",
    )
