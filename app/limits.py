"""Persistent request and token limits for paid LLM calls.

Limits are shared by every process that uses the same NFL_STATE_DIR. If the state
cannot be read or written, chat is refused rather than running without a limit.
"""
import hashlib
import os
import sqlite3
import time
from contextlib import contextmanager
from datetime import datetime, timezone

from app.config import STATE_DIR

DEFAULTS = {
    "NFL_CHAT_PER_MINUTE": 5,               # one client
    "NFL_CHAT_GLOBAL_PER_MINUTE": 20,       # everyone
    "NFL_CHAT_DAILY_LIMIT": 200,            # everyone, UTC day
    "NFL_LLM_DAILY_TOKEN_LIMIT": 500_000,   # everyone, UTC day
    "NFL_LLM_MAX_OUTPUT_TOKENS": 4000,      # one provider call
    "NFL_EVREN_RPM_LIMIT": 10,              # conservative RPM cap for Evren AI
    "NFL_EVREN_DAILY_TOKEN_LIMIT": 250_000, # daily token budget for Evren AI
    "NFL_NVIDIA_RPM_LIMIT": 35,             # conservative RPM cap (<40 RPM NVIDIA NIM free tier)
    "NFL_NVIDIA_DAILY_TOKEN_LIMIT": 500_000,# daily token budget for NVIDIA NIM
}


class LimitExceeded(RuntimeError):
    """The message is safe to show to the user."""


def setting(name):
    raw = os.environ.get(name, "").strip()
    try:
        value = int(raw) if raw else DEFAULTS[name]
    except ValueError:
        raise LimitExceeded(f"{name} geçersiz; sohbet güvenlik için kapalı.") from None
    if value < 1:
        raise LimitExceeded(f"{name} en az 1 olmalıdır; sohbet güvenlik için kapalı.")
    return value


def _today():
    return datetime.now(timezone.utc).date().isoformat()


@contextmanager
def _transaction():
    con = None
    try:
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        con = sqlite3.connect(STATE_DIR / "usage.sqlite", timeout=10, isolation_level=None)
        con.execute("BEGIN IMMEDIATE")
        con.execute("CREATE TABLE IF NOT EXISTS requests (at REAL NOT NULL, client TEXT NOT NULL)")
        con.execute("CREATE TABLE IF NOT EXISTS daily "
                    "(day TEXT PRIMARY KEY, chats INTEGER NOT NULL, tokens INTEGER NOT NULL)")
        con.execute("CREATE TABLE IF NOT EXISTS provider_requests "
                    "(provider TEXT NOT NULL, at REAL NOT NULL)")
        con.execute("CREATE TABLE IF NOT EXISTS provider_usage "
                    "(provider TEXT NOT NULL, day TEXT NOT NULL, calls INTEGER NOT NULL, "
                    "tokens INTEGER NOT NULL, cooldown_until REAL NOT NULL DEFAULT 0, "
                    "last_error TEXT NOT NULL DEFAULT '', PRIMARY KEY (provider, day))")
        yield con
        con.execute("COMMIT")
    except (OSError, sqlite3.Error) as exc:
        raise LimitExceeded("Kullanım sınırı kaydına erişilemiyor; sohbet geçici olarak kapalı.") from exc
    finally:
        if con is not None:
            con.close()  # Rolls back an unfinished transaction.


def register_chat(client_id):
    client = hashlib.sha256(str(client_id).encode()).hexdigest()[:24]
    per_client, per_minute = setting("NFL_CHAT_PER_MINUTE"), setting("NFL_CHAT_GLOBAL_PER_MINUTE")
    per_day = setting("NFL_CHAT_DAILY_LIMIT")
    now, day = time.time(), _today()
    with _transaction() as con:
        con.execute("DELETE FROM requests WHERE at <= ?", [now - 60])
        con.execute("INSERT OR IGNORE INTO daily VALUES (?, 0, 0)", [day])
        own = con.execute("SELECT count(*) FROM requests WHERE client = ?", [client]).fetchone()[0]
        everyone = con.execute("SELECT count(*) FROM requests").fetchone()[0]
        chats = con.execute("SELECT chats FROM daily WHERE day = ?", [day]).fetchone()[0]
        if own >= per_client or everyone >= per_minute:
            raise LimitExceeded("Çok sık soru gönderildi. Bir dakika sonra tekrar deneyin.")
        if chats >= per_day:
            raise LimitExceeded("Günlük soru sınırına ulaşıldı. Yarın tekrar deneyin.")
        con.execute("INSERT INTO requests VALUES (?, ?)", [now, client])
        con.execute("UPDATE daily SET chats = chats + 1 WHERE day = ?", [day])


