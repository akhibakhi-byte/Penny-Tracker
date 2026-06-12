from __future__ import annotations

import logging
import threading
from datetime import datetime, timezone

from app.adapters import ADAPTERS
from app.adapters.base import AdapterBlockedError, AdapterSchemaError
from app.config import settings
from app import db, differ

log = logging.getLogger(__name__)
_lock = threading.Lock()


def run_poll(trigger: str) -> dict:
    if not _lock.acquire(blocking=False):
        return {"status": "already_running"}
    try:
        run_id = db.start_run(trigger)
        alerts_sent = 0
        errors: list[str] = []
        hits: list = []
        adapter_cls = ADAPTERS.get(settings.retailer)
        if not adapter_cls:
            db.finish_run(run_id, "partial", 0, f"unknown retailer: {settings.retailer}")
            return {"run_id": run_id, "status": "partial", "products_seen": 0, "alerts_sent": 0,
                    "errors": f"unknown retailer: {settings.retailer}"}
        adapter = adapter_cls()
        now = datetime.now(timezone.utc).isoformat()
        for cat in settings.categories:
            for keyword in cat.keywords:
                try:
                    hits.extend(adapter.search(keyword, cat.name))
                except AdapterBlockedError as exc:
                    db.finish_run(run_id, "blocked", len(hits), str(exc))
                    return {"run_id": run_id, "status": "blocked", "products_seen": len(hits),
                            "alerts_sent": alerts_sent, "errors": str(exc)}
                except AdapterSchemaError as exc:
                    db.finish_run(run_id, "schema_error", len(hits), str(exc))
                    return {"run_id": run_id, "status": "schema_error", "products_seen": len(hits),
                            "alerts_sent": alerts_sent, "errors": str(exc)}
                except Exception as exc:
                    errors.append(f"{keyword}: {exc}")
        seen: set[tuple[str, str]] = set()
        deduped = []
        for h in hits:
            k = (h.retailer, h.product_id)
            if k not in seen:
                seen.add(k)
                deduped.append(h)
        for hit in deduped:
            pk = db.upsert_product(hit)
            previous = db.latest_two_prices(pk)[0]
            db.insert_snapshot(pk, run_id, hit.price, now)
            if differ.evaluate(pk, hit, previous):
                alerts_sent += 1
        status = "ok" if not errors else "partial"
        db.finish_run(run_id, status, len(deduped), "; ".join(errors))
        return {"run_id": run_id, "status": status, "products_seen": len(deduped),
                "alerts_sent": alerts_sent, "errors": "; ".join(errors)}
    finally:
        _lock.release()
