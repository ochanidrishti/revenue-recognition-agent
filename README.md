# ASC 606 Workbench

A deterministic SaaS revenue recognition tool. Upload a contract CSV, get back a 3-tab Excel workbook with the ASC 606 5-step analysis, monthly recognition schedule, and proposed journal entries.

## What it does

| Tab | Contents |
| --- | --- |
| **Steps 1-4 (+ VC)** | Contract identification checklist, performance obligations, transaction price + variable consideration (when present), SSP allocation |
| **Step 5 - Schedule** | Monthly revenue recognition by PO with cumulative total |
| **Journal Entries** | Invoice → monthly recognition releases → cash receipt, SAP-style posting keys |

The math is implemented in deterministic Python — same CSV in, same workbook out. The LLM is only used (in v1.5) for parsing free-form PDF contracts into the structured Contract schema; once data is structured, no AI is in the calculation path.

## Live demo

**Try it now:** <https://asc606-workbench.streamlit.app>

No account needed. Use the sidebar to download the sample CSV, then upload it back to see the full workflow. The PDF tab takes a signed contract PDF and uses Claude to extract the line items into the same Contract schema; the math downstream stays fully deterministic.

## Run locally

```bash
pip install -r requirements.txt
streamlit run app.py
```

Open <http://localhost:8501>.

## CSV format

One row per line item; contract-level fields are repeated on each row. See [samples/c1001_northwind.csv](samples/c1001_northwind.csv) for a working example.

Required columns:
`contract_id, customer_name, provider_name, signed_date, currency, billing_frequency, payment_terms_days, payment_method, sku, po_name, category, fee, ssp, service_start, recognition`

Conditionally required:
- `service_end` — required when `recognition = over_time_ratable`
- `milestones` — required when `recognition = milestone`; format `YYYY-MM-DD:amount;YYYY-MM-DD:amount;...`

Optional: `discount` (default 0), `distinct` (default true), `list_price`.

## ASC 606 conventions

- **Allocation**: relative SSP per ASC 606-10-32-29
- **Subscription recognition**: over-time, straight-line, daily proration for partial months (per ASC 606-10-25-27)
- **Implementation**: milestone or over-time as specified per line item
- **Variable consideration**: collected as metadata, marked `constrained: true` by default (no estimation in v1)
- **Material rights, contract modifications, financing components**: out of scope for v1
