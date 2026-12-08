"""
M-One Persistent Media Storage Service (services/media_storage_service.py)
Armazena imagens otimizadas (.webp) diretamente no PostgreSQL (Supabase) para evitar perda
em discos efêmeros de containers (Render / Vercel).
Segregação estrita modular (< 500 linhas).
"""

from __future__ import annotations

import logging
from typing import Any, Optional, Tuple

from database import db

logger = logging.getLogger(__name__)

_media_table_ensured = False


def _is_pg(conn: Any) -> bool:
    return hasattr(conn, "conn") or type(conn).__name__ == "PGConnWrapper"


def ensure_media_table(conn: Any) -> None:
    """Garante a existência da tabela uploaded_media de forma idempotente."""
    global _media_table_ensured
    if _media_table_ensured:
        return
    pg = _is_pg(conn)
    blob_type = "BYTEA" if pg else "BLOB"
    conn.execute(f"""
        CREATE TABLE IF NOT EXISTS uploaded_media (
            filename TEXT PRIMARY KEY,
            mime_type TEXT NOT NULL DEFAULT 'image/webp',
            data {blob_type} NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
    """)
    conn.commit()
    _media_table_ensured = True


def save_media_bytes(filename: str, raw_bytes: bytes, mime_type: str = "image/webp") -> str:
    """Persiste bytes da imagem no banco e retorna a URL pública permanente."""
    clean_name = filename.strip().lstrip("/")
    with db() as conn:
        ensure_media_table(conn)
        if _is_pg(conn):
            import psycopg2
            conn.execute(
                """
                INSERT INTO uploaded_media (filename, mime_type, data)
                VALUES (%s, %s, %s)
                ON CONFLICT (filename) DO UPDATE
                SET mime_type = EXCLUDED.mime_type, data = EXCLUDED.data
                """,
                (clean_name, mime_type, psycopg2.Binary(raw_bytes)),
            )
        else:
            conn.execute(
                "INSERT OR REPLACE INTO uploaded_media (filename, mime_type, data) VALUES (?, ?, ?)",
                (clean_name, mime_type, raw_bytes),
            )
        conn.commit()
    return f"/media/products/{clean_name}"


def get_media_bytes(filename: str) -> Optional[Tuple[bytes, str]]:
    """Recupera (bytes, mime_type) de uma imagem persistida no banco."""
    clean_name = filename.strip().lstrip("/")
    if not clean_name or ".." in clean_name or "/" in clean_name:
        return None
    with db() as conn:
        ensure_media_table(conn)
        ph = "%s" if _is_pg(conn) else "?"
        row = conn.execute(
            f"SELECT data, mime_type FROM uploaded_media WHERE filename = {ph}",
            (clean_name,),
        ).fetchone()
        if not row:
            return None
        if isinstance(row, dict):
            data, mime = row.get("data"), row.get("mime_type")
        else:
            data, mime = row[0], row[1]
        if data is None:
            return None
        if isinstance(data, memoryview):
            data = data.tobytes()
        return bytes(data), str(mime or "image/webp")
