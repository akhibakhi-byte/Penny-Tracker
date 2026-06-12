# Penny Tracker

## 1. What this is

Penny Tracker is a small program that runs on your computer and watches grocery prices for big drops and penny deals. It checks prices on a gentle schedule, saves a history in a local database, and shows everything on a simple web page in your browser. You can optionally get instant alerts on Telegram when something looks like a glitch-price bargain.

![Screenshot placeholder — open http://localhost:8000 after starting the app]

## 2. What you need

- A computer (Windows, Mac, or Linux)
- **Python 3.11 or newer** — download free from [python.org](https://www.python.org/downloads/)
- A free **Telegram** account (only if you want phone alerts)

**You do NOT need a Sainsbury's account — no retailer login anywhere.** The tool reads public browsing prices only. The only setup that feels like a “login” is creating a Telegram bot (step 4 below).

## 3. Install

### Windows

1. Install Python from [python.org](https://www.python.org/downloads/). On the first installer screen, tick **“Add python.exe to PATH”**, then finish the install.
2. Download or clone this folder to your computer (e.g. `Desktop\penny-tracker`).
3. Open **Command Prompt**, go to that folder, and run:

   ```
   pip install -r requirements.txt
   ```

### Mac / Linux

1. Install Python 3.11+ (Mac: `brew install python@3.11` or use python.org; Linux: use your package manager).
2. Download or clone this repo.
3. In Terminal, `cd` into the project folder and run:

   ```
   pip install -r requirements.txt
   ```

   (Use `pip3` if `pip` points to an older Python.)

## 4. Set up Telegram alerts (the only “login” step)

Telegram alerts are optional — the dashboard works without them.

1. In Telegram, search **@BotFather** → send `/newbot` → follow the prompts → copy the **token** it gives you.
2. Open a chat with your new bot and send it any message (e.g. “hi”) — required before it can message you.
3. In a browser, visit `https://api.telegram.org/bot<YOUR_TOKEN>/getUpdates` (paste your real token). Find the number at `"chat":{"id": ...}` — that is your **chat id**.
4. Copy `.env.example` to `.env` in the project folder. Paste your token and chat id:

   ```
   TELEGRAM_BOT_TOKEN=your_token_here
   TELEGRAM_CHAT_ID=your_chat_id_here
   ```

Leave those lines blank if you only want the web dashboard.

## 5. Run it

From the project folder:

```
uvicorn app.main:app --port 8000
```

Open **http://localhost:8000** in your browser. The first automatic poll runs about **10 seconds** after start; expect products to appear within about **one minute** (each poll is slow on purpose so we do not hammer the retailer).

## 6. How polling works & staying safe

- **Automatic polling runs every 60 minutes**, with a small random jitter (±5 minutes) so requests do not look robotic.
- **Why 60 minutes?** Glitch prices on grocery sites usually last hours. Checking once an hour with gently spaced requests (about one slow human browsing session per hour) keeps total traffic low — roughly under 1,100 requests per day — while still catching deals. Shorter intervals (every 5–15 minutes) rarely help much but are a common reason IPs get blocked.
- **Manual “Poll now”** is limited to **once every 10 minutes** on the server. The button shows a countdown if you try too soon.
- **Plain English:** Automated price checking is against most retailers’ terms of service. This tool is deliberately built for **personal use at very low, human-like volume**. You run it at your own risk. Do not lower the poll interval below 30 minutes in `.env`, and do not run multiple copies at once.

## 7. Adding keywords / categories

Edit **`categories.yaml`** in the project folder — each category has a display name and a list of search keywords. Save the file and **restart** the app (`Ctrl+C`, then run `uvicorn` again). Every keyword adds 1–2 HTTP requests per poll, so keep lists short.

## 8. Endpoint changed?

If the dashboard shows "schema error", Sainsbury's has changed their internal API. To re-discover it: open Chrome → go to sainsburys.co.uk groceries → search for "whisky" → press F12 → Network tab → filter "Fetch/XHR" → click the request whose response contains product names and prices → copy its full URL and the JSON field names for product id, name and price → update the constants at the top of `app/adapters/sainsburys.py` (`BASE_URL`, and the field paths in `parse_product()`). No other file needs changing.

## 9. Adding another retailer (for developers)

1. Create a new file under `app/adapters/` that implements `RetailerAdapter` from `app/adapters/base.py` (see `sainsburys.py` as an example).
2. Register it in `app/adapters/__init__.py` in the `ADAPTERS` dict.
3. Set `retailer:` in `categories.yaml` to your adapter’s key.

No other project files should need retailer-specific changes.
