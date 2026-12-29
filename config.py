# config.py
import os
from dotenv import load_dotenv

load_dotenv()

def _env_float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, str(default)))
    except Exception:
        return float(default)

def _env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except Exception:
        return int(default)

def _env_first(*names: str, default: str = "") -> str:
    """Nilai env pertama yang terisi (setelah strip) dari daftar nama.

    Dipakai untuk rename variabel: nama baru didahulukan, nama lama
    tetap dibaca sebagai fallback supaya .env lama tidak langsung rusak.
    """
    for name in names:
        value = os.getenv(name, "").strip()
        if value:
            return value
    return default

BOT_TOKEN = (os.getenv("TELEGRAM_API_TOKEN") or os.getenv("TELEGRAM_TOKEN") or "").strip()
CG_API_KEY = os.getenv("COINGECKO_API_KEY", "")
COINGECKO_API_KEY = CG_API_KEY

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.0-flash").strip() or "gemini-2.0-flash"
GEMINI_MODEL_ASK = os.getenv("GEMINI_MODEL_ASK", "gemini-2.0-flash").strip() or "gemini-2.0-flash"
GEMINI_ASK_PERSONA = (os.getenv("GEMINI_ASK_PERSONA", "analyst").strip() or "analyst").lower()
GEMINI_ASK_STYLE = (os.getenv("GEMINI_ASK_STYLE", "natural").strip() or "natural").lower()
GEMINI_ASK_TEMPERATURE = max(0.0, min(1.5, _env_float("GEMINI_ASK_TEMPERATURE", 0.6)))

# AI provider (OpenAI-compatible gateway: OpenRouter, Hollow, dll.)
# Nama baru AI_* didahulukan; OPENROUTER_* lama tetap dibaca sebagai
# fallback supaya .env lama di server tidak langsung rusak.
AI_API_KEY = _env_first("AI_API_KEY", "OPENROUTER_API_KEY")
AI_MODEL = _env_first("AI_MODEL", "OPENROUTER_MODEL", default="nvidia/nemotron-3-ultra-550b-a55b")
AI_BASE_URL = _env_first("AI_BASE_URL", "OPENROUTER_BASE_URL", default="https://openrouter.ai/api/v1/chat/completions")
# Alias legacy untuk kode lama yang masih mengimpor nama OPENROUTER_*.
OPENROUTER_API_KEY = AI_API_KEY
OPENROUTER_MODEL = AI_MODEL
OPENROUTER_BASE_URL = AI_BASE_URL
# Opsional: reasoning_effort untuk analisa /ai (low|medium|high|xhigh|max).
# Hanya dikirim bila diset — provider yang tidak mendukung (mis. OpenRouter
# memakai skema lain) tidak disentuh; gateway yang menolak parameternya
# di-retry sekali tanpa parameter ini. Kosong = perilaku lama.
AI_REASONING_EFFORT = os.getenv("AI_REASONING_EFFORT", "").strip().lower()
if AI_REASONING_EFFORT not in ("low", "medium", "high", "xhigh", "max"):
    AI_REASONING_EFFORT = ""

# Trading Signals Quant API (signals.x70.ai / roman-rr/trading-skills)
X70_SIGNALS_API_KEY = os.getenv("X70_SIGNALS_API_KEY", "").strip()
X70_SIGNALS_BASE_URL = os.getenv("X70_SIGNALS_BASE_URL", "https://signals.x70.ai").strip().rstrip("/")


ADMIN_ID = int(os.getenv("ADMIN_USER_ID", 0))

WHALE_ALERT_API_KEY = os.getenv("WHALE_ALERT_API_KEY", "").strip()

# Telethon Userbot Config
TELETHON_API_ID = _env_int("TELETHON_API_ID", 0)
TELETHON_API_HASH = os.getenv("TELETHON_API_HASH", "").strip()
TELETHON_SESSION_NAME = os.getenv("TELETHON_SESSION_NAME", "userbot").strip() or "userbot"
TELETHON_CHANNELS = os.getenv("TELETHON_CHANNELS", "marketfeed").strip() or "marketfeed"
TELETHON_FETCH_LIMIT = max(1, min(200, _env_int("TELETHON_FETCH_LIMIT", 50)))
TELETHON_POLL_SEC = max(15, min(3600, _env_int("TELETHON_POLL_SEC", 120)))
TELETHON_ENABLED = str(os.getenv("TELETHON_ENABLED", "1")).strip().lower() in ("1", "true", "yes", "y", "on")

# Aliases for Telethon
TELEGRAM_API_ID = TELETHON_API_ID
TELEGRAM_API_HASH = TELETHON_API_HASH
TELEGRAM_SESSION_NAME = TELETHON_SESSION_NAME
MARKETFEED_CHANNELS = TELETHON_CHANNELS

