"""
M-One Upload Security Service (services/upload_security_service.py)
Validação defensiva de uploads por Magic Bytes (tipo real do arquivo) e limite máximo de tamanho.
"""

from __future__ import annotations

import os
from typing import Iterable, Set, Tuple


def detect_magic_kind(head: bytes, filename: str = "") -> str:
    """Identifica o tipo real do arquivo pelos magic bytes iniciais."""
    if not head:
        return "empty"
    if head.startswith(b"\xff\xd8\xff"):
        return "image"  # JPEG
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image"  # PNG
    if head.startswith(b"GIF87a") or head.startswith(b"GIF89a"):
        return "image"  # GIF
    if len(head) >= 12 and head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image"  # WEBP
    if head.startswith(b"%PDF-"):
        return "pdf"
    if head.startswith(b"PK\x03\x04"):
        return "ooxml"  # .docx / .xlsx / .zip
    if head.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
        return "ole2"   # .doc / .xls
    ext = os.path.splitext((filename or "").lower())[1]
    if ext in {".txt", ".csv"} and b"\x00" not in head:
        return "text"
    return "unknown"


def validate_upload_bytes(
    raw_bytes: bytes,
    filename: str,
    allowed_kinds: Iterable[str],
    max_mb: int = 15,
) -> Tuple[bool, str]:
    """Valida tamanho máximo e assinatura real (magic bytes) de um buffer em memória."""
    if not raw_bytes:
        return False, "Arquivo vazio."
    max_bytes = int(max_mb) * 1024 * 1024
    if len(raw_bytes) > max_bytes:
        return False, f"Arquivo excede o limite de {max_mb} MB."

    allowed: Set[str] = set(allowed_kinds)
    detected = detect_magic_kind(raw_bytes[:64], filename=filename)
    if detected not in allowed:
        return False, f"Tipo de arquivo inválido ou incompatível com o conteúdo real ({detected})."
    return True, "ok"


def validate_file_storage(
    file_obj,
    allowed_kinds: Iterable[str],
    max_mb: int = 15,
) -> Tuple[bool, str]:
    """Valida FileStorage do Flask sem carregar arquivos gigantes inteiros na memória."""
    if not file_obj or not getattr(file_obj, "filename", None):
        return False, "Nenhum arquivo selecionado."

    stream = file_obj.stream
    pos = stream.tell()
    stream.seek(0, os.SEEK_END)
    size = stream.tell()
    stream.seek(0)

    if size <= 0:
        stream.seek(pos)
        return False, "Arquivo vazio."
    max_bytes = int(max_mb) * 1024 * 1024
    if size > max_bytes:
        stream.seek(pos)
        return False, f"Arquivo excede o limite máximo permitido de {max_mb} MB."

    head = stream.read(64)
    stream.seek(0)
    allowed: Set[str] = set(allowed_kinds)
    detected = detect_magic_kind(head, filename=file_obj.filename or "")
    if detected not in allowed:
        return False, f"Conteúdo real do arquivo não permitido ({detected})."
    return True, "ok"
