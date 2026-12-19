-- ============================================================================
-- OPTIONAL: LIVE SQL VIEWS (corrected versions of the original vw_* views)
-- ============================================================================
-- Only run this if you want analysts to be able to query live reconciliation
-- logic directly in Postgres, independent of the Python pipeline. Power BI
-- itself should still point at the loaded tables from 00_schema.sql (faster,
-- single source of truth) - these views are for ad-hoc SQL use.
--
-- Bug fixes applied vs. the original views you sent:
--   1. vw_supplier_risk referenced "amount_variance" but vw_po_invoice_match
--      only exposes "variance_amount" - this would have thrown a column-does-
--      not-exist error. Fixed to use the correct column name.
--   2. vw_po_invoice_match's CASE statement checked currency mismatch even
--      when the PO was missing (NULL po.currency), silently double-counting
--      every Missing-PO row as a Currency Mismatch too. Fixed with an
--      explicit "WHEN p.po_id IS NULL" branch placed first.
--   3. vw_three_way_match compared ONE invoice to the SUM of ALL goods
--      receipts for that PO without aggregating invoices to the same grain,
--      which is comparing apples to a multi-delivery total - mathematically
--      almost guaranteed to "fail". Fixed to aggregate both invoices and
--      GRNs to PO grain before comparing.
-- ============================================================================

SET search_path TO ap;

-- ----------------------------------------------------------------------------
-- vw_po_invoice_match — 2-way match (invoice vs PO), bug-fixed
-- ----------------------------------------------------------------------------
DROP VIEW IF EXISTS vw_po_invoice_match CASCADE;
CREATE VIEW vw_po_invoice_match AS
SELECT
    i.invoice_id,
    i.vendor_invoice_no,
    i.po_id,
    i.supplier_id        AS invoice_supplier,
    s.supplier_name,
    p.supplier_id         AS po_supplier,
    i.invoice_amount,
    p.po_amount,
    (i.invoice_amount - p.po_amount)  AS variance_amount,
    i.currency            AS invoice_currency,
    p.currency             AS po_currency,
    CASE
        WHEN p.po_id IS NULL THEN 'Missing PO'
        WHEN i.supplier_id <> p.supplier_id THEN 'Supplier Mismatch'
        WHEN i.currency <> p.currency THEN 'Currency Mismatch'
        WHEN i.invoice_amount > p.po_amount * 1.10 THEN 'Overbilling'
        WHEN i.invoice_amount <> p.po_amount THEN 'Amount Variance'
        ELSE 'Matched'
    END AS reconciliation_status
FROM supplier_invoices i
LEFT JOIN purchase_orders p ON i.po_id = p.po_id
LEFT JOIN suppliers s       ON i.supplier_id = s.supplier_id;
-- Note the CASE order: "p.po_id IS NULL" is checked FIRST, before any
-- comparison that would otherwise silently evaluate against a NULL.
--
-- IMPORTANT INTERPRETATION NOTE: because invoices in this dataset are
-- generated to bill against actual GOODS RECEIVED (realistic - you invoice
-- for what was delivered, which is often a partial shipment), invoice_amount
-- will almost never exactly equal po_amount. That means "Amount Variance"
-- will dominate this view's results by design - that's expected, and is
-- exactly why 3-way matching exists (see vw_three_way_match below). Do NOT
-- treat "Amount Variance" volume from THIS view as a supplier risk signal -
-- use vw_supplier_risk instead, which correctly sources from the full
-- multi-exception-type reconciliation logic, not this 2-way check alone.

-- ----------------------------------------------------------------------------
-- vw_supplier_invoices — unchanged, just here for completeness
-- ----------------------------------------------------------------------------
DROP VIEW IF EXISTS vw_supplier_invoices CASCADE;
CREATE VIEW vw_supplier_invoices AS
SELECT
    invoice_id, po_id, supplier_id, invoice_amount, vat_amount,
    currency, invoice_status, vendor_invoice_no, invoice_date
