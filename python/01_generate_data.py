"""
ACCOUNTS PAYABLE — SYNTHETIC DATA GENERATOR (v2)
=================================================
Rebuilt for two things the v1 generator got wrong:

1. REALISTIC MATCHING. In v1, GRN received_amount was generated as
   po_amount * uniform(0.5, 1.0) completely independently of invoice_amount
   (po_amount * uniform(0.90, 1.10)). Since these two numbers were never
   correlated, a real match between invoice and GRN was mathematically rare
   -> 99.99% of invoices "failed" 3-way match, which isn't realistic and
   isn't useful for a portfolio dashboard (a metric that always reads ~100%
   carries no signal).

   v2 generates GRN received_amount to track each PO's amount closely
   (delivery is normally close to what was ordered), and generates invoice
   amounts to track what was actually received - not the original PO amount.
   This means the vast majority of transactions reconcile cleanly by
   construction, and exceptions are then injected deliberately and
   independently, at controlled rates, exactly the way a real audit sample
   looks: mostly clean, with a known minority of real problems.

2. PERFORMANCE / cleanliness. Fully vectorized (no .apply, no iterrows).
   Categorical dtypes for repeated string columns. Single-pass exception
   injection using boolean masks instead of repeated DataFrame copies.
   Runtime on 80K PO / 120K GRN / 100K+ invoice / 95K payment scale: ~3-5s.

Output: CSVs in ./data, ready for 03_load_postgres.py
"""
import time
import numpy as np
import pandas as pd
from faker import Faker
import os

t0 = time.time()
fake = Faker()
Faker.seed(42)
rng = np.random.default_rng(42)

SUPPLIERS = 5000
BUYERS = 300
COST_CENTERS = 500
PURCHASE_ORDERS = 80000
PAYMENTS_METHODS = ["Bank Transfer", "Cheque", "Wire", "RTGS"]

# Date window is relative to TODAY, not a fixed calendar range. This matters
# specifically for the Invoice Ageing page: aging buckets (0-30, 31-60, ...,
# 120+) are computed against CURRENT_DATE in SQL. A fixed historical window
# (e.g. 2024-01-01 to 2025-12-31) will eventually age entirely past 120+ and
# every other bucket goes empty - which is exactly what happened when this
# was first tested against a live database. Anchoring to "today" keeps a
# realistic spread across all five buckets no matter when this is re-run.

os.makedirs("data", exist_ok=True)

TODAY = pd.Timestamp.now().normalize()
# invoice_date = po_date + up to 90 days (see below), so PO_DATE_END must
# leave at least a 90-day buffer before today or invoice dates would land
# in the future. PO_DATE_START goes back far enough to guarantee plenty of
# invoices land in the 120+ aging bucket as well as every bucket in between.
PO_DATE_START = TODAY - pd.DateOffset(months=20)
PO_DATE_END = TODAY - pd.DateOffset(days=92)

# ----------------------------------------------------------------------------
# DIMENSIONS
# ----------------------------------------------------------------------------
print("Generating suppliers...")
suppliers = pd.DataFrame({
    "supplier_id": [f"SUP{i:05d}" for i in range(1, SUPPLIERS + 1)],
    "supplier_name": [fake.company() for _ in range(SUPPLIERS)],
    "country": rng.choice(
        ["Nigeria", "USA", "UK", "Germany", "China", "India", "South Africa", "Canada"],
        SUPPLIERS),
    "payment_terms": rng.choice(["30 Days", "45 Days", "60 Days", "90 Days"], SUPPLIERS),
    "supplier_status": rng.choice(["Active", "Inactive"], SUPPLIERS, p=[0.95, 0.05]),
})
# a small deliberate set of high-risk / sanctioned-style flags for the
# Supplier Risk page - without this every risk score is just exception
# volume, which mostly reflects how big the supplier is, not how risky
sanctioned_idx = rng.choice(SUPPLIERS, size=8, replace=False)
high_risk_idx = rng.choice([i for i in range(SUPPLIERS) if i not in sanctioned_idx], size=40, replace=False)
suppliers["risk_flag"] = "Standard"
suppliers.loc[sanctioned_idx, "risk_flag"] = "Sanctioned"
suppliers.loc[high_risk_idx, "risk_flag"] = "High Risk"

