"""
M-One Workshop Access, Schema & Employees Service (services/workshop_access_service.py)
Gerencia schema, funcionários da oficina, cotas diárias/semanais, níveis de acesso e token Modo TV.
Segregação estrita modular (< 500 linhas).
"""

from __future__ import annotations

import secrets
from typing import Any, Dict, List, Optional

from database import db
from services.user_permission_service import SUPER_ADMINS

_workshop_schema_ensured = False

VALID_ACCESS_LEVELS = {"manager", "seller", "mechanic", "viewer"}
VALID_QUOTA_PERIODS = {"daily", "weekly"}


def is_pg(conn: Any) -> bool:
    return hasattr(conn, "conn") or type(conn).__name__ == "PGConnWrapper"


def exec_sql(conn: Any, sql: str, params: tuple = ()) -> Any:
    query = sql.replace("?", "%s") if is_pg(conn) else sql
    return conn.execute(query, params)


def row_to_dict(row: Any) -> Dict[str, Any]:
    return dict(row) if row is not None else {}


def ensure_workshop_schema(conn: Any) -> None:
    """Cria/atualiza tabelas da oficina e faz seed inicial idempotente."""
    global _workshop_schema_ensured
    if _workshop_schema_ensured:
        return

    pg = is_pg(conn)
    pk_def = "SERIAL PRIMARY KEY" if pg else "INTEGER PRIMARY KEY AUTOINCREMENT"
    bool_def = "BOOLEAN NOT NULL DEFAULT TRUE" if pg else "INTEGER NOT NULL DEFAULT 1"
    if_not_exists = "IF NOT EXISTS " if pg else ""

    conn.execute(f"""
        CREATE TABLE IF NOT EXISTS workshop_employees (
            id {pk_def},
            name TEXT NOT NULL,
            role_label TEXT NOT NULL DEFAULT 'Mecânico',
            user_id INTEGER,
            quota_period TEXT NOT NULL DEFAULT 'daily',
            daily_assembly_quota INTEGER NOT NULL DEFAULT 3,
            daily_revision_quota INTEGER NOT NULL DEFAULT 1,
            weekly_assembly_quota INTEGER NOT NULL DEFAULT 13,
            weekly_revision_quota INTEGER NOT NULL DEFAULT 4,
            is_active {bool_def},
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
    """)

    for col, col_def in [
        ("quota_period", "TEXT NOT NULL DEFAULT 'daily'"),
        ("daily_assembly_quota", "INTEGER NOT NULL DEFAULT 3"),
        ("daily_revision_quota", "INTEGER NOT NULL DEFAULT 1"),
    ]:
        try:
            conn.execute(f"ALTER TABLE workshop_employees ADD COLUMN {if_not_exists}{col} {col_def}")
        except Exception:
            if pg:
                try:
                    conn.rollback()
                except Exception:
                    pass

    conn.execute(f"""
        CREATE TABLE IF NOT EXISTS workshop_schedules (
            id {pk_def},
            service_type TEXT NOT NULL DEFAULT 'montagem',
            customer_name TEXT NOT NULL,
            customer_phone TEXT,
            order_number TEXT,
            vehicle_model TEXT NOT NULL,
            chassis TEXT,
            seller_username TEXT NOT NULL,
            seller_name TEXT NOT NULL,
            employee_id INTEGER,
            scheduled_assembly_date TEXT NOT NULL,
            scheduled_delivery_date TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'agendada',
            notes TEXT,
            created_by TEXT,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            completed_at TEXT
        )
    """)

    try:
        conn.execute(f"ALTER TABLE workshop_schedules ADD COLUMN {if_not_exists}gcal_event_id TEXT")
    except Exception:
        if pg:
            try:
                conn.rollback()
            except Exception:
                pass

    conn.execute("""
        CREATE TABLE IF NOT EXISTS workshop_access_rules (
            username TEXT PRIMARY KEY,
            access_level TEXT NOT NULL DEFAULT 'seller',
            updated_by TEXT,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
    """)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS workshop_settings (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        )
    """)

    for idx_sql in [
        "CREATE INDEX IF NOT EXISTS idx_ws_assembly_date ON workshop_schedules(scheduled_assembly_date)",
        "CREATE INDEX IF NOT EXISTS idx_ws_delivery_date ON workshop_schedules(scheduled_delivery_date)",
        "CREATE INDEX IF NOT EXISTS idx_ws_employee ON workshop_schedules(employee_id)",
        "CREATE INDEX IF NOT EXISTS idx_ws_seller ON workshop_schedules(seller_username)",
    ]:
        try:
            conn.execute(idx_sql)
        except Exception:
            if pg:
                try:
                    conn.rollback()
                except Exception:
                    pass

    try:
        col_sql = "ALTER TABLE workshop_schedules ADD COLUMN IF NOT EXISTS overflow_approved INTEGER NOT NULL DEFAULT 0" if pg else "ALTER TABLE workshop_schedules ADD COLUMN overflow_approved INTEGER NOT NULL DEFAULT 0"
        conn.execute(col_sql)
    except Exception:
        if pg:
            try:
                conn.rollback()
            except Exception:
                pass

    row = conn.execute("SELECT COUNT(*) AS total FROM workshop_employees").fetchone()
    total = row["total"] if isinstance(row, dict) else (row[0] if row else 0)
    if int(total or 0) == 0:
        for emp_name in ("Leandro", "Rafael"):
            exec_sql(
                conn,
                """
                INSERT INTO workshop_employees (
                    name, role_label, quota_period, daily_assembly_quota, daily_revision_quota,
                    weekly_assembly_quota, weekly_revision_quota
                ) VALUES (?, 'Mecânico', 'daily', 3, 1, 13, 4)
                """,
                (emp_name,),
            )

    ric = exec_sql(conn, "SELECT username FROM workshop_access_rules WHERE username = ?", ("ricardo",)).fetchone()
    if not ric:
        exec_sql(
            conn,
            "INSERT INTO workshop_access_rules (username, access_level, updated_by) VALUES (?, 'manager', 'system')",
            ("ricardo",),
        )

    tok = exec_sql(conn, "SELECT value FROM workshop_settings WHERE key = ?", ("tv_token",)).fetchone()
    if not tok:
        exec_sql(
            conn,
            "INSERT INTO workshop_settings (key, value) VALUES ('tv_token', ?)",
            (secrets.token_urlsafe(16),),
        )

    conn.commit()
    _workshop_schema_ensured = True


def get_tv_token() -> str:
    """Retorna o token atual do Painel Modo TV da Oficina."""
    with db() as conn:
        ensure_workshop_schema(conn)
        row = exec_sql(conn, "SELECT value FROM workshop_settings WHERE key = ?", ("tv_token",)).fetchone()
        return row_to_dict(row).get("value", "")


def rotate_tv_token() -> str:
    """Gera um novo token para o Painel Modo TV da Oficina."""
    new_token = secrets.token_urlsafe(16)
    with db() as conn:
        ensure_workshop_schema(conn)
        exec_sql(conn, "UPDATE workshop_settings SET value = ? WHERE key = 'tv_token'", (new_token,))
        conn.commit()
    return new_token


def get_user_workshop_level(user: Optional[Dict[str, Any]]) -> str:
    """Retorna o nível específico do usuário na oficina: manager | seller | mechanic | viewer."""
    if not user:
        return "viewer"
    uname = (user.get("username") or "").strip().lower()
    role = (user.get("role") or "").strip().lower()
    if uname in SUPER_ADMINS or role == "admin":
        return "manager"

    with db() as conn:
        ensure_workshop_schema(conn)
        row = exec_sql(conn, "SELECT access_level FROM workshop_access_rules WHERE username = ?", (uname,)).fetchone()
        if row:
            lvl = (row_to_dict(row).get("access_level") or "seller").strip().lower()
            if lvl in VALID_ACCESS_LEVELS:
                return lvl
    if role == "support":
        return "manager"
    return "seller" if role == "sales" else "viewer"


def is_workshop_manager(user: Optional[Dict[str, Any]]) -> bool:
    return get_user_workshop_level(user) == "manager"


def list_access_rules() -> List[Dict[str, Any]]:
    """Lista usuários ativos com seus níveis específicos na Agenda de Montagens."""
    with db() as conn:
        ensure_workshop_schema(conn)
        q = "SELECT id, name, username, role FROM users WHERE active IS TRUE ORDER BY name ASC" if is_pg(conn) else "SELECT id, name, username, role FROM users WHERE active = 1 ORDER BY name ASC"
        users_rows = conn.execute(q).fetchall()
        rules_rows = conn.execute("SELECT username, access_level FROM workshop_access_rules").fetchall()
        rules_map = {(row_to_dict(r)["username"] or "").lower(): row_to_dict(r)["access_level"] for r in rules_rows}

        result = []
        for u in users_rows:
            ud = row_to_dict(u)
            uname = (ud.get("username") or "").lower()
            role = (ud.get("role") or "").lower()
            if uname in SUPER_ADMINS or role == "admin" or uname.startswith("desligado_"):
                continue
            default_lvl = "manager" if role == "support" else ("seller" if role == "sales" else "viewer")
            lvl = rules_map.get(uname, default_lvl)
            result.append({
                "username": uname,
                "name": ud.get("name") or uname,
                "role": role,
                "access_level": lvl,
            })
        return result


def set_user_access_level(username: str, access_level: str, actor: Dict[str, Any]) -> Dict[str, Any]:
    """Define o nível de acesso específico de um usuário no módulo da oficina."""
    uname = (username or "").strip().lower()
    lvl = (access_level or "").strip().lower()
    if not uname or lvl not in VALID_ACCESS_LEVELS:
        raise ValueError("Usuário ou nível de acesso inválido.")

    with db() as conn:
        ensure_workshop_schema(conn)
        existing = exec_sql(conn, "SELECT username FROM workshop_access_rules WHERE username = ?", (uname,)).fetchone()
        if existing:
            exec_sql(
                conn,
                "UPDATE workshop_access_rules SET access_level = ?, updated_by = ?, updated_at = CURRENT_TIMESTAMP WHERE username = ?",
                (lvl, actor.get("username"), uname),
            )
        else:
            exec_sql(
                conn,
                "INSERT INTO workshop_access_rules (username, access_level, updated_by) VALUES (?, ?, ?)",
                (uname, lvl, actor.get("username")),
            )
        conn.commit()
    return {"username": uname, "access_level": lvl}


def _normalize_employee(d: Dict[str, Any]) -> Dict[str, Any]:
    d["is_active"] = bool(d.get("is_active"))
    period = (d.get("quota_period") or "daily").strip().lower()
    if period not in VALID_QUOTA_PERIODS:
        period = "daily"
    d["quota_period"] = period
    d["daily_assembly_quota"] = int(d.get("daily_assembly_quota") or 0)
    d["daily_revision_quota"] = int(d.get("daily_revision_quota") or 0)
    d["weekly_assembly_quota"] = int(d.get("weekly_assembly_quota") or 0)
    d["weekly_revision_quota"] = int(d.get("weekly_revision_quota") or 0)
    d["effective_daily_assembly"] = d["daily_assembly_quota"] if period == "daily" else (max(1, round(d["weekly_assembly_quota"] / 5)) if d["weekly_assembly_quota"] > 0 else 0)
    d["effective_daily_revision"] = d["daily_revision_quota"] if period == "daily" else (max(1, round(d["weekly_revision_quota"] / 5)) if d["weekly_revision_quota"] > 0 else 0)
    d["effective_weekly_assembly"] = (d["daily_assembly_quota"] * 5) if period == "daily" else d["weekly_assembly_quota"]
    d["effective_weekly_revision"] = (d["daily_revision_quota"] * 5) if period == "daily" else d["weekly_revision_quota"]
    return d


def list_employees(include_inactive: bool = False) -> List[Dict[str, Any]]:
    """Lista funcionários da oficina com suas cotas diárias/semanais."""
    with db() as conn:
        ensure_workshop_schema(conn)
        where = "" if include_inactive else ("WHERE is_active IS TRUE" if is_pg(conn) else "WHERE is_active = 1")
        rows = conn.execute(f"SELECT * FROM workshop_employees {where} ORDER BY is_active DESC, name ASC").fetchall()
        return [_normalize_employee(row_to_dict(r)) for r in rows]


def create_employee(data: Dict[str, Any]) -> Dict[str, Any]:
    """Cadastra novo funcionário da oficina com cota diária ou semanal."""
    name = (data.get("name") or "").strip()
    if not name:
        raise ValueError("Nome do funcionário é obrigatório.")
    role_label = (data.get("role_label") or "Mecânico").strip()
    period = (data.get("quota_period") or "daily").strip().lower()
    if period not in VALID_QUOTA_PERIODS:
        period = "daily"
    d_ass = max(0, int(data.get("daily_assembly_quota") or 0))
    d_rev = max(0, int(data.get("daily_revision_quota") or 0))
    w_ass = max(0, int(data.get("weekly_assembly_quota") or (d_ass * 5)))
    w_rev = max(0, int(data.get("weekly_revision_quota") or (d_rev * 5)))

    with db() as conn:
        ensure_workshop_schema(conn)
        returning = " RETURNING id" if is_pg(conn) else ""
        cur = exec_sql(
            conn,
            f"""
            INSERT INTO workshop_employees (
                name, role_label, quota_period, daily_assembly_quota, daily_revision_quota,
                weekly_assembly_quota, weekly_revision_quota
            ) VALUES (?, ?, ?, ?, ?, ?, ?){returning}
            """,
            (name, role_label, period, d_ass, d_rev, w_ass, w_rev),
        )
        emp_id = cur.lastrowid
        conn.commit()
        row = exec_sql(conn, "SELECT * FROM workshop_employees WHERE id = ?", (emp_id,)).fetchone()
        return _normalize_employee(row_to_dict(row))


def update_employee(emp_id: int, data: Dict[str, Any]) -> Dict[str, Any]:
    """Atualiza dados e cotas (diária ou semanal) de um funcionário."""
    with db() as conn:
        ensure_workshop_schema(conn)
        existing = exec_sql(conn, "SELECT * FROM workshop_employees WHERE id = ?", (emp_id,)).fetchone()
        if not existing:
            raise ValueError("Funcionário não encontrado.")
        curr = row_to_dict(existing)

        name = ((data.get("name") if "name" in data else curr["name"]) or "").strip()
        if not name:
            raise ValueError("Nome do funcionário não pode ficar vazio.")
        role_label = ((data.get("role_label") if "role_label" in data else curr["role_label"]) or "Mecânico").strip()
        period = (data.get("quota_period") or curr.get("quota_period") or "daily").strip().lower()
        if period not in VALID_QUOTA_PERIODS:
            period = "daily"

        d_ass = max(0, int(data.get("daily_assembly_quota", curr.get("daily_assembly_quota", 3)) or 0))
        d_rev = max(0, int(data.get("daily_revision_quota", curr.get("daily_revision_quota", 1)) or 0))
        w_ass = max(0, int(data.get("weekly_assembly_quota", curr.get("weekly_assembly_quota", 13)) or 0))
        w_rev = max(0, int(data.get("weekly_revision_quota", curr.get("weekly_revision_quota", 4)) or 0))

        is_active_val = data.get("is_active", curr["is_active"])
        active_bool = bool(is_active_val) if isinstance(is_active_val, bool) else str(is_active_val).lower() in ("1", "true", "sim")
        active_db = active_bool if is_pg(conn) else (1 if active_bool else 0)

        exec_sql(
            conn,
            """
            UPDATE workshop_employees
            SET name = ?, role_label = ?, quota_period = ?,
                daily_assembly_quota = ?, daily_revision_quota = ?,
                weekly_assembly_quota = ?, weekly_revision_quota = ?,
                is_active = ?, updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
            """,
            (name, role_label, period, d_ass, d_rev, w_ass, w_rev, active_db, emp_id),
        )
        conn.commit()
        row = exec_sql(conn, "SELECT * FROM workshop_employees WHERE id = ?", (emp_id,)).fetchone()
        return _normalize_employee(row_to_dict(row))
