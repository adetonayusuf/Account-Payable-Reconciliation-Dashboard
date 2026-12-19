import pandas as pd
import numpy as np
import os

# =====================================================
# CONFIGURATION
# =====================================================

INPUT_FOLDER = "data"
OUTPUT_FOLDER = "outputs"

os.makedirs(OUTPUT_FOLDER, exist_ok=True)

print("=" * 60)
print("ACCOUNTS PAYABLE RECONCILIATION")
print("=" * 60)

# =====================================================
# LOAD DATA
# =====================================================

print("Loading datasets...")

po = pd.read_csv(
    f"{INPUT_FOLDER}/purchase_orders.csv",
    parse_dates=["po_date"]
)

grn = pd.read_csv(
    f"{INPUT_FOLDER}/goods_receipts.csv",
    parse_dates=["receipt_date"]
)

invoice = pd.read_csv(
    f"{INPUT_FOLDER}/supplier_invoices.csv",
    parse_dates=["invoice_date"]
)

payments = pd.read_csv(
    f"{INPUT_FOLDER}/payments.csv",
    parse_dates=["payment_date"]
)

print(f"PO Records       : {len(po):,}")
print(f"GRN Records      : {len(grn):,}")
print(f"Invoice Records  : {len(invoice):,}")
print(f"Payment Records  : {len(payments):,}")

# =====================================================
# CREATE PO MASTER
# =====================================================

po_master = po[
    [
        "po_id",
        "supplier_id",
        "currency",
        "po_amount",
        "status"
    ]
].copy()

po_master.rename(
    columns={
        "supplier_id": "po_supplier_id",
        "currency": "po_currency",
        "po_amount": "po_amount_master",
        "status": "po_status"
    },
    inplace=True
)

# =====================================================
# INVOICE RECONCILIATION
# =====================================================

print("\nReconciling invoices against PO...")

recon = invoice.merge(
    po_master,
    on="po_id",
    how="left"
)

# =====================================================
# PO EXISTENCE
# =====================================================

recon["po_exists"] = np.where(
    recon["po_amount_master"].isna(),
    "Missing PO",
    "PO Found"
)

# =====================================================
# SUPPLIER MATCH
# =====================================================

recon["supplier_match"] = np.where(
    recon["supplier_id"] ==
    recon["po_supplier_id"],
    "Match",
    "Mismatch"
)

# =====================================================
# CURRENCY MATCH
# =====================================================

recon["currency_match"] = np.where(
    recon["currency"] ==
    recon["po_currency"],
    "Match",
    "Mismatch"
)

# =====================================================
# AMOUNT VARIANCE
# =====================================================

recon["amount_variance"] = (
    recon["invoice_amount"] -
    recon["po_amount_master"]
)

recon["variance_pct"] = np.where(
    recon["po_amount_master"] > 0,
    (
        recon["amount_variance"]
        /
        recon["po_amount_master"]
    ) * 100,
    np.nan
)

recon["amount_status"] = np.where(
    abs(recon["variance_pct"]) <= 5,
    "Within Tolerance",
    "Outside Tolerance"
)

# =====================================================
# GRN AGGREGATION
# =====================================================

print("Running 3-Way Match...")

grn_summary = (
    grn.groupby("po_id", as_index=False)
    .agg(
        total_received_amount=(
            "received_amount",
            "sum"
        ),
        grn_count=(
            "grn_id",
            "count"
        )
    )
)

recon = recon.merge(
    grn_summary,
    on="po_id",
    how="left"
)

recon["grn_exists"] = np.where(
    recon["grn_count"].isna(),
    "Missing GRN",
    "GRN Found"
)

recon["invoice_vs_grn_variance"] = (
    recon["invoice_amount"] -
    recon["total_received_amount"]
)

recon["three_way_match"] = np.where(
    abs(recon["invoice_vs_grn_variance"]) <= 100,
    "Pass",
    "Fail"
)

# =====================================================
# DUPLICATE INVOICE DETECTION
# =====================================================

print("Detecting duplicate invoices...")

