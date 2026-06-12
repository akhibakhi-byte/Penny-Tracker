from __future__ import annotations

import logging
from datetime import datetime, timezone
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse

from app import db, poller
from app.config import settings
from app.scheduler import start_scheduler, get_scheduler

log = logging.getLogger(__name__)

MANUAL_COOLDOWN_SECONDS = 600

app = FastAPI()
STATIC_DIR = Path(__file__).resolve().parent / "static"


def _compute_alert(current: float, previous: float | None, drop_pct: float | None) -> bool:
    current = round(float(current), 2)
    if current <= 0.10:
        return True
    if previous and previous > 0 and drop_pct is not None:
        if drop_pct >= 70 and float(previous) >= 1.00:
            return True
    return False


def _compute_highlight(drop_pct: float | None) -> bool:
    return drop_pct is not None and drop_pct >= 30


def _manual_cooldown_remaining() -> int:
    started = db.last_manual_run_started_at()
    if not started:
        return 0
    try:
        started_dt = datetime.fromisoformat(started)
        if started_dt.tzinfo is None:
            started_dt = started_dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return 0
    elapsed = (datetime.now(timezone.utc) - started_dt).total_seconds()
    remaining = int(MANUAL_COOLDOWN_SECONDS - elapsed)
    return max(0, remaining)


@app.on_event("startup")
def on_startup() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    db.init_db()
    start_scheduler()


@app.get("/")
def index():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/categories")
def api_categories():
    return {"categories": [c.name for c in settings.categories]}


@app.get("/api/products")
def api_products(category: str = "all"):
    cat = None if category == "all" else category
    rows = db.dashboard_rows(cat)
    out = []
    for row in rows:
        current = row["current_price"]
        previous = row["previous_price"]
        drop_pct = row["drop_pct"]
        out.append(
            {
                "name": row["name"],
                "category": row["category"],
                "url": row["url"],
                "image_url": row["image_url"],
                "current_price": current,
                "previous_price": previous,
                "drop_pct": drop_pct,
                "last_polled_at": row["last_polled_at"],
                "alert": _compute_alert(current, previous, drop_pct),
                "highlight": _compute_highlight(drop_pct),
            }
        )
    return {"rows": out}


@app.get("/api/status")
def api_status():
    last = db.last_run()
    sched = get_scheduler()
    next_at = None
    if sched:
        job = sched.get_job("auto_poll")
        if job and job.next_run_time:
            nrt = job.next_run_time
            next_at = nrt.isoformat() if hasattr(nrt, "isoformat") else str(nrt)
    return {
        "last_run": last,
        "next_auto_poll_at": next_at,
        "manual_cooldown_seconds_remaining": _manual_cooldown_remaining(),
        "telegram_configured": bool(settings.telegram_token and settings.telegram_chat_id),
    }


@app.post("/api/poll")
def api_poll():
    remaining = _manual_cooldown_remaining()
    if remaining > 0:
        return JSONResponse(
            status_code=429,
            content={"detail": "cooldown", "seconds_remaining": remaining},
        )
    return poller.run_poll("manual")
