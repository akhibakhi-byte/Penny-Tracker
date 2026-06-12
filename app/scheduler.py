from __future__ import annotations

from datetime import datetime, timedelta, timezone

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.interval import IntervalTrigger

from app.config import settings
from app import poller

_scheduler: BackgroundScheduler | None = None


def start_scheduler() -> BackgroundScheduler:
    global _scheduler
    _scheduler = BackgroundScheduler()
    _scheduler.add_job(
        lambda: poller.run_poll("auto"),
        IntervalTrigger(minutes=settings.poll_interval, jitter=300),
        id="auto_poll",
        replace_existing=True,
    )
    _scheduler.add_job(
        lambda: poller.run_poll("startup"),
        "date",
        run_date=datetime.now(timezone.utc) + timedelta(seconds=10),
        id="startup_poll",
    )
    _scheduler.start()
    return _scheduler


def get_scheduler() -> BackgroundScheduler | None:
    return _scheduler
