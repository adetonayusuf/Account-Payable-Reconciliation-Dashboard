-- ============================================================================
-- ACCOUNTS PAYABLE RECONCILIATION — POSTGRESQL SCHEMA
-- ============================================================================
-- Run this once before loading data with 03_load_postgres.py.
-- Indexes are chosen specifically for the join/filter patterns Power BI's
-- DirectQuery or import-refresh will generate: every foreign key used in a
-- JOIN gets an index, and every column used in WHERE/GROUP BY on the
-- analytics views gets one too. Without these, the views below will work
-- correctly but scan-cost will scale linearly with table size, which you'll
-- feel the moment Power BI refreshes against the full dataset instead of a
-- sample.

DROP SCHEMA IF EXISTS ap CASCADE;
CREATE SCHEMA ap;
SET search_path TO ap;

-- ----------------------------------------------------------------------------
-- DIMENSION TABLES
-- ----------------------------------------------------------------------------
CREATE TABLE suppliers (
    supplier_id      TEXT PRIMARY KEY,
    supplier_name    TEXT NOT NULL,
    country          TEXT,
    payment_terms    TEXT,
    supplier_status  TEXT,
    risk_flag        TEXT
);

CREATE TABLE employees (
    employee_id    TEXT PRIMARY KEY,
    employee_name  TEXT NOT NULL,
    department     TEXT
);

CREATE TABLE cost_centers (
    cost_center_id    TEXT PRIMARY KEY,
    cost_center_name  TEXT NOT NULL
);

CREATE TABLE exchange_rates (
    rate_id       SERIAL PRIMARY KEY,
    rate_date     DATE NOT NULL,
    currency      TEXT NOT NULL,
    rate_to_ngn   NUMERIC(12, 2) NOT NULL
);
-- NOTE: rate_date + currency is NOT unique by design - the generator
-- samples dates randomly, so the same (date, currency) pair can legitimately
-- appear more than once (e.g. simulating multiple rate quotes on one day,
-- or simply a coincidence of random sampling at this volume). If your real
-- source system guarantees one official rate per day, add a UNIQUE
-- constraint and have the generator deduplicate before writing the CSV.

-- ----------------------------------------------------------------------------
-- FACT TABLES
-- ----------------------------------------------------------------------------
CREATE TABLE purchase_orders (
    po_id           TEXT PRIMARY KEY,
    supplier_id     TEXT REFERENCES suppliers(supplier_id),
    buyer_id        TEXT REFERENCES employees(employee_id),
    cost_center_id  TEXT REFERENCES cost_centers(cost_center_id),
    po_date         DATE NOT NULL,
    currency        TEXT NOT NULL,
    po_amount       BIGINT NOT NULL,
    status          TEXT NOT NULL
);

CREATE TABLE goods_receipts (
    grn_id           TEXT PRIMARY KEY,
    po_id            TEXT REFERENCES purchase_orders(po_id),
    supplier_id      TEXT REFERENCES suppliers(supplier_id),
    po_amount        BIGINT,
    received_amount  NUMERIC(14, 2) NOT NULL,
    po_date          DATE,
    receipt_date     DATE NOT NULL
);

CREATE TABLE supplier_invoices (
    invoice_id          TEXT PRIMARY KEY,
    vendor_invoice_no   TEXT NOT NULL,
    po_id               TEXT REFERENCES purchase_orders(po_id),
    supplier_id         TEXT REFERENCES suppliers(supplier_id),
    currency            TEXT NOT NULL,
    invoice_date        DATE NOT NULL,
    invoice_amount      NUMERIC(14, 2) NOT NULL,
    vat_amount          NUMERIC(14, 2),
    invoice_status      TEXT NOT NULL
);

CREATE TABLE payments (
    payment_id       TEXT PRIMARY KEY,
    invoice_id       TEXT REFERENCES supplier_invoices(invoice_id),
    supplier_id      TEXT REFERENCES suppliers(supplier_id),
    invoice_amount   NUMERIC(14, 2),
    invoice_date     DATE,
    payment_date     DATE NOT NULL,
    payment_amount   NUMERIC(14, 2) NOT NULL,
    payment_method   TEXT
);

-- ----------------------------------------------------------------------------
-- ANALYTICS TABLES (loaded from the Python reconciliation output, not
-- recomputed in SQL — see note at the bottom of this file on why)
-- ----------------------------------------------------------------------------
CREATE TABLE reconciliation_results (
    invoice_id                   TEXT PRIMARY KEY REFERENCES supplier_invoices(invoice_id),
    vendor_invoice_no            TEXT,
    po_id                        TEXT,
    supplier_id                  TEXT,
    currency                     TEXT,
    invoice_date                 DATE,
    invoice_amount               NUMERIC(14, 2),
    vat_amount                   NUMERIC(14, 2),
    invoice_status               TEXT,
    po_supplier_id               TEXT,
    po_currency                  TEXT,
    po_amount_master             NUMERIC(14, 2),
    po_status                    TEXT,
    po_exists                    TEXT,
    supplier_match               TEXT,
    currency_match               TEXT,
    amount_variance              NUMERIC(14, 2),
    variance_pct                 NUMERIC(8, 2),
    amount_status                TEXT,
    three_way_match_status       TEXT,
    invoice_vs_grn_variance_pct  NUMERIC(8, 2),
    is_exception                 BOOLEAN
);

