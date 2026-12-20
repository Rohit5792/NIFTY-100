"""
Nifty 100 scanner - 1 hour, 21 EMA close + 50 EMA band.

Alerts when a completed 1h candle closes above the 21 EMA.
Run:   python scanner.py          (keeps running, scans during market hours)
       python scanner.py --once   (one scan, prints current signals and exits)
"""
import csv
import io
import json
import sys
import time
import threading
import warnings
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import requests
import yfinance as yf

import config as C

warnings.filterwarnings("ignore")
IST = ZoneInfo("Asia/Kolkata")
HERE = Path(__file__).parent
SYMBOLS_FILE = HERE / "nifty100.csv"
ALERTED_FILE = HERE / "alerted.json"
LOG_FILE = HERE / "signals_log.csv"
NSE_URL = "https://archives.nseindia.com/content/indices/ind_nifty100list.csv"

MARKET_OPEN = (9, 15)
MARKET_CLOSE = (15, 30)


# ---------------------------------------------------------------- symbols
def load_symbols():
    """Get the current Nifty 100 list from NSE, fall back to the saved file."""
    try:
        r = requests.get(NSE_URL, timeout=15, headers={"User-Agent": "Mozilla/5.0"})
        r.raise_for_status()
        rows = list(csv.DictReader(io.StringIO(r.text)))
        syms = [row["Symbol"].strip() for row in rows if row.get("Symbol")]
        if len(syms) >= 90:
            SYMBOLS_FILE.write_text("Symbol\n" + "\n".join(syms) + "\n", encoding="utf-8")
            print(f"Loaded {len(syms)} Nifty 100 symbols from NSE.")
            return syms
    except Exception as e:
        print(f"Could not download list from NSE ({e}); using {SYMBOLS_FILE.name}.")
    syms = [l.strip() for l in SYMBOLS_FILE.read_text(encoding="utf-8").splitlines()[1:] if l.strip()]
    print(f"Loaded {len(syms)} symbols from {SYMBOLS_FILE.name}.")
    return syms


# ---------------------------------------------------------------- data
def candle_end(start):
    """NSE 1h candles start 9:15, 10:15 ... 15:15; the last one ends at 15:30."""
    end = start + timedelta(hours=1)
    close = start.replace(hour=MARKET_CLOSE[0], minute=MARKET_CLOSE[1], second=0)
    return min(end, close)


def fetch(symbols, retry=True):
    out = _fetch(symbols)
    missing = [s for s in symbols if s not in out]
    if missing and retry:
        time.sleep(2)
        out.update(_fetch(missing))
    return out


def _fetch(symbols):
    tickers = [s + ".NS" for s in symbols]
    data = yf.download(tickers, period="60d", interval=C.TIMEFRAME, group_by="ticker",
                       auto_adjust=False, threads=True, progress=False)
    out = {}
    now = datetime.now(IST)
    for s, t in zip(symbols, tickers):
        try:
            df = data[t].dropna(subset=["Close"]).copy()
        except KeyError:
            continue
        if df.empty:
            continue
        df.index = df.index.tz_convert(IST) if df.index.tz else df.index.tz_localize(IST)
        # drop the candle that is still forming
        if candle_end(df.index[-1].to_pydatetime()) > now:
            df = df.iloc[:-1]
        if len(df) > C.BAND_EMA + 5:
            out[s] = df
    return out


# ---------------------------------------------------------------- setup
def check(df):
    ema21 = df["Close"].ewm(span=C.FAST_EMA, adjust=False).mean()
    band_hi = df["High"].ewm(span=C.BAND_EMA, adjust=False).mean()
    band_lo = df["Low"].ewm(span=C.BAND_EMA, adjust=False).mean()

    c, pc = df["Close"].iloc[-1], df["Close"].iloc[-2]
    e, pe = ema21.iloc[-1], ema21.iloc[-2]
    hi, lo = band_hi.iloc[-1], band_lo.iloc[-1]

    above = c > e
    fresh = above and pc <= pe
    signal = fresh if C.FRESH_CROSS_ONLY else above
    if C.REQUIRE_ABOVE_50_BAND:
        signal = signal and c > hi

    band = "ABOVE 50 band" if c > hi else ("BELOW 50 band" if c < lo else "INSIDE 50 band")
    return signal, {
        "time": df.index[-1].strftime("%Y-%m-%d %H:%M"),
        "close": round(float(c), 2),
        "ema21": round(float(e), 2),
        "band_hi": round(float(hi), 2),
        "band_lo": round(float(lo), 2),
        "band": band,
    }


