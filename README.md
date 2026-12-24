# Accounts Payable Reconciliation Dashboard

**Where is the money going?** An end-to-end analytics project that audits 80,000 purchase orders and $190bn of supplier invoices, flags the ones that don't add up, and presents the findings in a six-page Power BI dashboard.

`Python` → `PostgreSQL` → `Power BI`

---

## The idea in plain English

A company should only pay a supplier's bill when three documents agree. This is called a **3-way match**:

1. **Purchase Order (PO):** what the company agreed to buy, and at what price
2. **Goods Receipt (GRN):** what actually arrived
3. **Supplier Invoice:** what the supplier is asking to be paid

When they don't agree, money leaks. This project checks every invoice for six kinds of mismatch:

| Exception | What it means |
|---|---|
| 3-Way Match Failure | Billed for more than was delivered |
| Duplicate Invoice | The same bill submitted twice |
| Overbilling | Charged above the agreed amount |
| Missing PO | No approved order behind the bill |
| Currency Mismatch | Invoice currency differs from the order |
| Supplier Mismatch | Bill from a different supplier than the order |

## Headline results

All figures come from the synthetic dataset in this repository, with all filters cleared.

| Metric | Value |
|---|---|
| Purchase orders reviewed | 80,000 |
| Invoices reviewed | 77,547 |
| Total invoiced | $190.65bn |
| Total paid | $138.80bn (72.8% coverage) |
| Outstanding liability | $51.85bn |
| Invoices with at least one exception | 9,933 (12.81%) |
| Exception flags raised (an invoice can carry several) | 14,956 |
| Duplicate payments detected | 340 |
| POs matched cleanly at the 3-way level | 88.1% |
| 3-way match failure rate | 4.1% (3,282 POs) |
| Open invoices older than 90 days | 97.0% |
| Sanctioned high-risk suppliers | 48 |

> The data is **synthetic** (generated with Python and Faker). No real company or supplier information is used.

## Dashboard preview

### Executive Summary
![Executive Summary](images/01_executive_summary.png)

### Supplier Risk
![Supplier Risk](images/03_supplier_risk.png)

### Three-Way Matching
![Three-Way Matching](images/04_three_way_matching.png)

### Invoice Ageing
![Invoice Ageing](images/05_invoice_ageing.png)

### Invoice Detail
![Invoice Detail](images/06_invoice_detail.png)

The report also has an **Exception Analysis** page (exception value by type, count distribution, monthly trend and duplicate payments).

> **Note on totals:** the dashboard's *Total Exception Value* card ($39.7bn) adds up value per exception line, so an invoice with several exceptions is counted more than once. The distinct value of the 9,933 flagged invoices is $25.9bn.

## How it works

```
01_generate_data.py   →  data/*.csv                 synthetic POs, receipts, invoices, payments
02_reconcile.py       →  outputs/*.csv              3-way match, exception flags, duplicates
03_load_postgres.py   →  PostgreSQL schema "ap"     bulk load with COPY
04_optional_sql_views →  SQL views                  ad-hoc querying outside Power BI
Power BI              →  six-page dashboard         star schema, DAX measures
```

Run it at the full 80K-PO scale in well under a minute: generation ~4s, reconciliation ~3s, Postgres load ~15s.

## Getting started

**Requirements:** Python 3, PostgreSQL (developed and tested on PostgreSQL 16), and Power BI Desktop to open the report.

```bash
git clone https://github.com/adetonayusuf/Account-Payable-Reconciliation-Dashboard.git
cd Account-Payable-Reconciliation-Dashboard
pip install -r requirements.txt

# 1. Create the schema (once)
psql -h localhost -U postgres -d ap_reconciliation -f sql/00_schema.sql

# 2. Generate synthetic source data -> ./data
python python/01_generate_data.py

# 3. Run the reconciliation logic -> ./outputs
python python/02_reconcile.py

# 4. Load everything into PostgreSQL (credentials come from environment variables)
export PGHOST=localhost PGPORT=5432 PGDATABASE=ap_reconciliation PGUSER=postgres PGPASSWORD=<your-password>
python python/03_load_postgres.py

# 5. (Optional) create the SQL views
psql -h localhost -U postgres -d ap_reconciliation -f sql/04_optional_sql_views.sql
```

Credentials are never stored in the code. See `.env.example` for the variables used.

### Connecting Power BI

*Get Data → PostgreSQL database →* enter your server and database, schema `ap`. Use **Import** mode: at this row count it is far more responsive than DirectQuery. The DAX measures and page-by-page build notes are in [`docs/`](docs).

## Data model

![Data model](images/data_model.png)

Star schema: dimension tables for suppliers, employees, cost centres and exchange rates; fact tables for purchase orders, goods receipts, invoices and payments; plus reconciliation results and an exception report.

## Design decisions worth noting

- **Invoices are billed against what was received, not the PO.** That is how real partial-delivery billing works, so a simple invoice-vs-PO check shows a variance on most invoices by design (see [`docs/explanatory_notes.txt`](docs/explanatory_notes.txt)). The 4.1% 3-way failure rate is the real risk signal.
- **One root cause per invoice.** Missing-PO invoices are excluded from the currency and supplier checks, so they are not double-counted.
- **Duplicate payments are deliberately injected** (about 0.3% of paid invoices) so the detection logic has something real to find.
- **Dates are anchored to the generation date**, so invoice ageing stays realistic whenever the data is regenerated.
- **Supplier risk uses a minimum-volume rule** (20+ invoices) so small-sample noise does not dominate the ranking.
- **Bulk loading uses `COPY`**, not row-by-row inserts.

## Repository structure

```
├── python/          generator, reconciliation engine, loader (+ legacy/ v1 script)
├── sql/             schema and views (+ legacy/ v1 tables)
├── docs/            DAX measures, page-build guide, explanatory notes
├── images/          dashboard screenshots and data model
├── requirements.txt
├── .env.example
└── LICENSE
```

The Power BI file (`.pbix`) is attached to the [**v1.0 release**](https://github.com/adetonayusuf/Account-Payable-Reconciliation-Dashboard/releases/tag/v1.0) because of its size.

## About

Built by **Adetona Yusuf**, Chartered Accountant (ICAN) and Microsoft Certified Power BI Data Analyst, with experience across financial reporting, treasury, business intelligence and data engineering.

## Licence

MIT. See [LICENSE](LICENSE).
