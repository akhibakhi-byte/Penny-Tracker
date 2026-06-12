from __future__ import annotations

from app import db, notifier


def evaluate(product_pk, hit, previous_price) -> bool:
    current = round(hit.price, 2)
    alert = current <= 0.10
    drop_pct = None
    if previous_price and previous_price > 0:
        drop_pct = round((previous_price - current) / previous_price * 100, 1)
        if drop_pct >= 70 and previous_price >= 1.00:
            alert = True
    if not alert:
        return False
    if db.recent_alert_exists(product_pk, current, within_hours=24):
        return False
    ok = notifier.send(hit, previous_price, current, drop_pct)
    db.insert_alert(product_pk, previous_price, current, drop_pct, ok)
    return True