duplicates = recon[
    recon.duplicated(
        subset=[
            "supplier_id",
            "vendor_invoice_no",
            "invoice_amount"
        ],
        keep=False
    )
].copy()

duplicates["exception_type"] = "Duplicate Invoice"

# =====================================================
# MISSING PO
# =====================================================

missing_po = recon[
    recon["po_exists"] == "Missing PO"
].copy()

missing_po["exception_type"] = "Missing PO"

# =====================================================
# SUPPLIER MISMATCH
# =====================================================

supplier_mismatch = recon[
    recon["supplier_match"] == "Mismatch"
].copy()

supplier_mismatch["exception_type"] = "Supplier Mismatch"

# =====================================================
# CURRENCY MISMATCH
# =====================================================

currency_mismatch = recon[
    recon["currency_match"] == "Mismatch"
].copy()

currency_mismatch["exception_type"] = "Currency Mismatch"

# =====================================================
# OVERBILLING
# =====================================================

overbilling = recon[
    recon["invoice_amount"] >
    (recon["po_amount_master"] * 1.10)
].copy()

overbilling["exception_type"] = "Overbilling"

# =====================================================
# MISSING GRN
# =====================================================

missing_grn = recon[
    recon["grn_exists"] == "Missing GRN"
].copy()

missing_grn["exception_type"] = "Missing GRN"

# =====================================================
# FAILED 3-WAY MATCH
# =====================================================

failed_3way = recon[
    recon["three_way_match"] == "Fail"
].copy()

failed_3way["exception_type"] = "3-Way Match Failure"

# =====================================================
# DUPLICATE PAYMENTS
# =====================================================

duplicate_payments = payments[
    payments.duplicated(
        subset=[
            "invoice_id",
            "payment_amount"
        ],
        keep=False
    )
].copy()

# =====================================================
# COMBINE EXCEPTIONS
# =====================================================

exceptions = pd.concat(
    [
        duplicates,
        missing_po,
        supplier_mismatch,
        currency_mismatch,
        overbilling,
        missing_grn,
        failed_3way
    ],
    ignore_index=True
)

# =====================================================
# KPI SUMMARY
# =====================================================

summary = pd.DataFrame({
    "Metric": [
        "Total Invoices",
        "Total Exceptions",
        "Missing PO",
        "Duplicate Invoices",
        "Supplier Mismatch",
        "Currency Mismatch",
        "Overbilling",
        "Missing GRN",
        "3-Way Match Failure",
        "Duplicate Payments"
    ],
    "Value": [
        len(recon),
        len(exceptions),
        len(missing_po),
        len(duplicates),
        len(supplier_mismatch),
        len(currency_mismatch),
        len(overbilling),
        len(missing_grn),
        len(failed_3way),
        len(duplicate_payments)
    ]
})

# =====================================================
# SAVE FILES
# =====================================================

print("Saving outputs...")

recon.to_csv(
    f"{OUTPUT_FOLDER}/reconciliation_results.csv",
    index=False
)

exceptions.to_csv(
    f"{OUTPUT_FOLDER}/exceptions_report.csv",
    index=False
)

duplicates.to_csv(
    f"{OUTPUT_FOLDER}/duplicate_invoices.csv",
    index=False
)

duplicate_payments.to_csv(
    f"{OUTPUT_FOLDER}/duplicate_payments.csv",
    index=False
)

summary.to_csv(
    f"{OUTPUT_FOLDER}/kpi_summary.csv",
    index=False
)

# =====================================================
# CONSOLE REPORT
# =====================================================

print("\n")
print("=" * 60)
print("RECONCILIATION SUMMARY")
print("=" * 60)

for _, row in summary.iterrows():
    print(f"{row['Metric']:<25} : {row['Value']:,}")

print("\nOutput Files Created:")
print("- reconciliation_results.csv")
print("- exceptions_report.csv")
print("- duplicate_invoices.csv")
print("- duplicate_payments.csv")
print("- kpi_summary.csv")

print("\nCompleted Successfully")