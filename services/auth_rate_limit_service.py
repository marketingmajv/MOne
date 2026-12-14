"""
M-One Auth Rate Limit Service (services/auth_rate_limit_service.py)
Proteção atômica contra força bruta no PostgreSQL:
- Contagem por conta (username) + IP confiável (não confia no 1º item forjável de X-Forwarded-For)
- Agrupamento de IPv6 por prefixo /64
- Incremento atômico pré-verificação (elimina race condition / TOCTOU em rajadas paralelas)
"""

from __future__ import annotations

import ipaddress
import logging
from datetime import datetime, timedelta
from typing import Any, Optional, Tuple

from database import db
from services.workshop_access_service import is_pg

logger = logging.getLogger(__name__)

MAX_USER_ATTEMPTS = 5
MAX_IP_ATTEMPTS = 10
LOCKOUT_WINDOW_SECONDS = 900  # 15 minutos
_schema_ensured = False


def ensure_rate_limit_schema(conn) -> None:
    global _schema_ensured
    if _schema_ensured:
        return
    pg = is_pg(conn)
    sql = """
    CREATE TABLE IF NOT EXISTS auth_login_attempts (
        bucket_key VARCHAR(160) PRIMARY KEY,
        attempts INTEGER NOT NULL DEFAULT 0,
        window_start TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP
    );
    """ if pg else """
    CREATE TABLE IF NOT EXISTS auth_login_attempts (
        bucket_key TEXT PRIMARY KEY,
        attempts INTEGER NOT NULL DEFAULT 0,
        window_start TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
    );
    """
    conn.execute(sql)
    conn.commit()
    _schema_ensured = True


def normalize_client_ip(request_obj: Any) -> str:
    """Extrai IP confiável do proxy reverso (último hop confiável) e agrupa IPv6 em /64."""
    xff = (request_obj.headers.get("X-Forwarded-For") or "").strip()
    if xff:
        parts = [p.strip() for p in xff.split(",") if p.strip()]
        # Proxy reverso confiável (Render/Nginx) acrescenta o IP real ao final da cadeia
        raw_ip = parts[-1] if parts else (request_obj.remote_addr or "127.0.0.1")
    else:
        raw_ip = request_obj.remote_addr or "127.0.0.1"

    try:
        ip_obj = ipaddress.ip_address(raw_ip)
        if ip_obj.version == 6:
            net = ipaddress.ip_network(f"{ip_obj}/64", strict=False)
            return str(net)
        return str(ip_obj)
    except ValueError:
        return "invalid_ip"


def _atomic_bump_and_check(conn, bucket_key: str, max_attempts: int) -> Tuple[bool, int]:
    """Incrementa atomicamente no PostgreSQL/SQLite e retorna (is_blocked, wait_seconds)."""
    now = datetime.utcnow()
    cutoff = now - timedelta(seconds=LOCKOUT_WINDOW_SECONDS)
    pg = is_pg(conn)

    if pg:
        row = conn.execute(
            """
            INSERT INTO auth_login_attempts (bucket_key, attempts, window_start)
            VALUES (%s, 1, %s)
            ON CONFLICT (bucket_key) DO UPDATE SET
                attempts = CASE
                    WHEN auth_login_attempts.window_start < %s THEN 1
                    ELSE auth_login_attempts.attempts + 1
                END,
                window_start = CASE
                    WHEN auth_login_attempts.window_start < %s THEN %s
                    ELSE auth_login_attempts.window_start
                END
            RETURNING attempts, window_start
            """,
            (bucket_key, now, cutoff, cutoff, now),
        ).fetchone()
        attempts = int(row["attempts"])
        wstart = row["window_start"]
    else:
        existing = conn.execute(
            "SELECT attempts, window_start FROM auth_login_attempts WHERE bucket_key = ?",
            (bucket_key,),
        ).fetchone()
        if not existing:
            conn.execute(
                "INSERT INTO auth_login_attempts (bucket_key, attempts, window_start) VALUES (?, 1, ?)",
                (bucket_key, now.isoformat()),
            )
            attempts, wstart = 1, now
        else:
            wstart = datetime.fromisoformat(str(existing["window_start"]))
            if wstart < cutoff:
                attempts, wstart = 1, now
                conn.execute(
                    "UPDATE auth_login_attempts SET attempts = 1, window_start = ? WHERE bucket_key = ?",
                    (now.isoformat(), bucket_key),
                )
            else:
                attempts = int(existing["attempts"]) + 1
                conn.execute(
                    "UPDATE auth_login_attempts SET attempts = ? WHERE bucket_key = ?",
                    (attempts, bucket_key),
                )

    if attempts > max_attempts:
        elapsed = max(0, int((now - wstart).total_seconds()))
        return True, max(1, LOCKOUT_WINDOW_SECONDS - elapsed)
    return False, 0


def consume_login_attempt(username: str, client_ip: str) -> Tuple[bool, int]:
    """Reserva atomicamente uma tentativa para (username, IP). Bloqueia se exceder qualquer limite."""
    uname_clean = (username or "").strip().lower()[:80]
    ip_clean = (client_ip or "127.0.0.1").strip()[:64]
    with db() as conn:
        ensure_rate_limit_schema(conn)
        ip_blocked, ip_wait = _atomic_bump_and_check(conn, f"ip:{ip_clean}", MAX_IP_ATTEMPTS)
        user_blocked, user_wait = (False, 0)
        if uname_clean:
            user_blocked, user_wait = _atomic_bump_and_check(conn, f"user:{uname_clean}", MAX_USER_ATTEMPTS)
        conn.commit()
    if user_blocked or ip_blocked:
        return True, max(user_wait, ip_wait)
    return False, 0


def clear_login_attempts(username: str, client_ip: str) -> None:
    """Limpa os contadores após autenticação bem-sucedida."""
    uname_clean = (username or "").strip().lower()[:80]
    ip_clean = (client_ip or "127.0.0.1").strip()[:64]
    with db() as conn:
        ensure_rate_limit_schema(conn)
        ph = "%s" if is_pg(conn) else "?"
        conn.execute(f"DELETE FROM auth_login_attempts WHERE bucket_key = {ph}", (f"ip:{ip_clean}",))
        if uname_clean:
            conn.execute(f"DELETE FROM auth_login_attempts WHERE bucket_key = {ph}", (f"user:{uname_clean}",))
        conn.commit()
