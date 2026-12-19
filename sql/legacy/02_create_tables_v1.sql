-- ============================================================================
-- RAW TABLE DDL — AP Reconciliation
-- Run this once before loading CSVs. Designed for fast COPY-based bulk load
-- and fast joins (indexes on every FK used by the views in 03_views.sql).
-- ============================================================================

DROP TABLE IF EXISTS suppliers CASCADE;
DROP TABLE IF EXISTS employees CASCADE;
DROP TABLE IF EXISTS cost_centers CASCADE;
DROP TABLE IF EXISTS purchase_orders CASCADE;
DROP TABLE IF EXISTS goods_receipts CASCADE;
DROP TABLE IF EXISTS supplier_invoices CASCADE;
DROP TABLE IF EXISTS payments CASCADE;
DROP TABLE IF EXISTS exchange_rates CASCADE;

CREATE TABLE suppliers (
    supplier_id      text PRIMARY KEY,
    supplier_name    text NOT NULL,
    country          text,
    payment_terms    text,
    supplier_status  text,
    risk_rating      text
);

CREATE TABLE employees (
    employee_id      text PRIMARY KEY,
    employee_name    text NOT NULL,
    department       text
);

CREATE TABLE cost_centers (
    cost_center_id    text PRIMARY KEY,
    cost_center_name  text NOT NULL
);

CREATE TABLE purchase_orders (
    po_id            text PRIMARY KEY,
    supplier_id      text REFERENCES suppliers(supplier_id),
    buyer_id         text REFERENCES employees(employee_id),
    cost_center_id   text REFERENCES cost_centers(cost_center_id),
    po_date          date,
    currency         text,
    po_amount        bigint,
    status           text
);

CREATE TABLE goods_receipts (
    grn_id           text PRIMARY KEY,
    po_id            text REFERENCES purchase_orders(po_id),
    supplier_id      text,
    po_amount        bigint,
    receipt_date     date,
    received_amount  double precision
);

CREATE TABLE supplier_invoices (
    invoice_id         text PRIMARY KEY,
    vendor_invoice_no  text,
    po_id              text REFERENCES purchase_orders(po_id),
    supplier_id        text,
    currency           text,
    invoice_amount     double precision,
    vat_amount         double precision,
    invoice_date       date,
    invoice_status     text
);

CREATE TABLE payments (
    payment_id       text PRIMARY KEY,
    invoice_id       text REFERENCES supplier_invoices(invoice_id),
    supplier_id      text,
    payment_date     date,
    payment_amount   double precision,
    payment_method   text
);

CREATE TABLE exchange_rates (
    rate_date      date,
    currency       text,
    rate_to_ngn    double precision
);

-- Indexes on every join/filter column the views and Power BI model will use.
-- po_id and supplier_id are already indexed via PK/FK above on the parent
-- side; these cover the child-side lookups that matter for join performance.
CREATE INDEX idx_po_supplier        ON purchase_orders (supplier_id);
CREATE INDEX idx_po_status          ON purchase_orders (status);
CREATE INDEX idx_po_date            ON purchase_orders (po_date);
CREATE INDEX idx_grn_po             ON goods_receipts (po_id);
CREATE INDEX idx_grn_supplier       ON goods_receipts (supplier_id);
CREATE INDEX idx_invoice_po         ON supplier_invoices (po_id);
CREATE INDEX idx_invoice_supplier   ON supplier_invoices (supplier_id);
CREATE INDEX idx_invoice_date       ON supplier_invoices (invoice_date);
CREATE INDEX idx_invoice_status     ON supplier_invoices (invoice_status);
CREATE INDEX idx_invoice_vendor_no  ON supplier_invoices (vendor_invoice_no);
CREATE INDEX idx_payment_invoice    ON payments (invoice_id);
CREATE INDEX idx_payment_date       ON payments (payment_date);
CREATE INDEX idx_fx_date_ccy        ON exchange_rates (rate_date, currency);