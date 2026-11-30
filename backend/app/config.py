"""Settings loaded once from environment variables (backend/.env locally, the Render dashboard in the cloud).

Every value has a safe default, so the backend starts with no keys at all. Missing keys switch the
matching feature to an offline fallback that the dashboard shows.
"""
import datetime as dt
import os
from dataclasses import dataclass, field
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BACKEND_DIR / ".env")


def _s(key, default=""):
    return os.environ.get(key, default).strip()


def _i(key, default):
    try:
        return int(_s(key, str(default)))
    except ValueError:
        return default


def _list(key, default):
    return [x.strip() for x in _s(key, default).split(",") if x.strip()]


@dataclass(frozen=True)
class Settings:
    # ---- machine
    machine_id: str = _s("MACHINE_ID", "AC-01")
    machine_name: str = _s("MACHINE_NAME", "Industrial Air Compressor")
    machine_location: str = _s("MACHINE_LOCATION", "")
    timezone: str = _s("TIMEZONE", "Asia/Kolkata")

    # ---- where sensor readings come from: "simulator" (digital twin inside this backend)
    # or "edge" (a Raspberry Pi posts readings to /api/edge/ingest)
    sensor_source: str = (_s("SENSOR_SOURCE", "simulator") or "simulator").lower()
    edge_device_token: str = _s("EDGE_DEVICE_TOKEN")
    edge_offline_seconds: int = _i("EDGE_OFFLINE_SECONDS", 15)

    # ---- web: the address of the web app (Vercel), used for CORS and for links in messages
    cors_origins: list = field(default_factory=lambda: _list("CORS_ORIGINS", ""))
    cors_origin_regex: str = _s("CORS_ORIGIN_REGEX")      # optional, for example https://.*\.vercel\.app
    dashboard_url: str = _s("DASHBOARD_URL")

    # ---- database: Neon PostgreSQL
    database_url: str = _s("DATABASE_URL")
    trend_keep_hours: int = _i("TREND_KEEP_HOURS", 48)

    # ---- owner, consent and the actions the agent may take on its own
    owner_name: str = _s("OWNER_NAME") or "Owner"
    owner_email: str = _s("OWNER_EMAIL")
    owner_phone: str = _s("OWNER_PHONE")
    owner_language: str = _s("OWNER_LANGUAGE", "en") or "en"
    self_fix_allowed: frozenset = field(default_factory=lambda: frozenset(
        _list("SELF_FIX_ALLOWED", "booster_fan,aux_oil_pump,main_fan,lower_pressure,reduce_speed")))
    work_hours: str = _s("WORK_HOURS", "09-19")
    bearing_hours_since_replacement: int = _i("BEARING_HOURS_SINCE_REPLACEMENT", 6000)
    verify_seconds: int = _i("VERIFY_SECONDS", 90)
    technician_reply_timeout_min: int = _i("TECHNICIAN_REPLY_TIMEOUT_MINUTES", 30)

    # ---- language model: Groq (OpenAI-compatible API)
    groq_api_key: str = _s("GROQ_API_KEY")
    groq_model: str = _s("GROQ_MODEL", "openai/gpt-oss-120b") or "openai/gpt-oss-120b"
    groq_base_url: str = _s("GROQ_BASE_URL", "https://api.groq.com/openai/v1").rstrip("/")
    llm_timeout: int = _i("LLM_TIMEOUT_SECONDS", 25)

    # ---- spare part search
    tavily_api_key: str = _s("TAVILY_API_KEY")

    # ---- email
    # Render's free plan blocks outgoing SMTP, so email goes through the Vercel function
    # frontend/api/send-email.js, which sends it with Gmail. Direct SMTP is used only without the relay.
    email_relay_url: str = _s("EMAIL_RELAY_URL")
    email_relay_secret: str = _s("EMAIL_RELAY_SECRET")
    smtp_host: str = _s("SMTP_HOST", "smtp.gmail.com")
    smtp_port: int = _i("SMTP_PORT", 587)
    smtp_user: str = _s("SMTP_USER")
    smtp_password: str = _s("SMTP_PASSWORD")
    email_from: str = _s("EMAIL_FROM") or _s("SMTP_USER")

    # ---- SMS
    sms_provider: str = (_s("SMS_PROVIDER", "none") or "none").lower()
    twilio_sid: str = _s("TWILIO_ACCOUNT_SID")
    twilio_token: str = _s("TWILIO_AUTH_TOKEN")
    twilio_from: str = _s("TWILIO_FROM")
    fast2sms_key: str = _s("FAST2SMS_API_KEY")

    @property
    def llm_enabled(self):
        return bool(self.groq_api_key and self.groq_model)

    @property
    def email_relay_enabled(self):
        return bool(self.email_relay_url and self.email_relay_secret)

    @property
    def email_enabled(self):
        return self.email_relay_enabled or bool(self.smtp_user and self.smtp_password)

    @property
    def sms_enabled(self):
        if self.sms_provider == "twilio":
            return bool(self.twilio_sid and self.twilio_token and self.twilio_from)
        if self.sms_provider == "fast2sms":
            return bool(self.fast2sms_key)
        return False

    @property
    def tz(self):
        try:
            return ZoneInfo(self.timezone)
        except Exception:  # noqa: BLE001 - unknown zone name: fall back to UTC
            return dt.timezone.utc

    def public(self):
        """What the dashboard may see. No keys or passwords."""
        return {
            "machine_id": self.machine_id, "machine_name": self.machine_name,
            "machine_location": self.machine_location, "owner_name": self.owner_name,
            "owner_language": self.owner_language, "self_fix_allowed": sorted(self.self_fix_allowed),
            "work_hours": self.work_hours, "timezone": self.timezone,
            "sensor_source": self.sensor_source,
            "database": "Neon PostgreSQL",
            "llm": f"Groq {self.groq_model}" if self.llm_enabled else "not configured",
            "parts_search": "internet (Tavily)" if self.tavily_api_key else "not configured",
            "email": "Gmail through the Vercel email function" if self.email_relay_enabled
            else "SMTP" if self.email_enabled else "not configured",
            "sms": self.sms_provider if self.sms_enabled else "not configured",
            "verify_seconds": self.verify_seconds,
            "technician_reply_timeout_min": self.technician_reply_timeout_min,
        }


settings = Settings()
if not settings.database_url:
    raise RuntimeError("DATABASE_URL is not set. Add the Neon PostgreSQL connection string to the environment.")


def local_now():
    """Current time in the factory's time zone (the cloud server runs on UTC)."""
    return dt.datetime.now(settings.tz)
