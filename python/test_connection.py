"""Quick check that Python can reach PostgreSQL. Reads credentials from environment variables."""
import os
from sqlalchemy import create_engine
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

with engine.connect() as conn:
    print("Connected successfully!")
