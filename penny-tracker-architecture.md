# Penny Tracker — Complete Architecture & Build Specification

**Audience:** This document is written for a code-generation model (e.g. Cursor Composer). Every decision is final. Do not introduce alternative libraries, alternative folder structures, or alternative thresholds. Where this document says "exactly", implement exactly that. If a live API response does not match the documented shape, follow §6.6 (Fallback Discovery Procedure) — do not invent field names.

---

## 1. Product Summary

A locally-run web tool that polls Sainsbury's grocery search API on a schedule, stores price snapshots in SQLite, detects large price drops and penny-priced items in glitch-prone categories, displays them on a dashboard, and pushes alerts to the user's Telegram. Architecture must allow new UK retailers (Tesco, Asda, Morrisons, etc.) to be added later by writing one new adapter file and nothing else.

**Explicitly out of scope for v1:** user accounts, multi-user support, purchasing automation, in-store price tracking, retailers other than Sainsbury's, Docker, cloud deployment.

**Important user-facing fact (must appear in README):** No Sainsbury's account or login is required. All prices are read from public, anonymous browsing endpoints. The only "login-like" setup is creating a Telegram bot (§11).

---

## 2. Finalized Decisions (single source of truth)

| Decision | Final Value | Rationale (do not revisit) |
|---|---|---|
| Language / runtime | Python 3.11+ | |
| HTTP client | `curl_cffi` (`requests`-compatible API, `impersonate="chrome"`) | Bypasses TLS fingerprint bot checks that block plain `requests` |
| Web framework | FastAPI + Uvicorn | |
| Scheduler | APScheduler `BackgroundScheduler`, in-process | No external cron; one-command run |
| Database | SQLite via stdlib `sqlite3`, file `data/penny.db` | Zero setup for layman. No ORM. |
| Frontend | One static `index.html`, vanilla JS + `fetch`, no build step, no frameworks | |
| Config | `.env` (secrets) + `categories.yaml` (watch list) | |
| Telegram | Raw HTTPS POST to Bot API `sendMessage` via `curl_cffi` | No telegram library |
| **Automatic poll interval** | **Every 60 minutes, with random jitter of ±5 minutes** | See §8.1 |
| Per-request delay | `random.uniform(3.0, 6.0)` seconds between every outbound API request | Politeness; ~40–80 req/hour total |
| Manual poll cooldown | 10 minutes (server-enforced) | |
| Page size | 60 products per request | |
| Pages per keyword | Max 2 (i.e. up to 120 products per keyword) | |
| **Alert rule** | current_price ≤ £0.10, **OR** (drop ≥ 70% **AND** previous_price ≥ £1.00) | The £1.00 floor avoids noise like £0.30 → £0.08 |
| Alert dedupe | Never re-alert same (retailer, product_id, current_price) within 24 hours | |
| Dashboard "highlight" rule | Rows with drop ≥ 30% get amber background; rows meeting the alert rule get red background | |
| Snapshot retention | Keep all snapshots; no pruning in v1 | |
| Timezone | Store all timestamps as UTC ISO-8601 strings (`datetime.now(timezone.utc).isoformat()`) | |
| Currency | Pence-safe: store prices as REAL in pounds; round all comparisons to 2 dp | |
| Port | 8000 | |

`requirements.txt` — exactly these five lines:
```
fastapi==0.115.*
uvicorn[standard]==0.34.*
curl_cffi==0.10.*
apscheduler==3.10.*
pyyaml==6.0.*
```
(If a pinned minor version is unavailable at install time, use the latest available within the same major version.)

---

## 3. Repository Layout (exact)

```
penny-tracker/
├── app/
│   ├── __init__.py
│   ├── main.py            # FastAPI app, routes, startup wiring
│   ├── config.py          # loads .env + categories.yaml into a Settings object
│   ├── db.py              # connection helper, schema creation, all SQL functions
│   ├── poller.py          # orchestrates one poll run across adapters/categories
│   ├── differ.py          # price comparison + alert decision logic
│   ├── notifier.py        # Telegram sender
│   ├── scheduler.py       # APScheduler setup
│   ├── adapters/
│   │   ├── __init__.py
│   │   ├── base.py        # RetailerAdapter abstract base class
│   │   └── sainsburys.py  # the only v1 adapter
│   └── static/
│       └── index.html     # the entire dashboard
├── data/                  # created at runtime; holds penny.db (gitignored)
├── categories.yaml
├── .env.example
├── .gitignore
├── requirements.txt
└── README.md
```

