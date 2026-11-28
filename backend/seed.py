"""Load the synthetic CRM into SQLite.

Usage:
    python -m backend.seed            # upsert CRM rows (safe to re-run)
    python -m backend.seed --reset    # wipe ALL tables first, then seed

Only the CRM is seeded. Sample notes are pipeline INPUTS and go through the
real pipeline later, so they are not inserted here.
"""
import argparse
import json
from pathlib import Path

from .config import BASE_DIR, Config
from .db import connect, init_db

CRM_SEED_PATH = BASE_DIR / "data" / "crm_seed.json"

# Children first, so foreign keys never block a delete.
TABLES_CHILDREN_FIRST = [
    "review_decisions", "followup_drafts", "crm_matches", "extracted_records",
    "event_notes", "conversations", "event_sessions",
    "opportunities", "contacts", "accounts",
]

UPSERT_ACCOUNT = """
INSERT INTO accounts (id, name, aliases, industry, region)
VALUES (:id, :name, :aliases, :industry, :region)
ON CONFLICT(id) DO UPDATE SET
    name = excluded.name, aliases = excluded.aliases,
    industry = excluded.industry, region = excluded.region
"""

UPSERT_CONTACT = """
INSERT INTO contacts (id, account_id, full_name, aliases, email, phone, job_title)
VALUES (:id, :account_id, :full_name, :aliases, :email, :phone, :job_title)
ON CONFLICT(id) DO UPDATE SET
    account_id = excluded.account_id, full_name = excluded.full_name,
    aliases = excluded.aliases, email = excluded.email,
    phone = excluded.phone, job_title = excluded.job_title
"""

UPSERT_OPPORTUNITY = """
INSERT INTO opportunities
    (id, account_id, name, stage, product_interest, value_amount, currency, expected_close_date)
VALUES
    (:id, :account_id, :name, :stage, :product_interest, :value_amount, :currency, :expected_close_date)
ON CONFLICT(id) DO UPDATE SET
    account_id = excluded.account_id, name = excluded.name, stage = excluded.stage,
    product_interest = excluded.product_interest, value_amount = excluded.value_amount,
    currency = excluded.currency, expected_close_date = excluded.expected_close_date
"""


def load_seed(path: Path = CRM_SEED_PATH) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def reset_tables(conn) -> None:
    for table in TABLES_CHILDREN_FIRST:
        conn.execute(f"DELETE FROM {table}")
    conn.commit()


def seed_crm(conn, data: dict) -> dict:
    for row in data["accounts"]:
        conn.execute(UPSERT_ACCOUNT, {**row, "aliases": json.dumps(row["aliases"])})
    for row in data["contacts"]:
        conn.execute(UPSERT_CONTACT, {**row, "aliases": json.dumps(row["aliases"])})
    for row in data["opportunities"]:
        conn.execute(UPSERT_OPPORTUNITY, row)
    conn.commit()
    return {
        "accounts": len(data["accounts"]),
        "contacts": len(data["contacts"]),
        "opportunities": len(data["opportunities"]),
    }


def run(db_path: str | None = None, reset: bool = False,
        seed_path: Path = CRM_SEED_PATH) -> dict:
    db_path = db_path or Config.DATABASE_PATH
    init_db(db_path)
    conn = connect(db_path)
    try:
        if reset:
            reset_tables(conn)
        return seed_crm(conn, load_seed(seed_path))
    finally:
        conn.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed the synthetic CRM.")
    parser.add_argument("--reset", action="store_true",
                        help="delete ALL rows from every table before seeding")
    args = parser.parse_args()
    counts = run(reset=args.reset)
    print("Seeded: " + " ".join(f"{k}={v}" for k, v in counts.items()))


if __name__ == "__main__":
    main()