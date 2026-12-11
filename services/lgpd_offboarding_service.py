"""
M-One LGPD Offboarding Service (services/lgpd_offboarding_service.py)
Fluxo assistido de desligamento de colaborador em conformidade com a LGPD (Lei 13.709/2018):
Bloqueio imediato, eliminação de PII acessória, transferência de ativos, anonimização seletiva,
retenção legal (Art. 16), PII Scan (relacional + texto livre) e Relatório Situacional.
"""

from __future__ import annotations

import hashlib
import json
import logging
import secrets
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from database import db
from services.workshop_access_service import is_pg as _is_pg

logger = logging.getLogger(__name__)
_schema_ensured = False


def _exec(conn, sql: str, params: Tuple[Any, ...] = ()):
    if _is_pg(conn):
        sql = sql.replace("?", "%s")
    return conn.execute(sql, params)


def ensure_offboarding_schema(conn) -> None:
    """Garante a existência da tabela lgpd_offboarding_reports."""
    global _schema_ensured
    if _schema_ensured:
        return
    pg = _is_pg(conn)
    sql = """
    CREATE TABLE IF NOT EXISTS lgpd_offboarding_reports (
        id SERIAL PRIMARY KEY,
        target_user_id INTEGER NOT NULL,
        target_username_hash VARCHAR(64) NOT NULL,
        target_role VARCHAR(50),
        reason VARCHAR(120) DEFAULT 'Desligamento',
        transfer_to_user_id INTEGER,
        executed_by_user_id INTEGER NOT NULL,
        executed_by_username VARCHAR(80) NOT NULL,
        executed_at TIMESTAMP WITHOUT TIME ZONE DEFAULT CURRENT_TIMESTAMP,
        summary_json TEXT NOT NULL,
        pii_scan_json TEXT NOT NULL
    );
    """ if pg else """
    CREATE TABLE IF NOT EXISTS lgpd_offboarding_reports (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        target_user_id INTEGER NOT NULL,
        target_username_hash TEXT NOT NULL,
        target_role TEXT,
        reason TEXT DEFAULT 'Desligamento',
        transfer_to_user_id INTEGER,
        executed_by_user_id INTEGER NOT NULL,
        executed_by_username TEXT NOT NULL,
        executed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        summary_json TEXT NOT NULL,
        pii_scan_json TEXT NOT NULL
    );
    """
    conn.execute(sql)
    conn.commit()
    _schema_ensured = True


def _safe_count(conn, sql: str, params: Tuple[Any, ...] = ()) -> int:
    pg = _is_pg(conn)
    try:
        if pg:
            conn.execute("SAVEPOINT sp_lgpd_cnt")
        row = _exec(conn, sql, params).fetchone()
        if pg:
            conn.execute("RELEASE SAVEPOINT sp_lgpd_cnt")
        if not row:
            return 0
        return int(list(dict(row).values())[0] or 0)
    except Exception:
        if pg:
            try:
                conn.execute("ROLLBACK TO SAVEPOINT sp_lgpd_cnt")
            except Exception:
                pass
        return 0


def _safe_exec(conn, sql: str, params: Tuple[Any, ...] = ()) -> int:
    pg = _is_pg(conn)
    try:
        if pg:
            conn.execute("SAVEPOINT sp_lgpd_exec")
        cur = _exec(conn, sql, params)
        if pg:
            conn.execute("RELEASE SAVEPOINT sp_lgpd_exec")
        return int(getattr(cur, "rowcount", 0) or 0)
    except Exception as e:
        if pg:
            try:
                conn.execute("ROLLBACK TO SAVEPOINT sp_lgpd_exec")
            except Exception:
                pass
        logger.debug("LGPD offboarding optional exec notice: %s", e)
        return 0