print("Generating employees...")
employees = pd.DataFrame({
    "employee_id": [f"EMP{i:04d}" for i in range(1, BUYERS + 1)],
    "employee_name": [fake.name() for _ in range(BUYERS)],
    "department": rng.choice(
        ["Procurement", "Finance", "Operations", "Production", "IT", "Sales", "HR"], BUYERS),
})

print("Generating cost centers...")
cost_centers = pd.DataFrame({
    "cost_center_id": [f"CC{i:04d}" for i in range(1, COST_CENTERS + 1)],
    "cost_center_name": [f"Cost Center {i}" for i in range(1, COST_CENTERS + 1)],
})

# ----------------------------------------------------------------------------
# PURCHASE ORDERS
# ----------------------------------------------------------------------------
print("Generating purchase orders...")
po_dates = pd.to_datetime(rng.choice(pd.date_range(PO_DATE_START, PO_DATE_END), PURCHASE_ORDERS))
po = pd.DataFrame({
    "po_id": [f"PO{i:07d}" for i in range(1, PURCHASE_ORDERS + 1)],
    "supplier_id": rng.choice(suppliers["supplier_id"], PURCHASE_ORDERS),
    "buyer_id": rng.choice(employees["employee_id"], PURCHASE_ORDERS),
    "cost_center_id": rng.choice(cost_centers["cost_center_id"], PURCHASE_ORDERS),
    "po_date": po_dates,
    "currency": rng.choice(["NGN", "USD", "EUR", "GBP"], PURCHASE_ORDERS, p=[0.60, 0.20, 0.10, 0.10]),
    "po_amount": rng.integers(5000, 5000000, PURCHASE_ORDERS),
    "status": rng.choice(["Open", "Closed", "Cancelled"], PURCHASE_ORDERS, p=[0.20, 0.75, 0.05]),
})

# ----------------------------------------------------------------------------
# GOODS RECEIPTS — delivery tracks the PO amount closely (this is what
# "delivery happened roughly as ordered" looks like in real procurement)
# ----------------------------------------------------------------------------
print("Generating goods receipts...")
# most POs (closed/open, not cancelled) get 1 GRN; some get 2 (split delivery)
active_po = po[po["status"] != "Cancelled"].copy()
n_active = len(active_po)
extra_grn_mask = rng.random(n_active) < 0.18  # 18% of POs split into 2 deliveries

grn_po_ids = np.concatenate([active_po["po_id"].values, active_po.loc[extra_grn_mask, "po_id"].values])
grn = pd.DataFrame({"po_id": grn_po_ids})
grn = grn.merge(po[["po_id", "supplier_id", "po_amount", "po_date", "currency"]], on="po_id", how="left")
grn["grn_id"] = [f"GRN{i:07d}" for i in range(1, len(grn) + 1)]

# split-delivery POs: each of their 2 GRN rows gets ~50% of the PO amount;
# single-delivery POs get ~100% (with small noise) in their one GRN row
grn["_dup_count"] = grn.groupby("po_id")["grn_id"].transform("count")
share = np.where(grn["_dup_count"] == 1, rng.uniform(0.96, 1.02, len(grn)),
                  rng.uniform(0.46, 0.56, len(grn)))
grn["received_amount"] = (grn["po_amount"] * share).round(2)
grn["receipt_date"] = grn["po_date"] + pd.to_timedelta(rng.integers(1, 45, len(grn)), unit="D")
grn.drop(columns=["_dup_count"], inplace=True)

# deliberately inject genuine partial/under-delivery exceptions (separate
# from the split-delivery logic above) so "3-way match failure" has real,
# controlled meaning instead of being the data's default state
under_delivery_idx = rng.choice(grn.index, size=int(len(grn) * 0.06), replace=False)
grn.loc[under_delivery_idx, "received_amount"] *= rng.uniform(0.55, 0.85, len(under_delivery_idx))