---

## 4. Watched Categories (final list)

These are the categories where UK supermarket pricing glitches and extreme clearance historically cluster (high unit prices, multi-packs, frequent promo re-pricing). Categories are **virtual**: each is a named group of keyword searches (see §5). Do not attempt to use Sainsbury's internal category-tree IDs in v1 — keyword search is the stable, unambiguous interface.

1. **Beer, Wine & Spirits** — highest glitch frequency; high-value bottles mispriced during promo changeovers.
2. **Household & Cleaning** — bulk laundry detergent, dishwasher tablet mega-packs.
3. **Health & Beauty** — electric toothbrushes, brush heads, razor blades; high RRP, frequent promos.
4. **Baby & Toddler** — nappy bulk boxes, formula-adjacent items (note: infant formula itself is rarely discounted by law, but wipes/nappies glitch often).
5. **Pet** — large-bag dry food, multipacks.
6. **Home & Kitchen** — small appliances, cookware sold on the groceries site.
7. **Seasonal & Occasions** — post-event clearance (Christmas, Easter, Halloween); often 75–90% off.

---

## 5. `categories.yaml` (ship this exact default file)

```yaml
# Each category is a display name plus keyword queries run against the
# retailer's search API. Add/remove keywords freely; keep lists short —
# every keyword costs 1-2 HTTP requests per poll.
retailer: sainsburys
categories:
  - name: "Beer, Wine & Spirits"
    keywords: [whisky, gin, vodka, champagne, prosecco, rum]
  - name: "Household & Cleaning"
    keywords: [laundry detergent, dishwasher tablets, fabric softener]
  - name: "Health & Beauty"
    keywords: [electric toothbrush, toothbrush heads, razor blades]
  - name: "Baby & Toddler"
    keywords: [nappies, baby wipes]
  - name: "Pet"
    keywords: [dry dog food, dry cat food, cat litter]
  - name: "Home & Kitchen"
    keywords: [air fryer, kettle, frying pan]
  - name: "Seasonal & Occasions"
    keywords: [christmas, easter egg, advent calendar]
```

Request budget check: 23 keywords × ≤2 pages = ≤46 requests per run, one run per hour, 3–6 s apart. This is the load of one slow human browsing. Do not increase pages-per-keyword or reduce the interval.

---

## 6. Sainsbury's Adapter (`app/adapters/sainsburys.py`)

### 6.1 Adapter interface (`app/adapters/base.py`)

```python
from abc import ABC, abstractmethod
from dataclasses import dataclass

@dataclass
class ProductHit:
    retailer: str          # "sainsburys"
    product_id: str        # retailer's stable product uid, as string
    name: str
    price: float           # pounds, 2dp
    url: str               # absolute product URL ("" if unknown)
    image_url: str         # "" if unknown
    category: str          # the categories.yaml display name that produced it
    available: bool

class RetailerAdapter(ABC):
    name: str  # class attribute, e.g. "sainsburys"

    @abstractmethod
    def search(self, keyword: str, category: str) -> list[ProductHit]:
        """Run one keyword search (paginated internally, max 2 pages),
        sleeping random.uniform(3,6) seconds before EVERY request.
        Must raise AdapterBlockedError on HTTP 403/429,
        AdapterSchemaError if expected JSON fields are missing."""
```

Define `AdapterBlockedError(Exception)` and `AdapterSchemaError(Exception)` in `base.py`. Adding a future retailer = new file implementing this class + registering it in a dict `ADAPTERS = {"sainsburys": SainsburysAdapter}` in `adapters/__init__.py`. Nothing else in the codebase may reference Sainsbury's by name.

### 6.2 Endpoint

```
GET https://www.sainsburys.co.uk/groceries-api/gol-services/product/v1/product
    ?filter[keyword]=<url-encoded keyword>
    &page_number=<1 or 2>
    &page_size=60
```

### 6.3 Required headers (send exactly these, plus curl_cffi's impersonated defaults)

```python
HEADERS = {
    "Accept": "application/json",
    "Referer": "https://www.sainsburys.co.uk/gol-ui/SearchResults/",
    "Origin": "https://www.sainsburys.co.uk",
    "Accept-Language": "en-GB,en;q=0.9",
}
session = curl_cffi.requests.Session(impersonate="chrome")
```

Before the first API call of each run, the adapter must `session.get("https://www.sainsburys.co.uk/gol-ui/groceries")` once to collect cookies, then reuse the session for all keyword requests in that run.

### 6.4 Response parsing (expected shape)

