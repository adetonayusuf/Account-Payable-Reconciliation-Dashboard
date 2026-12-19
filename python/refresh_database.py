"""Drops a stale view so the schema scripts can recreate it. Reads credentials from environment variables."""
import os
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL

url = URL.create(
    "postgresql+psycopg2",
    username=os.environ.get("PGUSER", "postgres"),
    password=os.environ["PGPASSWORD"],
    host=os.environ.get("PGHOST", "localhost"),
    port=int(os.environ.get("PGPORT", "5432")),
    database=os.environ.get("PGDATABASE", "ap_reconciliation"),
)
engine = create_engine(url)

with engine.begin() as conn:
    conn.execute(text("DROP VIEW IF EXISTS vw_po_invoice_match CASCADE;"))
    print("vw_po_invoice_match dropped successfully")