MARKETFEED_CONTEXT_MAX_ITEMS = max(1, min(30, _env_int("MARKETFEED_CONTEXT_MAX_ITEMS", 8)))
MARKETFEED_CONTEXT_MAX_AGE_HOURS = max(1, min(168, _env_int("MARKETFEED_CONTEXT_MAX_AGE_HOURS", 24)))

# Liquidation & Websockets
BINANCE_LIQ_WS_URL = os.getenv("BINANCE_LIQ_WS_URL", "wss://fstream.binance.com/ws/!forceOrder@arr")
LIQUIDATION_SYMBOLS = ["BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT", "DOGEUSDT", "XRPUSDT"]
PUMPPORTAL_WS_URL = os.getenv("PUMPPORTAL_WS_URL", "wss://pumpportal.fun/api/data")

if not BOT_TOKEN:
    raise ValueError("Token Telegram gak ketemu di file .env!")

# Database
DB_NAME = "crypto_bot.db"

# Alpha Token Graduation Radar Config
ALPHA_CHANNEL = os.getenv("ALPHA_CHANNEL", "@cekrego").strip() or "@cekrego"
ALPHA_SCANNER_ENABLED = str(os.getenv("ALPHA_SCANNER_ENABLED", "1")).strip().lower() in ("1", "true", "yes", "y", "on")

# ============================================================ OKX Trading
OKX_API_KEY = os.getenv("OKX_API_KEY", "").strip()
OKX_SECRET_KEY = os.getenv("OKX_SECRET_KEY", "").strip()
OKX_PASSPHRASE = os.getenv("OKX_PASSPHRASE", "").strip()
# SAFETY: default testnet. Set OKX_TESTNET=0 untuk live (harus disengaja).
DOT_DNS_HOST = os.getenv("DOT_DNS_HOST", "").strip()  # mis. dot.tiar.app (DoT 853)
OKX_TESTNET = str(os.getenv("OKX_TESTNET", "1")).strip().lower() in ("1", "true", "yes", "y", "on")
# Kill-switch kedua: order live cuma jalan kalau TRADING_LIVE_ENABLED=1
TRADING_LIVE_ENABLED = str(os.getenv("TRADING_LIVE_ENABLED", "0")).strip().lower() in ("1", "true", "yes", "y", "on")

# Risk limits (USDT) — dipakai bot/trading/risk.py
MAX_LOSS_PER_TRADE = _env_float("MAX_LOSS_PER_TRADE", 10.0)
DAILY_LOSS_LIMIT = _env_float("DAILY_LOSS_LIMIT", 30.0)
MAX_TRADES_PER_DAY = _env_int("MAX_TRADES_PER_DAY", 5)
MAX_LEVERAGE = _env_int("MAX_LEVERAGE", 3)
MIN_REWARD_RISK = _env_float("MIN_REWARD_RISK", 1.0)
DEFAULT_LEVERAGE = _env_int("DEFAULT_LEVERAGE", 2)
SCAN_MIN_TURNOVER_USD = _env_float("SCAN_MIN_TURNOVER_USD", 50_000_000.0)
TIMEMACHINE_REPLAYS = _env_int("TIMEMACHINE_REPLAYS", 10_000)

# --- Full-auto trading (default OFF; butuh AUTO_TRADING_ENABLED=1) ---
# Disetel untuk modal kecil (~$9): risk per trade $0.50, daily stop $2.
AUTO_TRADING_ENABLED = str(os.getenv("AUTO_TRADING_ENABLED", "0")).strip().lower() in ("1", "true", "yes", "y", "on")
AUTO_SYMBOLS = os.getenv("AUTO_SYMBOLS", "SOLUSDT,ETHUSDT").strip() or "SOLUSDT,ETHUSDT"
AUTO_MAX_LOSS_USDT = _env_float("AUTO_MAX_LOSS_USDT", 0.50)
AUTO_DAILY_LOSS_USDT = _env_float("AUTO_DAILY_LOSS_USDT", 2.0)
AUTO_MAX_TRADES_PER_DAY = _env_int("AUTO_MAX_TRADES_PER_DAY", 3)
AUTO_MAX_OPEN_POSITIONS = _env_int("AUTO_MAX_OPEN_POSITIONS", 1)
AUTO_TM_MIN_EDGE = _env_float("AUTO_TM_MIN_EDGE", 8.0)
AUTO_TM_MIN_FIRED = _env_int("AUTO_TM_MIN_FIRED", 3)
AUTO_MAX_HOLD_MIN = _env_int("AUTO_MAX_HOLD_MIN", 90)