Top-level JSON object contains key `products` (list). For each item, extract:

| ProductHit field | JSON path | Fallback if missing |
|---|---|---|
| product_id | `product_uid` | `product_uid` missing → try `sku`; both missing → raise AdapterSchemaError |
| name | `name` | required; missing → skip item |
| price | `retail_price.price` (float) | missing or null → skip item (unavailable) |
| url | `full_url` | `""` |
| image_url | `image` | `""` |
| available | `True` if `retail_price.price` present | |

Pagination: read `controls.page.last` if present; fetch page 2 only if `last >= 2`. If `controls` is absent, fetch page 2 only if page 1 returned exactly 60 products.

Deduplicate hits by `product_id` within a run (a product can match multiple keywords; keep the first occurrence and its category).

### 6.5 Error handling

- HTTP 403 or 429 → raise `AdapterBlockedError`. The poller marks the run `blocked`, aborts remaining keywords, and the dashboard shows a red banner (§10.4). Do **not** retry within the same run.
- HTTP 5xx or timeout (timeout=20s) → retry that single request once after 30 s; if it fails again, skip the keyword and record an error string on the run.
- JSON parse failure or missing `products` key → raise `AdapterSchemaError`; poller records run status `schema_error` and the dashboard banner instructs the user to follow the README's "Endpoint changed?" section.

### 6.6 Fallback Discovery Procedure (goes verbatim into README under "Endpoint changed?")

> If the dashboard shows "schema error", Sainsbury's has changed their internal API. To re-discover it: open Chrome → go to sainsburys.co.uk groceries → search for "whisky" → press F12 → Network tab → filter "Fetch/XHR" → click the request whose response contains product names and prices → copy its full URL and the JSON field names for product id, name and price → update the constants at the top of `app/adapters/sainsburys.py` (`BASE_URL`, and the field paths in `parse_product()`). No other file needs changing.

The adapter file must therefore keep `BASE_URL` and all JSON field paths as named constants at the top of the file.

---

## 7. Database (`app/db.py`) — exact schema

Execute on startup with `CREATE TABLE IF NOT EXISTS`:

```sql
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
```

`db.py` exposes plain functions (no classes): `init_db()`, `upsert_product(hit) -> product_pk`, `start_run(trigger) -> run_id`, `finish_run(run_id, status, products_seen, errors)`, `insert_snapshot(product_pk, run_id, price, ts)`, `latest_two_prices(product_pk) -> (current, previous)` *(previous = most recent snapshot from any earlier run; None if first sighting)*, `recent_alert_exists(product_pk, price, within_hours=24) -> bool`, `insert_alert(...)`, `dashboard_rows(category: str|None) -> list[dict]`, `last_run() -> dict|None`.

