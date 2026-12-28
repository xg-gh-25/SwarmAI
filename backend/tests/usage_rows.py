"""Usage ledger rows put straight into a test's database, by the product's own insert."""
import sqlite3


def put_usage_rows(db, rows: list[dict]) -> None:
    from database.sqlite import usage_ledger_insert_sql, usage_ledger_values
    with sqlite3.connect(str(db.db_path)) as conn:
        conn.executemany(usage_ledger_insert_sql(), usage_ledger_values(rows))