def _scan_relational_links(conn, uid: int, uname: str) -> Dict[str, int]:
    """Mapeia vínculos por ID/username em todas as tabelas do M-One."""
    return {
        "workshop_access_rules": _safe_count(conn, "SELECT COUNT(*) FROM workshop_access_rules WHERE LOWER(username) = ?", (uname,)),
        "workshop_employees": _safe_count(conn, "SELECT COUNT(*) FROM workshop_employees WHERE user_id = ?", (uid,)),
        "workshop_schedules_open": _safe_count(
            conn,
            "SELECT COUNT(*) FROM workshop_schedules WHERE LOWER(seller_username) = ? AND status IN ('agendada', 'em_montagem')",
            (uname,),
        ),
        "workshop_schedules_total": _safe_count(conn, "SELECT COUNT(*) FROM workshop_schedules WHERE LOWER(seller_username) = ?", (uname,)),
        "whatsapp_monitored_lines": _safe_count(conn, "SELECT COUNT(*) FROM whatsapp_monitored_lines WHERE assigned_user_id = ?", (uid,)),
        "whatsapp_messages": _safe_count(conn, "SELECT COUNT(*) FROM whatsapp_messages WHERE seller_id = ?", (uid,)),
        "support_preferences": _safe_count(conn, "SELECT COUNT(*) FROM support_preferences WHERE user_id = ?", (uid,)),
        "support_tickets": _safe_count(conn, "SELECT COUNT(*) FROM support_tickets WHERE user_id = ?", (uid,)),
        "maj_employee_doc_links": _safe_count(conn, "SELECT COUNT(*) FROM maj_employee_doc_links WHERE LOWER(employee_key) = ?", (uname,)),
        "maj_employee_reports": _safe_count(conn, "SELECT COUNT(*) FROM maj_employee_reports WHERE user_id = ? OR LOWER(employee_key) = ?", (uid, uname)),
        "sales": _safe_count(conn, "SELECT COUNT(*) FROM sales WHERE created_by = ?", (uid,)),
        "imports": _safe_count(conn, "SELECT COUNT(*) FROM imports WHERE created_by = ?", (uid,)),
        "payments": _safe_count(conn, "SELECT COUNT(*) FROM payments WHERE created_by = ?", (uid,)),
        "fiscal_batches": _safe_count(conn, "SELECT COUNT(*) FROM fiscal_batches WHERE LOWER(created_by) = ?", (uname,)),
        "fiscal_simulations": _safe_count(conn, "SELECT COUNT(*) FROM fiscal_simulations WHERE LOWER(created_by) = ?", (uname,)),
        "freight_quotes": _safe_count(conn, "SELECT COUNT(*) FROM freight_quotes WHERE created_by = ?", (uid,)),
        "mpay_transactions": _safe_count(conn, "SELECT COUNT(*) FROM mpay_transactions WHERE LOWER(created_by) = ?", (uname,)),
        "stock_audits": _safe_count(conn, "SELECT COUNT(*) FROM stock_audits WHERE started_by = ?", (uid,)),
        "audit_log": _safe_count(conn, "SELECT COUNT(*) FROM audit_log WHERE user_id = ?", (uid,)),
    }


def _scan_free_text_pii(conn, name: str, uname: str, phone: str) -> List[Dict[str, Any]]:
    """Varre menções em texto livre por telefone pessoal, nome completo ou @username."""
    terms: List[Tuple[str, str]] = []
    if phone and len(phone) >= 8:
        terms.append(("telefone", phone))
    if uname and len(uname) >= 3 and not uname.startswith("desligado_"):
        terms.append(("username", f"@{uname}"))
    if name and len(name) >= 4 and not name.startswith("Colaborador Desligado"):
        terms.append(("nome", name))

    targets = [
        ("workshop_schedules", "notes", "Observações de Agendamentos"),
        ("audit_log", "detail", "Trilha de Auditoria"),
        ("maj_employee_reports", "answers_json", "Respostas de Relatórios"),
        ("payments", "description", "Descrições de Pagamentos"),
        ("imports", "notes", "Notas de Importação"),
    ]
    findings: List[Dict[str, Any]] = []
    like_op = "ILIKE" if _is_pg(conn) else "LIKE"
    for tbl, col, label in targets:
        matched_types: List[str] = []
        total_hits = 0
        for kind, term in terms:
            cnt = _safe_count(conn, f"SELECT COUNT(*) FROM {tbl} WHERE {col} {like_op} ?", (f"%{term}%",))
            if cnt > 0:
                matched_types.append(kind)
                total_hits += cnt
        if total_hits > 0:
            findings.append({
                "table": tbl,
                "column": col,
                "label": label,
                "matches": total_hits,
                "matched_terms": matched_types,
            })
    return findings