def reserve_tokens(payload_bytes):
    """Reserve a conservative estimate before a call, so parallel calls cannot overspend."""
    amount = payload_bytes // 2 + setting("NFL_LLM_MAX_OUTPUT_TOKENS")
    limit, day = setting("NFL_LLM_DAILY_TOKEN_LIMIT"), _today()
    with _transaction() as con:
        con.execute("INSERT OR IGNORE INTO daily VALUES (?, 0, 0)", [day])
        used = con.execute("SELECT tokens FROM daily WHERE day = ?", [day]).fetchone()[0]
        if used + amount > limit:
            raise LimitExceeded("Günlük yapay zekâ kullanım bütçesi doldu. Yarın tekrar deneyin.")
        con.execute("UPDATE daily SET tokens = tokens + ? WHERE day = ?", [amount, day])
    return day, amount


def settle_tokens(reservation, actual):
    """Replace the reservation with reported usage; keep it when usage is unknown."""
    if isinstance(actual, bool) or not isinstance(actual, int) or actual < 0:
        return
    day, amount = reservation
    with _transaction() as con:
        con.execute("UPDATE daily SET tokens = max(0, tokens + ?) WHERE day = ?", [actual - amount, day])


def provider_available(provider_name, rpm_limit, daily_token_limit):
    """Check whether a specific provider is within its RPM, daily token, and cooldown limits."""
    now, day = time.time(), _today()
    with _transaction() as con:
        con.execute("DELETE FROM provider_requests WHERE at <= ?", [now - 60])
        con.execute(
            "INSERT OR IGNORE INTO provider_usage (provider, day, calls, tokens, cooldown_until, last_error) "
            "VALUES (?, ?, 0, 0, 0, '')",
            [provider_name, day],
        )
        rpm_used = con.execute(
            "SELECT count(*) FROM provider_requests WHERE provider = ?", [provider_name]
        ).fetchone()[0]
        calls, tokens_used, cooldown_until, last_error = con.execute(
            "SELECT calls, tokens, cooldown_until, last_error FROM provider_usage "
            "WHERE provider = ? AND day = ?",
            [provider_name, day],
        ).fetchone()
    cooldown_left = max(0, int(cooldown_until - now))
    info = {
        "provider": provider_name,
        "rpm_used": int(rpm_used),
        "rpm_limit": int(rpm_limit),
        "calls_today": int(calls),
        "tokens_used": int(tokens_used),
        "daily_token_limit": int(daily_token_limit),
        "cooldown_remaining_s": cooldown_left,
        "last_error": last_error,
    }
    if cooldown_left > 0:
        return False, f"Soğuma/kota beklemesinde ({cooldown_left} sn kaldı)", info
    if rpm_used >= rpm_limit:
        return False, f"Dakikalık limit dolu ({rpm_used}/{rpm_limit} RPM)", info
    if tokens_used >= daily_token_limit:
        return False, f"Günlük token limiti dolu ({tokens_used:,}/{daily_token_limit:,})", info
    return True, "Hazır", info


def record_provider_call(provider_name, tokens=0):
    """Record one completed call and its token usage for a provider."""
    now, day = time.time(), _today()
    tok = tokens if (isinstance(tokens, int) and not isinstance(tokens, bool) and tokens > 0) else 0
    with _transaction() as con:
        con.execute("INSERT INTO provider_requests VALUES (?, ?)", [provider_name, now])
        con.execute(
            "INSERT OR IGNORE INTO provider_usage (provider, day, calls, tokens, cooldown_until, last_error) "
            "VALUES (?, ?, 0, 0, 0, '')",
            [provider_name, day],
        )
        con.execute(
            "UPDATE provider_usage SET calls = calls + 1, tokens = tokens + ? "
            "WHERE provider = ? AND day = ?",
            [tok, provider_name, day],
        )


def mark_provider_exhausted(provider_name, cooldown_seconds=60, reason="Kota/hız limiti"):
    """Put a provider into cooldown after 402/429/5xx so traffic fails over immediately."""
    now, day = time.time(), _today()
    until = now + max(1, int(cooldown_seconds))
    with _transaction() as con:
        con.execute(
            "INSERT OR IGNORE INTO provider_usage (provider, day, calls, tokens, cooldown_until, last_error) "
            "VALUES (?, ?, 0, 0, 0, '')",
            [provider_name, day],
        )
        con.execute(
            "UPDATE provider_usage SET cooldown_until = max(cooldown_until, ?), last_error = ? "
            "WHERE provider = ? AND day = ?",
            [until, str(reason)[:300], provider_name, day],
        )


def provider_status_summary(providers):
    """Return live status dicts for each configured provider."""
    rows = []
    for p in providers:
        ok, status_text, info = provider_available(
            p["name"], p["rpm_limit"], p["daily_token_limit"]
        )
        rows.append({
            **info,
            "label": p["label"],
            "model": p["model"],
            "available": ok,
            "status": status_text,
        })
    return rows