FROM supplier_invoices;

-- ----------------------------------------------------------------------------
-- vw_supplier_risk — CORRECTED to source from reconciliation_results
-- (the Python-computed, multi-exception-aware table), not from
-- vw_po_invoice_match.
--
-- Why this matters: vw_po_invoice_match is a pure 2-way check (invoice vs
-- PO amount). Because invoices are generated to track actual GOODS RECEIVED
-- (realistic - you bill for what was delivered), not the original PO amount,
-- a 2-way invoice-vs-PO comparison will show "Amount Variance" on almost
-- every row by design - that's expected and is *why* 3-way matching exists,
-- not a real supplier-specific risk signal. An earlier version of this view
-- used vw_po_invoice_match as its exception source, which made nearly every
-- supplier read as ~100% "risky" regardless of whether they had any actual
-- problems (missing PO, duplicate invoice, currency mismatch, overbilling,
-- or genuine 3-way match failure). Sourcing from reconciliation_results.
-- is_exception (the Python-computed flag covering all 7 real exception
-- types) fixes this.
-- ----------------------------------------------------------------------------
DROP VIEW IF EXISTS vw_supplier_risk CASCADE;
CREATE VIEW vw_supplier_risk AS
WITH supplier_totals AS (
    SELECT supplier_id, COUNT(*) AS total_invoices
    FROM supplier_invoices
    GROUP BY supplier_id
),
supplier_exceptions AS (
    SELECT
        supplier_id,
        COUNT(*) FILTER (WHERE is_exception) AS exception_count,
        ROUND(SUM(ABS(amount_variance)) FILTER (WHERE is_exception)::numeric, 2) AS total_variance
    FROM reconciliation_results
    GROUP BY supplier_id
)
SELECT
    t.supplier_id,
    s.supplier_name,
    s.country,
    s.risk_flag,
    t.total_invoices,
    COALESCE(e.exception_count, 0) AS exception_count,
    COALESCE(e.total_variance, 0)  AS total_variance,
    ROUND(COALESCE(e.exception_count, 0)::numeric / NULLIF(t.total_invoices, 0) * 100, 2) AS exception_rate_pct,
    CASE WHEN t.total_invoices >= 20 THEN TRUE ELSE FALSE END AS sufficient_volume
FROM supplier_totals t
LEFT JOIN supplier_exceptions e ON t.supplier_id = e.supplier_id
LEFT JOIN suppliers s           ON t.supplier_id = s.supplier_id;
-- exception_rate_pct is the metric to sort Supplier Risk by, not raw
-- exception_count - a supplier with 10,000 invoices and 75 exceptions
-- (0.75%) is far healthier than one with 200 invoices and 70 exceptions (35%),
-- even though ranking by raw count would treat them as equally risky.
--
-- sufficient_volume flags suppliers with fewer than 20 invoices. With a
-- small sample, a couple of random exceptions can produce a 100% exception
-- rate that looks alarming but is statistically meaningless - it reflects
-- sample size, not actual risk. Filter the Supplier Risk page's main
-- ranking to sufficient_volume = TRUE; low-volume suppliers can still be
-- shown in a separate "limited transaction history" list so the data
-- isn't silently hidden, just not allowed to dominate the headline ranking.

-- A convenience view pre-filtered for the dashboard's main ranking visual:
DROP VIEW IF EXISTS vw_supplier_risk_ranked CASCADE;
CREATE VIEW vw_supplier_risk_ranked AS
SELECT *
FROM vw_supplier_risk
WHERE sufficient_volume = TRUE
ORDER BY exception_rate_pct DESC;