def preview_offboarding(target_uid: int) -> Dict[str, Any]:
    """Executa pré-diagnóstico de vínculos, ativos transferíveis e PII Scan antes do desligamento."""
    with db() as conn:
        ensure_offboarding_schema(conn)
        row = _exec(conn, "SELECT id, name, username, role, phone, active FROM users WHERE id = ?", (target_uid,)).fetchone()
        if not row:
            raise ValueError("Colaborador não encontrado.")
        u = dict(row)
        uname = (u.get("username") or "").strip().lower()
        name = (u.get("name") or "").strip()
        phone = (u.get("phone") or "").strip()

        rel = _scan_relational_links(conn, target_uid, uname)
        free_text = _scan_free_text_pii(conn, name, uname, phone)

        dest_rows = _exec(
            conn,
            "SELECT id, name, username, role FROM users WHERE id != ? AND active = TRUE ORDER BY name ASC",
            (target_uid,),
        ).fetchall()
        transfer_candidates = [dict(r) for r in dest_rows]

    return {
        "user": {
            "id": u["id"],
            "name": name,
            "username": uname,
            "role": u.get("role"),
            "has_phone": bool(phone),
            "active": bool(u.get("active")),
        },
        "relational_links": rel,
        "free_text_findings": free_text,
        "transfer_candidates": transfer_candidates,
    }


