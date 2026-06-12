from __future__ import annotations

import logging
import time

import curl_cffi.requests

from app.config import settings

log = logging.getLogger(__name__)


def send(hit, previous, current, drop_pct) -> bool:
    token = settings.telegram_token
    chat_id = settings.telegram_chat_id
    if not token or not chat_id:
        log.info("telegram not configured")
        return False
    prev_str = f"{previous:.2f}" if previous is not None else "?"
    drop_str = str(drop_pct) if drop_pct is not None else "?"
    text = (
        f"🚨 <b>Penny deal spotted!</b>\n"
        f"<b>{hit.name}</b>\n"
        f"Category: {hit.category}\n"
        f"Was: £{prev_str} → Now: <b>£{current:.2f}</b> ({drop_str}% off)\n"
        f"{hit.url}"
    )
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = {"chat_id": chat_id, "text": text, "parse_mode": "HTML"}
    for attempt in range(2):
        try:
            resp = curl_cffi.requests.post(url, json=payload, timeout=15)
            data = resp.json()
            if data.get("ok"):
                return True
        except Exception as exc:
            log.warning("telegram send failed: %s", exc)
        if attempt == 0:
            time.sleep(5)
    return False