-- ----------------------------------------------------------------------------
-- vw_ap_aging — unchanged logic, included for completeness
-- ----------------------------------------------------------------------------
DROP VIEW IF EXISTS vw_ap_aging CASCADE;
CREATE VIEW vw_ap_aging AS
SELECT
    invoice_id,
    supplier_id,
    invoice_amount,
    CURRENT_DATE - invoice_date AS days_outstanding,
    CASE
        WHEN CURRENT_DATE - invoice_date <= 30  THEN '0-30'
        WHEN CURRENT_DATE - invoice_date <= 60  THEN '31-60'
        WHEN CURRENT_DATE - invoice_date <= 90  THEN '61-90'
        WHEN CURRENT_DATE - invoice_date <= 120 THEN '91-120'
        ELSE '120+'
    END AS aging_bucket
FROM supplier_invoices;
-- NOTE: this ages EVERY invoice, including ones already paid. For a
-- meaningful "outstanding liability" aging report, see vw_ap_aging_open
-- below, which excludes invoices that already have a payment on file.

DROP VIEW IF EXISTS vw_ap_aging_open CASCADE;
CREATE VIEW vw_ap_aging_open AS
SELECT a.*
FROM vw_ap_aging a
WHERE NOT EXISTS (
    SELECT 1 FROM payments p WHERE p.invoice_id = a.invoice_id
);

-- ----------------------------------------------------------------------------
-- vw_duplicate_invoices — unchanged
-- ----------------------------------------------------------------------------
DROP VIEW IF EXISTS vw_duplicate_invoices CASCADE;
CREATE VIEW vw_duplicate_invoices AS
SELECT supplier_id, vendor_invoice_no, COUNT(*) AS duplicate_count, SUM(invoice_amount) AS total_amount
FROM supplier_invoices
GROUP BY supplier_id, vendor_invoice_no
HAVING COUNT(*) > 1;

-- ----------------------------------------------------------------------------
-- vw_duplicate_payments — new: the original schema had no SQL view for this,
-- only a Python-side check. Adding the SQL equivalent for parity.
-- ----------------------------------------------------------------------------
DROP VIEW IF EXISTS vw_duplicate_payments CASCADE;
CREATE VIEW vw_duplicate_payments AS
SELECT invoice_id, payment_amount, COUNT(*) AS payment_count, SUM(payment_amount) AS total_paid
FROM payments
GROUP BY invoice_id, payment_amount
HAVING COUNT(*) > 1;

-- ----------------------------------------------------------------------------
-- vw_three_way_match — bug-fixed: aggregates invoices AND goods receipts to
-- PO grain BEFORE comparing, instead of comparing one invoice to the sum of
-- all GRNs for that PO (the original bug that produced a 99.99% fail rate)
-- ----------------------------------------------------------------------------
DROP VIEW IF EXISTS vw_three_way_match CASCADE;
CREATE VIEW vw_three_way_match AS
WITH grn_totals AS (
    SELECT po_id, SUM(received_amount) AS total_received, COUNT(*) AS grn_count
    FROM goods_receipts
    GROUP BY po_id
),
invoice_totals AS (
    SELECT po_id, SUM(invoice_amount) AS total_invoiced, COUNT(*) AS invoice_count
    FROM supplier_invoices
    WHERE po_id IS NOT NULL
    GROUP BY po_id
)
SELECT
    p.po_id,
    p.po_amount,
    g.total_received,
    i.total_invoiced,
    ROUND(ABS(COALESCE(i.total_invoiced, 0) - COALESCE(g.total_received, 0))::numeric, 2) AS variance_amount,
    CASE
        WHEN i.invoice_count IS NULL THEN 'Not Yet Invoiced'
        WHEN g.grn_count IS NULL THEN 'Missing GRN'
        WHEN ABS(i.total_invoiced - g.total_received) > (g.total_received * 0.05) THEN '3-Way Match Failure'
        ELSE 'Matched'
    END AS match_status
FROM purchase_orders p
LEFT JOIN grn_totals g     ON p.po_id = g.po_id
LEFT JOIN invoice_totals i ON p.po_id = i.po_id;