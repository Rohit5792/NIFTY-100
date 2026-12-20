# ---------------- SETUP SETTINGS ----------------
TIMEFRAME = "1h"          # 1 hour candles
FAST_EMA = 21             # signal EMA: alert when candle closes above this
BAND_EMA = 50             # 50 EMA band (EMA of High and EMA of Low)

# True  = alert only on a FRESH cross (previous candle closed below/at 21 EMA, this one closed above)
# False = alert on every candle that closes above 21 EMA
FRESH_CROSS_ONLY = True

# True = also require the close to be above the 50 EMA band top (stronger trend filter)
REQUIRE_ABOVE_50_BAND = False

# How often to scan (minutes). Signals only change when a 1h candle closes,
# so the script also scans right after each hourly close automatically.
SCAN_EVERY_MIN = 5

# ---------------- ALERTS ----------------
WINDOWS_POPUP = True
BEEP = True

# ---------------- PASSWORDS / SECRETS ----------------
# NEVER type passwords in this file (it is uploaded to GitHub).
#  - On GitHub: add them under repo Settings -> Secrets and variables -> Actions.
#  - On your PC: put them in local_secrets.py (that file is never uploaded).
#
# EMAIL_APP_PASSWORD is a 16-letter Gmail "App password", NOT your normal password:
#   Google Account -> Security -> 2-Step Verification (turn on) -> App passwords -> create one
# Telegram (optional): create a bot with @BotFather, get chat id from @userinfobot.
import os

try:
    import local_secrets as _L
except ImportError:
    _L = None


def _secret(name):
    return os.getenv(name) or (getattr(_L, name, "") if _L else "")


EMAIL_FROM = _secret("EMAIL_FROM")                  # your gmail
EMAIL_APP_PASSWORD = _secret("EMAIL_APP_PASSWORD")  # 16-letter app password
EMAIL_TO = _secret("EMAIL_TO")                      # where alerts go; comma-separate for many
TELEGRAM_BOT_TOKEN = _secret("TELEGRAM_BOT_TOKEN")
TELEGRAM_CHAT_ID = _secret("TELEGRAM_CHAT_ID")
SMTP_SERVER = "smtp.gmail.com"
SMTP_PORT = 465

# Cloud mode: ignore signals on candles that closed longer ago than this (minutes),
# so a late or repeated run never sends old alerts.
CLOUD_MAX_SIGNAL_AGE_MIN = 120