# ---------------------------------------------------------------- alerts
def popup(title, msg):
    try:
        from plyer import notification
        notification.notify(title=title, message=msg[:250], app_name="Nifty100 Scanner", timeout=15)
        return
    except Exception:
        pass
    import ctypes
    threading.Thread(target=lambda: ctypes.windll.user32.MessageBoxW(0, msg, title, 0x40 | 0x40000),
                     daemon=True).start()


def telegram(msg):
    if not (C.TELEGRAM_BOT_TOKEN and C.TELEGRAM_CHAT_ID):
        return
    try:
        requests.post(f"https://api.telegram.org/bot{C.TELEGRAM_BOT_TOKEN}/sendMessage",
                      data={"chat_id": C.TELEGRAM_CHAT_ID, "text": msg}, timeout=10)
    except Exception as e:
        print("Telegram failed:", e)


def email(subject, body, html=None):
    if not (C.EMAIL_FROM and C.EMAIL_APP_PASSWORD and C.EMAIL_TO):
        return False
    import smtplib
    from email.message import EmailMessage
    m = EmailMessage()
    m["Subject"], m["From"], m["To"] = subject, C.EMAIL_FROM, C.EMAIL_TO
    m.set_content(body)
    if html:
        m.add_alternative(html, subtype="html")
    try:
        with smtplib.SMTP_SSL(C.SMTP_SERVER, C.SMTP_PORT, timeout=20) as s:
            s.login(C.EMAIL_FROM, C.EMAIL_APP_PASSWORD.replace(" ", ""))
            s.send_message(m)
        print("  email sent to", C.EMAIL_TO)
        return True
    except Exception as e:
        print("  Email failed:", e)
        return False


def email_alert(hits):
    rows = "".join(
        f"<tr><td><b>{s}</b></td><td>{i['time']}</td><td>{i['close']}</td><td>{i['ema21']}</td>"
        f"<td>{i['band_lo']} - {i['band_hi']}</td><td>{i['band']}</td>"
        f"<td><a href='https://www.tradingview.com/chart/?symbol=NSE:{s}'>chart</a></td></tr>"
        for s, i in hits)
    html = (f"<h3>Nifty 100 - 1H close above 21 EMA ({len(hits)} stock(s))</h3>"
            "<table border='1' cellpadding='6' cellspacing='0' style='border-collapse:collapse'>"
            "<tr style='background:#eee'><th>Stock</th><th>Candle</th><th>Close</th><th>21 EMA</th>"
            f"<th>50 EMA band (low - high)</th><th>Position</th><th></th></tr>{rows}</table>")
    text = "\n".join(f"{s}  {i['time']}  close {i['close']}  21EMA {i['ema21']}  {i['band']}"
                     for s, i in hits)
    names = ", ".join(s for s, _ in hits[:5]) + (" ..." if len(hits) > 5 else "")
    email(f"Setup alert: {names} closed above 21 EMA (1H)", text, html)