CREATE TABLE exceptions_report (
    invoice_id          TEXT,
    vendor_invoice_no   TEXT,
    po_id               TEXT,
    supplier_id         TEXT,
    invoice_amount      NUMERIC(14, 2),
    invoice_date        DATE,
    exception_type      TEXT NOT NULL
);

CREATE TABLE duplicate_invoices (
    invoice_id          TEXT,
    vendor_invoice_no   TEXT,
    supplier_id         TEXT,
    invoice_amount      NUMERIC(14, 2),
    invoice_date        DATE,
    exception_type      TEXT
);

CREATE TABLE duplicate_payments (
    payment_id       TEXT,
    invoice_id       TEXT,
    supplier_id      TEXT,
    invoice_amount   NUMERIC(14, 2),
    invoice_date     DATE,
    payment_date     DATE,
    payment_amount   NUMERIC(14, 2),
    payment_method   TEXT
);

CREATE TABLE three_way_match (
    po_id                         TEXT PRIMARY KEY REFERENCES purchase_orders(po_id),
    po_amount                     BIGINT,
    status                        TEXT,
    total_received_amount         NUMERIC(14, 2),
    grn_count                     NUMERIC(10, 0),
    total_invoiced_amount         NUMERIC(14, 2),
    invoice_count                 NUMERIC(10, 0),
    grn_exists                    TEXT,
    invoice_vs_grn_variance       NUMERIC(14, 2),
    invoice_vs_grn_variance_pct   NUMERIC(8, 2),
    three_way_match_status        TEXT
);

CREATE TABLE kpi_summary (
    metric  TEXT PRIMARY KEY,
    value   NUMERIC(18, 2)
);

-- ----------------------------------------------------------------------------
-- INDEXES — every FK used in a join, every column used in a filter/group-by
-- on the views below
-- ----------------------------------------------------------------------------
CREATE INDEX idx_po_supplier        ON purchase_orders(supplier_id);
CREATE INDEX idx_po_buyer           ON purchase_orders(buyer_id);
CREATE INDEX idx_po_cost_center     ON purchase_orders(cost_center_id);
CREATE INDEX idx_po_date            ON purchase_orders(po_date);
CREATE INDEX idx_po_status          ON purchase_orders(status);

CREATE INDEX idx_grn_po             ON goods_receipts(po_id);
CREATE INDEX idx_grn_supplier       ON goods_receipts(supplier_id);
CREATE INDEX idx_grn_receipt_date   ON goods_receipts(receipt_date);

CREATE INDEX idx_inv_po             ON supplier_invoices(po_id);
CREATE INDEX idx_inv_supplier       ON supplier_invoices(supplier_id);
CREATE INDEX idx_inv_date           ON supplier_invoices(invoice_date);
CREATE INDEX idx_inv_status         ON supplier_invoices(invoice_status);

CREATE INDEX idx_pay_invoice        ON payments(invoice_id);
CREATE INDEX idx_pay_supplier       ON payments(supplier_id);
CREATE INDEX idx_pay_date           ON payments(payment_date);

CREATE INDEX idx_recon_supplier     ON reconciliation_results(supplier_id);
CREATE INDEX idx_recon_po           ON reconciliation_results(po_id);
CREATE INDEX idx_recon_date         ON reconciliation_results(invoice_date);
CREATE INDEX idx_recon_3way         ON reconciliation_results(three_way_match_status);
CREATE INDEX idx_recon_exception    ON reconciliation_results(is_exception);

CREATE INDEX idx_exc_type           ON exceptions_report(exception_type);
CREATE INDEX idx_exc_supplier       ON exceptions_report(supplier_id);
CREATE INDEX idx_exc_date           ON exceptions_report(invoice_date);

CREATE INDEX idx_dup_pay_invoice    ON duplicate_payments(invoice_id);

CREATE INDEX idx_3way_status        ON three_way_match(three_way_match_status);

-- ----------------------------------------------------------------------------
-- NOTE ON WHY THE ANALYTICS TABLES ARE LOADED, NOT RECOMPUTED IN SQL:
--
-- The earlier versions of this project defined vw_po_invoice_match,
-- vw_three_way_match, etc. as Postgres VIEWS that recompute reconciliation
-- logic live in SQL. That's a reasonable pattern in general, but it means
-- Power BI re-runs the full reconciliation CASE-statement logic on every
-- refresh, which is wasted work since the Python pipeline already computed
-- it once. Loading the Python output directly as tables (as this schema
-- does) means Power BI just reads pre-computed results - faster refreshes,
-- and the reconciliation LOGIC lives in exactly one place (the Python
-- script) instead of being duplicated and potentially drifting between a
-- Python version and a SQL view version.
--
-- If you want live SQL views as well (e.g. for analysts querying Postgres
-- directly, without going through Python), see 04_optional_sql_views.sql -
-- it reproduces the same corrected logic in pure SQL, with the same bug
-- fixes applied (grain match at PO level, no missing-PO/currency overlap).
-- ----------------------------------------------------------------------------