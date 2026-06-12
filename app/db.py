from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "data" / "penny.db"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS products (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  retailer TEXT NOT NULL,
  product_id TEXT NOT NULL,
  name TEXT NOT NULL,
  url TEXT NOT NULL DEFAULT '',
  image_url TEXT NOT NULL DEFAULT '',
  category TEXT NOT NULL,
  first_seen_at TEXT NOT NULL,
  UNIQUE(retailer, product_id)
);
CREATE TABLE IF NOT EXISTS poll_runs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  started_at TEXT NOT NULL,
  finished_at TEXT,
  trigger TEXT NOT NULL CHECK (trigger IN ('auto','manual','startup')),
  status TEXT NOT NULL DEFAULT 'running'
      CHECK (status IN ('running','ok','blocked','schema_error','partial')),
  products_seen INTEGER NOT NULL DEFAULT 0,
  errors TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS snapshots (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  product_fk INTEGER NOT NULL REFERENCES products(id),
  run_fk INTEGER NOT NULL REFERENCES poll_runs(id),
  price REAL NOT NULL,
  polled_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_snap_product ON snapshots(product_fk, id);
CREATE TABLE IF NOT EXISTS alerts (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  product_fk INTEGER NOT NULL REFERENCES products(id),
  previous_price REAL,
  current_price REAL NOT NULL,
  drop_pct REAL,
  sent_at TEXT NOT NULL,
  telegram_ok INTEGER NOT NULL DEFAULT 0
);
"""


def connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


@contextmanager
def _db():
    conn = connect()
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def init_db() -> None:
    with _db() as conn:
        conn.executescript(_SCHEMA)
        conn.execute("PRAGMA journal_mode=WAL")


def upsert_product(hit) -> int:
    with _db() as conn:
        row = conn.execute(
            "SELECT id FROM products WHERE retailer=? AND product_id=?",
            (hit.retailer, hit.product_id),
        ).fetchone()
        if row:
            conn.execute(
                "UPDATE products SET name=?, url=?, image_url=?, category=? WHERE id=?",
                (hit.name, hit.url, hit.image_url, hit.category, row["id"]),
            )
            return row["id"]
        cur = conn.execute(
            "INSERT INTO products (retailer,product_id,name,url,image_url,category,first_seen_at)"
            " VALUES (?,?,?,?,?,?,?)",
            (hit.retailer, hit.product_id, hit.name, hit.url, hit.image_url, hit.category, _now()),
        )
        return cur.lastrowid


def start_run(trigger: str) -> int:
    with _db() as conn:
        cur = conn.execute(
            "INSERT INTO poll_runs (started_at, trigger, status) VALUES (?,?,'running')",
            (_now(), trigger),
        )
        return cur.lastrowid


def finish_run(run_id: int, status: str, products_seen: int, errors: str) -> None:
    with _db() as conn:
        conn.execute(
            "UPDATE poll_runs SET finished_at=?, status=?, products_seen=?, errors=? WHERE id=?",
            (_now(), status, products_seen, errors, run_id),
        )


def insert_snapshot(product_pk: int, run_id: int, price: float, ts: str) -> None:
    with _db() as conn:
        conn.execute(
            "INSERT INTO snapshots (product_fk, run_fk, price, polled_at) VALUES (?,?,?,?)",
            (product_pk, run_id, price, ts),
        )


def latest_two_prices(product_pk: int) -> tuple[float | None, float | None]:
    with _db() as conn:
        rows = conn.execute(
            "SELECT price FROM snapshots WHERE product_fk=? ORDER BY id DESC LIMIT 2",
            (product_pk,),
        ).fetchall()
    if not rows:
        return None, None
    cur = float(rows[0]["price"])
    prev = float(rows[1]["price"]) if len(rows) > 1 else None
    return cur, prev


def recent_alert_exists(product_pk: int, price: float, within_hours: int = 24) -> bool:
    with _db() as conn:
        return conn.execute(
            "SELECT 1 FROM alerts WHERE product_fk=? AND current_price=?"
            " AND datetime(sent_at)>=datetime('now',?) LIMIT 1",
            (product_pk, price, f"-{within_hours} hours"),
        ).fetchone() is not None


def insert_alert(product_pk, previous_price, current_price, drop_pct, telegram_ok: bool) -> None:
    with _db() as conn:
        conn.execute(
            "INSERT INTO alerts (product_fk,previous_price,current_price,drop_pct,sent_at,telegram_ok)"
            " VALUES (?,?,?,?,?,?)",
            (product_pk, previous_price, current_price, drop_pct, _now(), int(telegram_ok)),
        )


def dashboard_rows(category: str | None = None) -> list[dict]:
    sql = """
    WITH ranked AS (
      SELECT product_fk, price, polled_at,
             ROW_NUMBER() OVER (PARTITION BY product_fk ORDER BY id DESC) rn FROM snapshots
    ),
    latest AS (SELECT product_fk, price current_price, polled_at last_polled_at FROM ranked WHERE rn=1),
    prev_one AS (SELECT product_fk, price previous_price FROM ranked WHERE rn=2)
    SELECT p.name, p.category, p.url, p.image_url, l.current_price, po.previous_price,
           CASE WHEN po.previous_price IS NOT NULL AND po.previous_price>0
                THEN ROUND((po.previous_price-l.current_price)/po.previous_price*100,1)
                ELSE NULL END drop_pct, l.last_polled_at
    FROM products p JOIN latest l ON l.product_fk=p.id LEFT JOIN prev_one po ON po.product_fk=p.id
    """
    params: list = []
    if category:
        sql += " WHERE p.category=?"
        params.append(category)
    sql += " ORDER BY drop_pct DESC NULLS LAST, l.current_price ASC"
    with _db() as conn:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]


def last_run() -> dict | None:
    with _db() as conn:
        row = conn.execute("SELECT * FROM poll_runs ORDER BY id DESC LIMIT 1").fetchone()
    return dict(row) if row else None


def last_manual_run_started_at() -> str | None:
    with _db() as conn:
        row = conn.execute(
            "SELECT started_at FROM poll_runs WHERE trigger='manual' ORDER BY id DESC LIMIT 1"
        ).fetchone()
    return row["started_at"] if row else None
