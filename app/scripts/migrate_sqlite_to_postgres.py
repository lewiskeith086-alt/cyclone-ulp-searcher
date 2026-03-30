import sqlite3
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session
import argparse


def fetch_sqlite_rows(sqlite_path, table):
    conn = sqlite3.connect(sqlite_path)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()

    cur.execute(f"SELECT * FROM {table}")
    rows = cur.fetchall()

    conn.close()
    return [dict(r) for r in rows]


def insert_rows(pg_engine, table_name: str, rows: list[dict]):
    if not rows:
        return 0

    # 🔥 FIX BOOLEAN ISSUE
    if table_name == "users":
        fixed = []
        for row in rows:
            row = dict(row)

            if "is_admin" in row:
                row["is_admin"] = bool(row["is_admin"])

            fixed.append(row)

        rows = fixed

    columns = list(rows[0].keys())
    placeholders = ", ".join([f":{c}" for c in columns])
    cols_sql = ", ".join(columns)

    stmt = text(f"INSERT INTO {table_name} ({cols_sql}) VALUES ({placeholders})")

    with Session(pg_engine) as session:
        session.execute(stmt, rows)
        session.commit()

    return len(rows)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--sqlite-path", required=True)
    parser.add_argument("--postgres-url", required=True)

    args = parser.parse_args()

    sqlite_path = args.sqlite_path
    postgres_url = args.postgres_url

    print("Connecting to PostgreSQL...")
    pg_engine = create_engine(postgres_url)

    tables = ["users", "datasets", "records", "search_logs"]

    for table in tables:
        print(f"\nMigrating {table}...")

        rows = fetch_sqlite_rows(sqlite_path, table)
        print(f"{table}: found {len(rows)} rows")

        if not rows:
            continue

        with pg_engine.connect() as conn:
            conn.execute(text(f"TRUNCATE TABLE {table} RESTART IDENTITY CASCADE"))
            conn.commit()

        inserted = insert_rows(pg_engine, table, rows)
        print(f"{table}: inserted {inserted} rows")

    print("\n✅ Migration complete!")


if __name__ == "__main__":
    main()