def alert(hits):
    lines = [f"{s}  close {i['close']}  > 21EMA {i['ema21']}  ({i['band']})" for s, i in hits]
    msg = "\n".join(lines)
    print("\n*** SETUP ALERT ***\n" + msg + "\n")
    if C.BEEP:
        try:
            import winsound
            for _ in range(3):
                winsound.Beep(1200, 250)
        except Exception:
            pass
    if C.WINDOWS_POPUP:
        popup(f"Nifty100: {len(hits)} stock(s) closed above 21 EMA (1H)", msg)
    telegram("Nifty100 1H setup - close above 21 EMA\n\n" + msg)
    email_alert(hits)

    new_file = not LOG_FILE.exists()
    with LOG_FILE.open("a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if new_file:
            w.writerow(["candle_time", "symbol", "close", "ema21", "band_hi", "band_lo", "band"])
        for s, i in hits:
            w.writerow([i["time"], s, i["close"], i["ema21"], i["band_hi"], i["band_lo"], i["band"]])


# ---------------------------------------------------------------- loop
def load_alerted():
    try:
        return set(json.loads(ALERTED_FILE.read_text()))
    except Exception:
        return set()


def scan(symbols, alerted, notify=True, max_age_min=None):
    t0 = time.time()
    data = fetch(symbols)
    hits = []
    now = datetime.now(IST)
    for s, df in data.items():
        ok, info = check(df)
        if ok and max_age_min is not None:
            age = (now - candle_end(df.index[-1].to_pydatetime())).total_seconds() / 60
            ok = age <= max_age_min
        if ok:
            key = f"{s}|{info['time']}"
            if key not in alerted:
                hits.append((s, info))
                alerted.add(key)
    stamp = datetime.now(IST).strftime("%H:%M:%S")
    print(f"[{stamp}] scanned {len(data)}/{len(symbols)} stocks in {time.time()-t0:.0f}s, "
          f"new signals: {len(hits)}")
    missing = sorted(set(symbols) - set(data))
    if missing:
        print("  no data for:", ", ".join(missing))
    if hits and notify:
        alert(hits)
    elif hits:
        for s, i in hits:
            print(f"  {s:12s} {i['time']}  close {i['close']}  21EMA {i['ema21']}  {i['band']}")
    ALERTED_FILE.write_text(json.dumps(sorted(alerted)[-5000:]))
    return hits


def market_open(now):
    if now.weekday() >= 5:
        return False
    o = now.replace(hour=MARKET_OPEN[0], minute=MARKET_OPEN[1], second=0, microsecond=0)
    c = now.replace(hour=MARKET_CLOSE[0], minute=MARKET_CLOSE[1] + 5, second=0, microsecond=0)
    return o <= now <= c


def main():
    if "--test-alerts" in sys.argv:
        ok = False
        if C.TELEGRAM_BOT_TOKEN and C.TELEGRAM_CHAT_ID:
            r = requests.post(f"https://api.telegram.org/bot{C.TELEGRAM_BOT_TOKEN}/sendMessage",
                              data={"chat_id": C.TELEGRAM_CHAT_ID,
                                    "text": "Nifty100 scanner: Telegram alerts are working."}, timeout=15)
            print("Telegram:", "sent" if r.ok else f"FAILED - {r.text}")
            ok = ok or r.ok
        else:
            print("Telegram: TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID not set")
        if C.EMAIL_FROM and C.EMAIL_APP_PASSWORD and C.EMAIL_TO:
            ok = email("Nifty100 scanner: test email", "Email alerts are working.") or ok
        else:
            print("Email: EMAIL_FROM / EMAIL_APP_PASSWORD / EMAIL_TO not set")
        sys.exit(0 if ok else 1)

    if "--test-email" in sys.argv:
        if not (C.EMAIL_FROM and C.EMAIL_APP_PASSWORD and C.EMAIL_TO):
            print("Fill EMAIL_FROM, EMAIL_APP_PASSWORD and EMAIL_TO in config.py first.")
        elif email("Nifty100 scanner: test email", "Email alerts are working."):
            print("Test email sent - check your inbox (and spam folder).")
        return

    symbols = load_symbols()
    if "--cloud" in sys.argv:
        # GitHub Actions: one scan, alerts by email/Telegram only, fresh candles only
        C.WINDOWS_POPUP = C.BEEP = False
        if not (C.EMAIL_FROM and C.EMAIL_APP_PASSWORD and C.EMAIL_TO) and not C.TELEGRAM_BOT_TOKEN:
            print("WARNING: no email/Telegram secrets set - alerts will only appear in this log.")
        scan(symbols, load_alerted(), max_age_min=C.CLOUD_MAX_SIGNAL_AGE_MIN)
        return

    if "--once" in sys.argv:
        scan(symbols, set(), notify="--alert" in sys.argv)
        return

    alerted = load_alerted()
    print("Scanner running. Press Ctrl+C to stop.")
    scan(symbols, alerted)  # first scan right away
    while True:
        time.sleep(C.SCAN_EVERY_MIN * 60)
        now = datetime.now(IST)
        if market_open(now):
            scan(symbols, alerted)
        else:
            print(f"[{now:%H:%M}] market closed, waiting...", end="\r")


if __name__ == "__main__":
    main()
