"""Load the Walmart CSVs (walmart_dataset/data/*.csv) into Postgres.
 
Two modes
---------
1) Default  : tables are auto-created from the CSV headers (works with no DDL at all).
2) --use-ddl: first runs the instructor's SQL files from walmart_dataset/ddl/*.sql
              (proper types / keys), then loads the CSVs into those tables.
 
Usage
-----
    python scripts/load_data.py
    python scripts/load_data.py --use-ddl
    python scripts/load_data.py --dayfirst      # dates like 05-02-2010 mean 5 Feb 2010 (auto mode only)
"""
import argparse
import re
import sys
from pathlib import Path
 
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
 
import pandas as pd
from sqlalchemy import create_engine, inspect, text
 
import config
 
# Parents before children, so foreign keys from the DDL don't fail.
LOAD_ORDER = ["stores", "customers", "employees", "products", "orders", "order_items"]
 
 
def clean(name: str) -> str:
    name = re.sub(r"[^0-9a-zA-Z]+", "_", str(name).strip()).strip("_").lower()
    return f"c_{name}" if name[:1].isdigit() else name
 
 
def convert_dates(df: pd.DataFrame, dayfirst: bool) -> pd.DataFrame:
    """Auto mode only: turn text columns whose name contains 'date' into timestamps."""
    for col in df.columns:
        if "date" in col and pd.api.types.is_string_dtype(df[col]):
            parsed = pd.to_datetime(df[col], errors="coerce", dayfirst=dayfirst, format="mixed")
            if parsed.notna().mean() > 0.9:
                df[col] = parsed
    return df
 
 
def sort_files(files: list[Path]) -> list[Path]:
    def key(p: Path):
        t = clean(p.stem)
        return (LOAD_ORDER.index(t), t) if t in LOAD_ORDER else (len(LOAD_ORDER), t)
    return sorted(files, key=key)
 
 
def run_ddl(engine, schema: str) -> None:
    sql_files = sorted(config.DDL_DIR.rglob("*.sql"))
    if not sql_files:
        sys.exit(f"--use-ddl given but no .sql files found in {config.DDL_DIR}")
    with engine.begin() as conn:
        conn.execute(text(f'SET search_path TO "{schema}", public'))
        for f in sql_files:
            print(f"Running DDL: {f.name}")
            # exec_driver_sql avoids SQLAlchemy treating ':' in the SQL as bind params
            conn.exec_driver_sql(f.read_text(encoding="utf-8").replace("%", "%%"))
 
 
def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--use-ddl", action="store_true", help="create tables from walmart_dataset/ddl/*.sql")
    ap.add_argument("--dayfirst", action="store_true", help="parse dates as DD-MM-YYYY (auto mode)")
    args = ap.parse_args()
 
    csv_files = sort_files(list(config.DATA_DIR.rglob("*.csv")))
    if not csv_files:
        sys.exit(f"No CSV files found under {config.DATA_DIR}")
    print(f"Found {len(csv_files)} CSV files: {[p.name for p in csv_files]}")
 
    engine = create_engine(config.db_url())
    schema = config.POSTGRES_SCHEMA
 
    with engine.begin() as conn:
        if args.use_ddl:  # clean slate so the DDL can be re-run safely
            print(f"Recreating schema '{schema}' (drops existing tables in it)")
            conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        conn.execute(text(f'CREATE SCHEMA IF NOT EXISTS "{schema}"'))
 
    if args.use_ddl:
        run_ddl(engine, schema)
        existing = set(inspect(engine).get_table_names(schema=schema))
        missing = [clean(p.stem) for p in csv_files if clean(p.stem) not in existing]
        if missing:
            sys.exit(
                f"DDL ran, but tables {missing} are not in schema '{schema}'. "
                f"If the DDL creates its own schema, set POSTGRES_SCHEMA in .env to that name."
            )
 
    for path in csv_files:
        table = clean(path.stem)
        df = pd.read_csv(path)
        df.columns = [clean(c) for c in df.columns]
        if not args.use_ddl:
            df = convert_dates(df, args.dayfirst)
 
        df.to_sql(
            table, engine, schema=schema,
            if_exists="append" if args.use_ddl else "replace",
            index=False, chunksize=5000, method="multi",
        )
 
        # updated_at lets Airflow do incremental loads (WHERE updated_at > last_run)
        with engine.begin() as conn:
            conn.execute(text(
                f'ALTER TABLE "{schema}"."{table}" '
                f"ADD COLUMN IF NOT EXISTS updated_at TIMESTAMP DEFAULT now()"
            ))
        print(f"Loaded {len(df):>9,} rows -> {schema}.{table}")
 
    print("Done.")
 
 
if __name__ == "__main__":
    main()
 