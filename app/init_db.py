from sqlalchemy import inspect, text
from .db import engine, Base, IS_SQLITE, IS_POSTGRES
from . import models  # noqa: F401

def _column_names(table_name: str) -> set[str]:
    inspector = inspect(engine)
    if table_name not in inspector.get_table_names():
        return set()
    return {col["name"] for col in inspector.get_columns(table_name)}

def _exec(conn, stmt: str):
    if IS_SQLITE:
        conn.exec_driver_sql(stmt)
    else:
        conn.execute(text(stmt))

def _ensure_user_columns():
    existing = _column_names("users")
    if not existing:
        return
    with engine.begin() as conn:
        if "referral_code" not in existing:
            _exec(conn, "ALTER TABLE users ADD COLUMN referral_code VARCHAR(64)")
        if "referred_by" not in existing:
            _exec(conn, "ALTER TABLE users ADD COLUMN referred_by BIGINT")
        if "wallet_balance_cents" not in existing:
            _exec(conn, "ALTER TABLE users ADD COLUMN wallet_balance_cents INTEGER DEFAULT 0")
        if "unlimited_until" not in existing:
            _exec(conn, "ALTER TABLE users ADD COLUMN unlimited_until TIMESTAMP NULL")

def _ensure_searchlog_columns():
    existing = _column_names("search_logs")
    if not existing:
        return
    with engine.begin() as conn:
        if "wallet_cents_used" not in existing:
            _exec(conn, "ALTER TABLE search_logs ADD COLUMN wallet_cents_used INTEGER DEFAULT 0")

def _create_perf_indexes():
    if not IS_POSTGRES:
        return
    stmts = [
        "CREATE INDEX IF NOT EXISTS idx_records_domain_lower_pg ON records (lower(domain))",
        "CREATE INDEX IF NOT EXISTS idx_records_email_lower_pg ON records (lower(email))",
        "CREATE INDEX IF NOT EXISTS idx_records_username_lower_pg ON records (lower(username))",
        "CREATE INDEX IF NOT EXISTS idx_records_company_lower_pg ON records (lower(company))",
        "CREATE INDEX IF NOT EXISTS idx_records_phone_pg ON records (phone)",
    ]
    with engine.begin() as conn:
        for stmt in stmts:
            conn.execute(text(stmt))

def init_db():
    Base.metadata.create_all(bind=engine)
    _ensure_user_columns()
    _ensure_searchlog_columns()
    _create_perf_indexes()

if __name__ == "__main__":
    init_db()
    print("Database initialized.")