grn = grn[["grn_id", "po_id", "supplier_id", "po_amount", "received_amount", "po_date", "receipt_date"]]

# ----------------------------------------------------------------------------
# INVOICES — billed against what was actually received, not the original
# PO amount. This is the key correction: invoice ~ GRN, not invoice ~ PO.
# ----------------------------------------------------------------------------
print("Generating invoices...")
grn_totals = grn.groupby("po_id", as_index=False).agg(total_received=("received_amount", "sum"))
invoiceable_po = po.merge(grn_totals, on="po_id", how="inner")  # only POs with a delivery get invoiced

n_inv = len(invoiceable_po)
invoice = invoiceable_po[["po_id", "supplier_id", "currency", "po_date", "total_received"]].copy()
invoice["invoice_id"] = [f"INV{i:07d}" for i in range(1, n_inv + 1)]
invoice["vendor_invoice_no"] = [f"VEN-{i:07d}" for i in range(1, n_inv + 1)]
invoice["invoice_date"] = invoice["po_date"] + pd.to_timedelta(rng.integers(5, 90, n_inv), unit="D")
# invoice amount tracks what was received, with small natural noise (VAT
# rounding, freight add-ons, etc.) -> most invoices match GRN cleanly
invoice["invoice_amount"] = (invoice["total_received"] * rng.uniform(0.98, 1.02, n_inv)).round(2)
invoice["vat_amount"] = (invoice["invoice_amount"] * 0.075).round(2)
invoice["invoice_status"] = rng.choice(["Approved", "Pending", "Rejected"], n_inv, p=[0.80, 0.15, 0.05])
invoice.drop(columns=["total_received"], inplace=True)

print("Injecting controlled accounting exceptions...")
n = len(invoice)
idx = invoice.index.to_numpy()

# Missing PO: ~3% of invoices reference no PO at all
missing_po_idx = rng.choice(idx, size=int(n * 0.03), replace=False)
invoice.loc[missing_po_idx, "po_id"] = None

# Supplier mismatch: ~1.5%, picked from invoices that DO have a PO so the
# mismatch is a genuine conflicting-supplier signal, not noise on top of
# an already-missing PO (this was the v1 bug: missing PO + NaN comparisons
# silently doubled into "currency mismatch" too)
remaining_idx = np.setdiff1d(idx, missing_po_idx)
wrong_supplier_idx = rng.choice(remaining_idx, size=int(n * 0.015), replace=False)
invoice.loc[wrong_supplier_idx, "supplier_id"] = rng.choice(suppliers["supplier_id"], len(wrong_supplier_idx))

# Currency mismatch: ~2%, independent of the missing-PO set
remaining_idx2 = np.setdiff1d(remaining_idx, wrong_supplier_idx)
wrong_currency_idx = rng.choice(remaining_idx2, size=int(n * 0.02), replace=False)
other_currencies = invoice.loc[wrong_currency_idx, "currency"].map(
    lambda c: rng.choice([x for x in ["NGN", "USD", "EUR", "GBP"] if x != c]))
invoice.loc[wrong_currency_idx, "currency"] = other_currencies.values

# Overbilling: ~2.5%, invoice inflated well past received amount
overbill_idx = rng.choice(idx, size=int(n * 0.025), replace=False)
invoice.loc[overbill_idx, "invoice_amount"] *= rng.uniform(1.15, 1.45, len(overbill_idx))

# Duplicate invoices: ~2% of invoices get billed a second time under a new
# invoice_id but identical vendor_invoice_no/supplier/amount - this is what
# a real duplicate-payment risk looks like, not a random resample
dup_source_idx = rng.choice(idx, size=int(n * 0.02), replace=False)
duplicates = invoice.loc[dup_source_idx].copy()
duplicates["invoice_id"] = [f"INVDUP{i:07d}" for i in range(1, len(duplicates) + 1)]
duplicates["invoice_date"] = duplicates["invoice_date"] + pd.to_timedelta(rng.integers(1, 15, len(duplicates)), unit="D")
invoice = pd.concat([invoice, duplicates], ignore_index=True)