def execute_offboarding(
    target_uid: int,
    executor: Dict[str, Any],
    transfer_to_uid: Optional[int] = None,
    reason: str = "Desligamento",
) -> Dict[str, Any]:
    """Executa o fluxo híbrido LGPD completo e grava o Relatório Situacional de Desligamento."""
    if int(target_uid) == int(executor.get("id") or 0):
        raise ValueError("Você não pode desligar a sua própria conta logada.")

    reason_clean = (reason or "Desligamento").strip()[:120] or "Desligamento"
    with db() as conn:
        ensure_offboarding_schema(conn)
        row = _exec(conn, "SELECT id, name, username, role, phone, active FROM users WHERE id = ?", (target_uid,)).fetchone()
        if not row:
            raise ValueError("Colaborador não encontrado.")
        u = dict(row)
        old_name = (u.get("name") or "").strip()
        old_uname = (u.get("username") or "").strip().lower()
        old_phone = (u.get("phone") or "").strip()
        target_hash = hashlib.sha256(f"{target_uid}:{old_uname}".encode("utf-8")).hexdigest()

        dest_user = None
        if transfer_to_uid:
            drow = _exec(
                conn,
                "SELECT id, name, username FROM users WHERE id = ? AND active = TRUE",
                (int(transfer_to_uid),),
            ).fetchone()
            if not drow:
                raise ValueError("Colaborador destino para transferência não encontrado ou inativo.")
            dest_user = dict(drow)

        pre_links = _scan_relational_links(conn, target_uid, old_uname)
        pre_text = _scan_free_text_pii(conn, old_name, old_uname, old_phone)

        # 1. Bloqueio & Revogação imediata
        from routes.helpers import hash_password
        random_pw = hash_password(secrets.token_urlsafe(32))
        _safe_exec(conn, "DELETE FROM workshop_access_rules WHERE LOWER(username) = ?", (old_uname,))
        _safe_exec(conn, "UPDATE workshop_employees SET is_active = FALSE WHERE user_id = ?", (target_uid,))

        # 2. Eliminação de PII acessória (Art. 15)
        del_prefs = _safe_exec(conn, "DELETE FROM support_preferences WHERE user_id = ?", (target_uid,))
        del_docs = _safe_exec(conn, "DELETE FROM maj_employee_doc_links WHERE LOWER(employee_key) = ?", (old_uname,))

        # 3. Transferência de ativos operacionais em aberto
        transferred_schedules = 0
        transferred_lines = 0
        if dest_user:
            transferred_schedules = _safe_exec(
                conn,
                "UPDATE workshop_schedules SET seller_username = ?, seller_name = ? WHERE LOWER(seller_username) = ? AND status IN ('agendada', 'em_montagem')",
                (dest_user["username"].lower(), dest_user["name"], old_uname),
            )
            transferred_lines = _safe_exec(
                conn,
                "UPDATE whatsapp_monitored_lines SET assigned_user_id = ?, assigned_seller_name = ? WHERE assigned_user_id = ?",
                (dest_user["id"], dest_user["name"], target_uid),
            )
        else:
            _safe_exec(
                conn,
                "UPDATE whatsapp_monitored_lines SET assigned_user_id = NULL, assigned_seller_name = NULL WHERE assigned_user_id = ?",
                (target_uid,),
            )

        # 4. Anonimização seletiva (Art. 5º, XI / Art. 12)
        anon_name = f"Colaborador Desligado #{target_uid}"
        anon_uname = f"desligado_{target_uid}_{target_hash[:6]}"
        _exec(
            conn,
            "UPDATE users SET active = FALSE, password_hash = ?, custom_permissions = '{}', phone = NULL, name = ?, username = ? WHERE id = ?",
            (random_pw, anon_name, anon_uname, target_uid),
        )
        anon_wpp_msgs = _safe_exec(conn, "UPDATE whatsapp_messages SET seller_name = ? WHERE seller_id = ?", (anon_name, target_uid))
        anon_audits = _safe_exec(conn, "UPDATE stock_audits SET started_by_name = ? WHERE started_by = ?", (anon_name, target_uid))

        # 5. Pós-scan para auditoria residual
        post_text = _scan_free_text_pii(conn, old_name, old_uname, old_phone)

        summary = {
            "target_user_id": target_uid,
            "target_role": u.get("role"),
            "anonymized_identifier": anon_uname,
            "reason": reason_clean,
            "executed_at": datetime.now().isoformat(timespec="seconds"),
            "executed_by": executor.get("username"),
            "revoked_access": {
                "login_blocked": True,
                "password_rotated": True,
                "custom_permissions_cleared": True,
                "workshop_access_rules_removed": pre_links["workshop_access_rules"],
                "workshop_employees_deactivated": pre_links["workshop_employees"],
            },
            "eliminated_pii": {
                "personal_phone_cleared": bool(old_phone),
                "support_preferences_deleted": del_prefs,
                "employee_doc_links_deleted": del_docs,
            },
            "transferred_assets": {
                "destination_user": dest_user["username"] if dest_user else None,
                "open_workshop_schedules": transferred_schedules,
                "whatsapp_monitored_lines": transferred_lines,
            },
            "anonymized_records": {
                "users_profile": 1,
                "whatsapp_messages_seller_name": anon_wpp_msgs,
                "stock_audits_started_by_name": anon_audits,
            },
            "retained_legal_art16": {
                "sales": pre_links["sales"],
                "imports": pre_links["imports"],
                "payments": pre_links["payments"],
                "fiscal_batches": pre_links["fiscal_batches"],
                "fiscal_simulations": pre_links["fiscal_simulations"],
                "freight_quotes": pre_links["freight_quotes"],
                "mpay_transactions": pre_links["mpay_transactions"],
                "maj_employee_reports": pre_links["maj_employee_reports"],
                "support_tickets": pre_links["support_tickets"],
                "audit_log": pre_links["audit_log"],
                "legal_basis": "Art. 16, I e IV da LGPD (obrigações fiscais/tributárias 5 anos, trabalhistas 2-5 anos e trilha de auditoria).",
            },
        }
        pii_scan = {
            "pre_scan_links": pre_links,
            "pre_scan_free_text": pre_text,
            "post_scan_free_text_residual": post_text,
        }

        returning = " RETURNING id" if _is_pg(conn) else ""
        cur = _exec(
            conn,
            f"""
            INSERT INTO lgpd_offboarding_reports (
                target_user_id, target_username_hash, target_role, reason,
                transfer_to_user_id, executed_by_user_id, executed_by_username,
                summary_json, pii_scan_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?){returning}
            """,
            (
                target_uid,
                target_hash,
                u.get("role"),
                reason_clean,
                dest_user["id"] if dest_user else None,
                int(executor.get("id") or 0),
                (executor.get("username") or "admin").strip().lower(),
                json.dumps(summary, ensure_ascii=False),
                json.dumps(pii_scan, ensure_ascii=False),
            ),
        )
        rep_id = dict(cur.fetchone())["id"] if _is_pg(conn) else cur.lastrowid
        conn.commit()
        return get_offboarding_report(int(rep_id)) or {"id": rep_id, "summary": summary, "pii_scan": pii_scan}


def _decode_report(row_dict: Dict[str, Any]) -> Dict[str, Any]:
    row_dict["summary"] = json.loads(row_dict.get("summary_json") or "{}")
    row_dict["pii_scan"] = json.loads(row_dict.get("pii_scan_json") or "{}")
    if hasattr(row_dict.get("executed_at"), "isoformat"):
        row_dict["executed_at"] = row_dict["executed_at"].isoformat(timespec="seconds")
    return row_dict


def list_offboarding_reports(limit: int = 50) -> List[Dict[str, Any]]:
    """Lista relatórios situacionais de desligamento LGPD gravados."""
    with db() as conn:
        ensure_offboarding_schema(conn)
        rows = _exec(
            conn,
            "SELECT * FROM lgpd_offboarding_reports ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [_decode_report(dict(r)) for r in rows]


def get_offboarding_report(report_id: int) -> Optional[Dict[str, Any]]:
    """Recupera um Relatório Situacional LGPD pelo ID."""
    with db() as conn:
        ensure_offboarding_schema(conn)
        row = _exec(conn, "SELECT * FROM lgpd_offboarding_reports WHERE id = ?", (report_id,)).fetchone()
        return _decode_report(dict(row)) if row else None
