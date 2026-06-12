from __future__ import annotations

import logging
import random
import time
from urllib.parse import quote

import curl_cffi.requests

from app.adapters.base import (
    AdapterBlockedError,
    AdapterSchemaError,
    ProductHit,
    RetailerAdapter,
)

log = logging.getLogger(__name__)

BASE_URL = "https://www.sainsburys.co.uk/groceries-api/gol-services/product/v1/product"
WARMUP_URL = "https://www.sainsburys.co.uk/gol-ui/groceries"
PAGE_SIZE = 60
TIMEOUT = 20
FIELD_PRODUCTS = "products"
FIELD_PRODUCT_UID = "product_uid"
FIELD_SKU = "sku"
FIELD_NAME = "name"
FIELD_RETAIL_PRICE = "retail_price"
FIELD_PRICE = "price"
FIELD_FULL_URL = "full_url"
FIELD_IMAGE = "image"
FIELD_CONTROLS = "controls"
FIELD_PAGE = "page"
FIELD_LAST = "last"
HEADERS = {
    "Accept": "application/json",
    "Referer": "https://www.sainsburys.co.uk/gol-ui/SearchResults/",
    "Origin": "https://www.sainsburys.co.uk",
    "Accept-Language": "en-GB,en;q=0.9",
}


class SainsburysAdapter(RetailerAdapter):
    name = "sainsburys"

    def __init__(self) -> None:
        self._session = None
        self._warmed = False

    def _session_ready(self):
        if self._session is None:
            self._session = curl_cffi.requests.Session(impersonate="chrome")
        if not self._warmed:
            time.sleep(random.uniform(3.0, 6.0))
            log.info("warm-up GET")
            self._session.get(WARMUP_URL, headers=HEADERS, timeout=TIMEOUT)
            self._warmed = True
        return self._session

    def search(self, keyword: str, category: str) -> list[ProductHit]:
        session = self._session_ready()
        p1, last = self._fetch_page(session, keyword, 1)
        hits = [h for i in p1 if isinstance(i, dict) for h in [parse_product(i, category)] if h]
        need_p2 = last >= 2 if last is not None else len(p1) == PAGE_SIZE
        if need_p2:
            p2, _ = self._fetch_page(session, keyword, 2)
            hits += [h for i in p2 if isinstance(i, dict) for h in [parse_product(i, category)] if h]
        return hits

    def _fetch_page(self, session, keyword: str, page_number: int) -> tuple[list, int | None]:
        url = f"{BASE_URL}?filter[keyword]={quote(keyword)}&page_number={page_number}&page_size={PAGE_SIZE}"
        for attempt in range(2):
            time.sleep(random.uniform(3.0, 6.0))
            log.info("GET page %s %r", page_number, keyword)
            try:
                resp = session.get(url, headers=HEADERS, timeout=TIMEOUT)
            except Exception as exc:
                if attempt == 0:
                    time.sleep(30)
                    continue
                raise RuntimeError(str(exc)) from exc
            if resp.status_code in (403, 429):
                raise AdapterBlockedError(f"HTTP {resp.status_code}")
            if resp.status_code >= 500:
                if attempt == 0:
                    time.sleep(30)
                    continue
                raise RuntimeError(f"HTTP {resp.status_code}")
            try:
                data = resp.json()
            except Exception as exc:
                raise AdapterSchemaError(str(exc)) from exc
            if FIELD_PRODUCTS not in data:
                raise AdapterSchemaError(f"missing {FIELD_PRODUCTS!r}")
            products = data[FIELD_PRODUCTS]
            if not isinstance(products, list):
                raise AdapterSchemaError(f"{FIELD_PRODUCTS} not list")
            last_page = None
            ctrl = data.get(FIELD_CONTROLS) or {}
            pg = ctrl.get(FIELD_PAGE) if isinstance(ctrl, dict) else None
            if isinstance(pg, dict) and FIELD_LAST in pg:
                last_page = int(pg[FIELD_LAST])
            return products, last_page
        raise RuntimeError(f"failed: {keyword} p{page_number}")


def parse_product(item: dict, category: str) -> ProductHit | None:
    pid = item.get(FIELD_PRODUCT_UID) or item.get(FIELD_SKU)
    if not pid:
        raise AdapterSchemaError(f"missing {FIELD_PRODUCT_UID}/{FIELD_SKU}")
    name = item.get(FIELD_NAME)
    if not name:
        return None
    rp = item.get(FIELD_RETAIL_PRICE)
    if not isinstance(rp, dict) or rp.get(FIELD_PRICE) is None:
        return None
    return ProductHit(
        retailer="sainsburys",
        product_id=str(pid),
        name=str(name),
        price=round(float(rp[FIELD_PRICE]), 2),
        url=str(item.get(FIELD_FULL_URL) or ""),
        image_url=str(item.get(FIELD_IMAGE) or ""),
        category=category,
        available=True,
    )