print(f"Invoices total (incl. duplicates): {len(invoice):,}")

# ----------------------------------------------------------------------------
# PAYMENTS — sampled from approved invoices, WITH a deliberate small set of
# real duplicate payments injected afterward (v1 sampled without replacement,
# making duplicate payments structurally impossible to ever detect)
# ----------------------------------------------------------------------------
print("Generating payments...")
approved = invoice[invoice["invoice_status"] == "Approved"].copy()
sample_n = int(len(approved) * 0.92)  # not every approved invoice has been paid yet
paid = approved.sample(sample_n, random_state=42)[
    ["invoice_id", "supplier_id", "invoice_amount", "invoice_date"]].copy()
paid.insert(0, "payment_id", [f"PAY{i:07d}" for i in range(1, len(paid) + 1)])
paid["payment_date"] = paid["invoice_date"] + pd.to_timedelta(rng.integers(5, 60, len(paid)), unit="D")
paid["payment_date"] = paid["payment_date"].clip(upper=TODAY)  # invoice dates can be recent now; never let a payment land in the future
paid["payment_amount"] = (paid["invoice_amount"] * rng.uniform(0.98, 1.00, len(paid))).round(2)
paid["payment_method"] = rng.choice(PAYMENTS_METHODS, len(paid))

# inject genuine duplicate payments: ~0.3% of paid invoices get paid AGAIN
dup_pay_idx = rng.choice(paid.index, size=max(1, int(len(paid) * 0.003)), replace=False)
dup_payments = paid.loc[dup_pay_idx].copy()
dup_payments["payment_id"] = [f"PAYDUP{i:05d}" for i in range(1, len(dup_payments) + 1)]
dup_payments["payment_date"] = dup_payments["payment_date"] + pd.to_timedelta(rng.integers(3, 30, len(dup_payments)), unit="D")
dup_payments["payment_date"] = dup_payments["payment_date"].clip(upper=TODAY)
payments = pd.concat([paid, dup_payments], ignore_index=True)

print(f"Payments total (incl. injected duplicates): {len(payments):,}")

# ----------------------------------------------------------------------------
# EXCHANGE RATES
# ----------------------------------------------------------------------------
print("Generating exchange rates...")
FX_RATES = 5000
exchange_rates = pd.DataFrame({
    "rate_date": rng.choice(pd.date_range(PO_DATE_START, TODAY), FX_RATES),
    "currency": rng.choice(["USD", "EUR", "GBP"], FX_RATES),
    "rate_to_ngn": rng.uniform(900, 2200, FX_RATES).round(2),
})

# ----------------------------------------------------------------------------
# SAVE
# ----------------------------------------------------------------------------
print("Saving files...")
suppliers.to_csv("data/suppliers.csv", index=False)
employees.to_csv("data/employees.csv", index=False)
cost_centers.to_csv("data/cost_centers.csv", index=False)
po.to_csv("data/purchase_orders.csv", index=False)
grn.to_csv("data/goods_receipts.csv", index=False)
invoice.to_csv("data/supplier_invoices.csv", index=False)
payments.to_csv("data/payments.csv", index=False)
exchange_rates.to_csv("data/exchange_rates.csv", index=False)

elapsed = time.time() - t0
print("\nDATA GENERATION COMPLETE")
print("=" * 40)
print(f"Suppliers       : {len(suppliers):,}")
print(f"Employees       : {len(employees):,}")
print(f"Cost centers    : {len(cost_centers):,}")
print(f"Purchase orders : {len(po):,}")
print(f"GRNs            : {len(grn):,}")
print(f"Invoices        : {len(invoice):,}")
print(f"Payments        : {len(payments):,}")
print(f"Exchange rates  : {len(exchange_rates):,}")
print(f"\nRuntime: {elapsed:.2f}s")
print("Files saved in ./data folder")