`dashboard_rows` SQL contract: one row per product, with `name, category, url, image_url, current_price` (price from that product's latest snapshot), `previous_price` (price from the latest snapshot in any earlier run; NULL if none), `drop_pct = ROUND((previous-current)/previous*100, 1)` (NULL if no previous or previous = 0), `last_polled_at`. Default sort: `drop_pct DESC NULLS LAST`, then `current_price ASC`.

Use one SQLite connection per request/job with `check_same_thread=False` and `PRAGMA journal_mode=WAL;` set at init.

---

## 8. Poller & Scheduler

### 8.1 Why 60 minutes (this rationale goes in the README)

Glitch prices on grocery sites typically persist for hours. A 60-minute interval with ≤46 gently-spaced requests per run is indistinguishable from light human browsing, keeps total load under ~1,100 requests/day, and stays clearly on the polite side. Shorter intervals (5–15 min) multiply request volume for almost no extra catch-rate and are the typical trigger for IP blocks. **The interval is not user-configurable in the UI** — only via `.env` (`POLL_INTERVAL_MINUTES=60`, minimum enforced in code: 30).

### 8.2 `app/poller.py` — `run_poll(trigger: str) -> dict`

Exact algorithm:

1. `run_id = start_run(trigger)`.
2. Load adapter from `ADAPTERS[settings.retailer]`; create fresh session (warm-up GET, §6.3).
3. For each category, for each keyword: call `adapter.search(keyword, category)`.
   - On `AdapterBlockedError`: `finish_run(run_id,'blocked',...)`; return immediately.
   - On `AdapterSchemaError`: `finish_run(run_id,'schema_error',...)`; return immediately.
   - On per-keyword skip (§6.5): append `f"{keyword}: {err}"` to errors list; continue.
4. Deduplicate all hits by `(retailer, product_id)`.
5. For each hit: `pk = upsert_product(hit)`; `previous = latest_two_prices(pk)[0]` **read before inserting**; `insert_snapshot(pk, run_id, hit.price, now)`; then call `differ.evaluate(pk, hit, previous)`.
6. `finish_run(run_id, 'ok' if no errors else 'partial', len(hits), '; '.join(errors))`.
7. Return summary dict `{run_id, status, products_seen, alerts_sent, errors}`.

A module-level `threading.Lock` guarantees only one poll runs at a time; if locked, `run_poll` returns `{"status": "already_running"}` without creating a run.

### 8.3 `app/differ.py` — `evaluate(product_pk, hit, previous_price) -> bool`

```python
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
```

### 8.4 `app/scheduler.py`

APScheduler `BackgroundScheduler`; one `IntervalTrigger(minutes=settings.poll_interval, jitter=300)` job calling `run_poll('auto')`. Started in FastAPI startup event. Also run one `run_poll('startup')` 10 seconds after boot so the dashboard is never empty.

---

## 9. HTTP API (`app/main.py`) — exact routes

| Method/Path | Behaviour | Response (JSON) |
|---|---|---|
| `GET /` | Serve `app/static/index.html` | HTML |
| `GET /api/products?category=<name|all>` | `dashboard_rows()` | `{"rows":[{name, category, url, image_url, current_price, previous_price, drop_pct, last_polled_at, alert: bool, highlight: bool}]}` — `alert` = meets §8.3 rule; `highlight` = drop_pct ≥ 30 |
| `GET /api/categories` | Names from categories.yaml | `{"categories":[...]}` |
| `GET /api/status` | Last run + cooldown | `{"last_run":{...}, "next_auto_poll_at": iso, "manual_cooldown_seconds_remaining": int, "telegram_configured": bool}` |
| `POST /api/poll` | Manual poll. If last *manual* run started < 10 min ago → HTTP 429 `{"detail":"cooldown", "seconds_remaining":N}`. Else run `run_poll('manual')` synchronously and return its summary. | summary dict |

No auth (localhost tool). CORS not needed (same origin).

---

## 10. Dashboard (`app/static/index.html`) — exact spec

Single file, inline `<style>` and `<script>`. No external CDNs (must work offline). System font stack, dark background `#0f1115`, card background `#1a1d24`, text `#e6e6e6`, accent green `#39d98a`, amber `#f5b94f`, red `#ff5c5c`.

Layout, top to bottom:

1. **Header bar:** title "🪙 Penny Tracker — Sainsbury's", right-aligned status line: "Last poll: <relative time> · <status> · Next auto poll: <HH:MM>". If last run status is `blocked` or `schema_error`, render a full-width red banner: blocked → "Sainsbury's is rate-limiting us. Automatic polling will retry next cycle. Do NOT spam Poll Now."; schema_error → "Sainsbury's changed their API. See README → 'Endpoint changed?'".
2. **Controls row:**
   - Category `<select>`: "All categories" + names from `/api/categories`.
   - **"Poll now" button.** Directly beneath it, permanently visible small text: *"⚠️ Manual polls are limited to one per 10 minutes. Aggressive polling can get your IP banned by the retailer."* Button behaviour: on click → disable, label "Polling…", `POST /api/poll`; on 429 show countdown "Available in M:SS" on the button until cooldown ends; on success re-fetch products and status.
   - "Min drop %" numeric input (default 0) filtering rows client-side.
3. **Table** with sortable columns (click header toggles asc/desc, client-side): Product (name, links to `url` in new tab, with 40×40 thumbnail if image_url) · Category · Current £ · Previous £ ("—" if null) · Drop % ("new" badge if null). Row background: red if `alert`, amber if `highlight`. Prices formatted `£0.01`.
4. **Footer:** "Data refreshes automatically every 60 min. This tool is for personal use; respect the retailer's terms."

JS: on load fetch categories, products, status; poll `/api/status` every 30 s; re-fetch products when a poll completes. No frameworks, no localStorage.

---

## 11. Telegram (`app/notifier.py`)

- Config: `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` from `.env`. If either is empty → `send()` logs "telegram not configured" and returns False; the app must still run fine (dashboard-only mode), and `/api/status` reports `telegram_configured: false` which the header shows as a small grey note "Telegram: off".
- `send(hit, previous, current, drop_pct) -> bool`: POST `https://api.telegram.org/bot<TOKEN>/sendMessage` with JSON body, `parse_mode="HTML"`, timeout 15 s, one retry after 5 s. Returns truthiness of `response.json().get("ok")`.
- Message format, exactly:

```
🚨 <b>Penny deal spotted!</b>
<b>{name}</b>
Category: {category}
Was: £{previous or "?"} → Now: <b>£{current}</b> ({drop_pct or "?"}% off)
{url}
```

---

## 12. Config (`app/config.py` and `.env.example`)

`.env.example` (ship exactly; README tells user to copy to `.env`):

```
# --- Telegram (optional but recommended). See README step 4. ---
TELEGRAM_BOT_TOKEN=
TELEGRAM_CHAT_ID=

# --- Polling. 60 is the recommended, ToS-respectful default. Minimum 30. ---
POLL_INTERVAL_MINUTES=60
```

`config.py`: load `.env` manually (read file, split on first `=`; do not add python-dotenv), parse `categories.yaml` with `yaml.safe_load`, expose a frozen `Settings` dataclass: `retailer, categories (list[{name, keywords}]), poll_interval (int, clamped to ≥30), telegram_token, telegram_chat_id`. Crash with a clear message at startup if `categories.yaml` is missing or malformed.

---

## 13. README.md — required content (write it for a non-technical user)

Sections, in order:
1. **What this is** (3 sentences) + screenshot placeholder.
2. **What you need:** a computer, Python 3.11+, a free Telegram account. **You do NOT need a Sainsbury's account — no retailer login anywhere.**
3. **Install (Windows and Mac/Linux variants):** install Python from python.org (tick "Add to PATH" on Windows) → download/clone the repo → `pip install -r requirements.txt`.
4. **Set up Telegram alerts (the only "login" step):**
   1. In Telegram, search **@BotFather** → send `/newbot` → follow prompts → copy the token.
   2. Open your new bot's chat and send it any message (e.g. "hi") — required before it can message you.
   3. Visit `https://api.telegram.org/bot<YOUR_TOKEN>/getUpdates` in a browser; copy the number at `"chat":{"id": ...}`.
   4. Copy `.env.example` to `.env`; paste token and chat id.
5. **Run it:** `uvicorn app.main:app --port 8000` → open `http://localhost:8000`. First results appear ~1 minute after start.
6. **How polling works & staying safe:** the 60-minute rationale (§8.1), the manual-poll cooldown, and a plain-English note: automated scraping is against most retailers' terms of service; this tool deliberately stays at very low, human-like volumes for personal use, and you run it at your own risk. Don't lower the interval, don't run multiple copies.
7. **Adding keywords/categories:** edit `categories.yaml`, restart.
8. **Endpoint changed?** — verbatim text from §6.6.
9. **Adding another retailer (for developers):** implement `RetailerAdapter`, register in `ADAPTERS`, set `retailer:` in categories.yaml.

---

## 14. Acceptance Checklist (implementing model must verify all)

- [ ] `pip install -r requirements.txt && uvicorn app.main:app` works from a clean clone with no `.env` (dashboard-only mode).
- [ ] Startup poll populates the table within ~2 minutes; products show category, current price, "new" badge.
- [ ] Second poll produces previous prices and drop % for unchanged/changed products.
- [ ] Manually editing a snapshot price in SQLite to simulate £20 → £0.01 and re-polling triggers exactly one Telegram alert; a third poll at the same price triggers none (24 h dedupe).
- [ ] `POST /api/poll` twice within 10 minutes returns 429 with `seconds_remaining`; button shows countdown.
- [ ] Category filter and min-drop filter work; column sorting works.
- [ ] Forcing a 403 (e.g. monkeypatch) yields run status `blocked` and the red banner.
- [ ] Every outbound product request is preceded by a 3–6 s sleep (verify via log timestamps); ≤46 product requests per run with the default categories.yaml.
- [ ] No retailer-specific string appears outside `app/adapters/sainsburys.py` and `categories.yaml`.
- [ ] README contains all nine sections of §13.

---

## 15. Non-Goals / Guardrails for the Implementing Model

- Do not add proxies, proxy rotation, CAPTCHA solving, or any block-circumvention beyond the documented `curl_cffi` impersonation and polite pacing. If blocked, the correct behaviour is to back off, not to evade.
- Do not add auto-checkout, basket, or purchasing features.
- Do not add configuration UI for the poll interval.
- Do not introduce React, Tailwind, npm, Docker, Celery, Redis, or an ORM.
- Keep total Python under ~700 lines across all modules; this is a small tool, not a platform.
