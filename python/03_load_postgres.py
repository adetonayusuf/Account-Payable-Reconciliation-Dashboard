"""
LOAD CSV OUTPUTS INTO POSTGRESQL (v2)
========================================
Uses psycopg2's COPY protocol (via copy_expert) instead of row-by-row
INSERT or even executemany() - COPY is roughly 10-50x faster for bulk
loads of this size, because it streams data directly into the table's
storage rather than parsing and planning one INSERT statement per row.

At this dataset's scale (80K-120K rows per table), the practical
difference is: COPY loads everything in a few seconds; row-by-row INSERT
can take several minutes and puts much heavier load on the WAL.

Run order:
  1. psql -f 00_schema.sql           (creates tables + indexes, run once)
  2. python3 01_generate_data.py     (writes ./data/*.csv)
  3. python3 02_reconcile.py         (writes ./outputs/*.csv)
  4. python3 03_load_postgres.py     (this script - loads everything)
  5. (optional) psql -f 04_optional_sql_views.sql

Connection settings are read from environment variables so credentials
never need to be hardcoded into the script:
  PGHOST, PGPORT, PGDATABASE, PGUSER, PGPASSWORD

Example before running:
  export PGHOST=localhost
  export PGPORT=5432
  export PGDATABASE=ap_reconciliation
  export PGUSER=postgres
  export PGPASSWORD=yourpassword
"""
import io
import os
import time
import pandas as pd
import psycopg2

PG_CONFIG = {
    "host": os.environ.get("PGHOST", "localhost"),
    "port": os.environ.get("PGPORT", "5432"),
    "dbname": os.environ.get("PGDATABASE", "ap_reconciliation"),
    "user": os.environ.get("PGUSER", "postgres"),
    "password": os.environ.get("PGPASSWORD"),
}

# (csv_path, table_name, ordered column list matching the table DDL)
LOAD_PLAN = [
    ("data/suppliers.csv", "suppliers",
     ["supplier_id", "supplier_name", "country", "payment_terms", "supplier_status", "risk_flag"]),
    ("data/employees.csv", "employees",
     ["employee_id", "employee_name", "department"]),
    ("data/cost_centers.csv", "cost_centers",
     ["cost_center_id", "cost_center_name"]),
    ("data/exchange_rates.csv", "exchange_rates",
     ["rate_date", "currency", "rate_to_ngn"]),
    ("data/purchase_orders.csv", "purchase_orders",
     ["po_id", "supplier_id", "buyer_id", "cost_center_id", "po_date", "currency", "po_amount", "status"]),
    ("data/goods_receipts.csv", "goods_receipts",
     ["grn_id", "po_id", "supplier_id", "po_amount", "received_amount", "po_date", "receipt_date"]),
    ("data/supplier_invoices.csv", "supplier_invoices",
     ["invoice_id", "vendor_invoice_no", "po_id", "supplier_id", "currency", "invoice_date",
      "invoice_amount", "vat_amount", "invoice_status"]),
    ("data/payments.csv", "payments",
     ["payment_id", "invoice_id", "supplier_id", "invoice_amount", "invoice_date",
      "payment_date", "payment_amount", "payment_method"]),
    ("outputs/reconciliation_results.csv", "reconciliation_results",
     ["invoice_id", "vendor_invoice_no", "po_id", "supplier_id", "currency", "invoice_date",
      "invoice_amount", "vat_amount", "invoice_status", "po_supplier_id", "po_currency",
      "po_amount_master", "po_status", "po_exists", "supplier_match", "currency_match",
      "amount_variance", "variance_pct", "amount_status", "three_way_match_status",
      "invoice_vs_grn_variance_pct", "is_exception"]),
    ("outputs/exceptions_report.csv", "exceptions_report",
     ["invoice_id", "vendor_invoice_no", "po_id", "supplier_id", "invoice_amount",
      "invoice_date", "exception_type"]),
    ("outputs/duplicate_invoices.csv", "duplicate_invoices",
     ["invoice_id", "vendor_invoice_no", "supplier_id", "invoice_amount", "invoice_date", "exception_type"]),
    ("outputs/duplicate_payments.csv", "duplicate_payments",
     ["payment_id", "invoice_id", "supplier_id", "invoice_amount", "invoice_date",
      "payment_date", "payment_amount", "payment_method"]),
    ("outputs/three_way_match.csv", "three_way_match",
     ["po_id", "po_amount", "status", "total_received_amount", "grn_count",
      "total_invoiced_amount", "invoice_count", "grn_exists", "invoice_vs_grn_variance",
      "invoice_vs_grn_variance_pct", "three_way_match_status"]),
    ("outputs/kpi_summary.csv", "kpi_summary", ["metric", "value"]),
]


def load_table(conn, csv_path, table_name, columns):
    df = pd.read_csv(csv_path)
    # reindex defensively in case the CSV's column order or naming drifts
    # slightly from the DDL (e.g. kpi_summary.csv has "Metric"/"Value" with
    # capital letters from the pandas script, table columns are lowercase)
    df.columns = [c.strip().lower() for c in df.columns]
    missing = [c for c in columns if c not in df.columns]
    if missing:
        raise ValueError(f"{csv_path}: missing expected columns {missing}")
    df = df[columns]

    buf = io.StringIO()
    df.to_csv(buf, index=False, header=False, na_rep="")
    buf.seek(0)

    col_list = ", ".join(columns)
    with conn.cursor() as cur:
        cur.copy_expert(
            f"COPY ap.{table_name} ({col_list}) FROM STDIN WITH (FORMAT csv, NULL '')",
            buf,
        )
    conn.commit()
    return len(df)


def main():
    t0 = time.time()
    print("Connecting to Postgres...")
    conn = psycopg2.connect(**PG_CONFIG)
    print(f"Connected to {PG_CONFIG['dbname']}@{PG_CONFIG['host']}:{PG_CONFIG['port']}")

    total_rows = 0
    for csv_path, table_name, columns in LOAD_PLAN:
        t_table = time.time()
        n = load_table(conn, csv_path, table_name, columns)
        total_rows += n
        print(f"  Loaded {n:>8,} rows -> ap.{table_name:<28} ({time.time() - t_table:.2f}s)")

    conn.close()
    elapsed = time.time() - t0
    print(f"\nTotal rows loaded: {total_rows:,}")
    print(f"Total time: {elapsed:.2f}s")
    print("\nDone. Connect Power BI to this database via:")
    print("  Get Data > Database > PostgreSQL database")
    print(f"  Server: {PG_CONFIG['host']}:{PG_CONFIG['port']}   Database: {PG_CONFIG['dbname']}")
    print("  Schema: ap")
    print("\nRecommended: use Import mode, not DirectQuery, unless your Postgres")
    print("instance is on the same network as your Power BI gateway - at this")
    print("row count, Import + scheduled refresh will feel far more responsive")
    print("than DirectQuery round-tripping every slicer click to the database.")


if __name__ == "__main__":
    main()