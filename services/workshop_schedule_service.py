"""
M-One Workshop Schedule Service (services/workshop_schedule_service.py)
Regras de negócio, CRUD e cálculo de capacidade para a Agenda de Montagens e Entregas.
Segregação estrita modular (< 500 linhas).
"""

from __future__ import annotations

import logging
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional

from database import db
from services.user_permission_service import SUPER_ADMINS

logger = logging.getLogger(__name__)

_workshop_schema_ensured = False

VALID_SERVICE_TYPES = {"montagem", "revisao", "manutencao"}
VALID_STATUSES = {"agendada", "em_montagem", "concluida", "cancelada"}
WEEKDAY_LABELS = ["Segunda", "Terça", "Quarta", "Quinta", "Sexta", "Sábado"]


def _is_pg(conn: Any) -> bool:
    return hasattr(conn, "conn") or type(conn).__name__ == "PGConnWrapper"


def _exec(conn: Any, sql: str, params: tuple = ()) -> Any:
    pg = _is_pg(conn)
    query = sql.replace("?", "%s") if pg else sql
    return conn.execute(query, params)


def _row_to_dict(row: Any) -> Dict[str, Any]:
    if row is None:
        return {}
    return dict(row)


def is_workshop_manager(user: Optional[Dict[str, Any]]) -> bool:
    """Retorna True se o usuário tem poder de gerência na oficina."""
    if not user:
        return False
    uname = (user.get("username") or "").strip().lower()
    role = (user.get("role") or "").strip().lower()
    return uname in SUPER_ADMINS or role in ("admin", "support")


def ensure_workshop_schema(conn: Any) -> None:
    """Cria tabelas da oficina e faz seed inicial idempotente (Leandro e Rafael)."""
    global _workshop_schema_ensured
    if _workshop_schema_ensured:
        return

    pg = _is_pg(conn)
    pk_def = "SERIAL PRIMARY KEY" if pg else "INTEGER PRIMARY KEY AUTOINCREMENT"
    bool_def = "BOOLEAN NOT NULL DEFAULT TRUE" if pg else "INTEGER NOT NULL DEFAULT 1"

    conn.execute(f"""
        CREATE TABLE IF NOT EXISTS workshop_employees (
            id {pk_def},
            name TEXT NOT NULL,
            role_label TEXT NOT NULL DEFAULT 'Mecânico',
            user_id INTEGER,
            weekly_assembly_quota INTEGER NOT NULL DEFAULT 13,
            weekly_revision_quota INTEGER NOT NULL DEFAULT 4,
            is_active {bool_def},
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
    """)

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

    row = conn.execute("SELECT COUNT(*) AS total FROM workshop_employees").fetchone()
    total = row["total"] if isinstance(row, dict) else (row[0] if row else 0)
    if int(total or 0) == 0:
        for emp_name in ("Leandro", "Rafael"):
            _exec(
                conn,
                """
                INSERT INTO workshop_employees (name, role_label, weekly_assembly_quota, weekly_revision_quota)
                VALUES (?, 'Mecânico', 13, 4)
                """,
                (emp_name,),
            )

    conn.commit()
    _workshop_schema_ensured = True


def list_employees(include_inactive: bool = False) -> List[Dict[str, Any]]:
    """Lista funcionários da oficina com suas cotas semanais."""
    with db() as conn:
        ensure_workshop_schema(conn)
        where = "" if include_inactive else ("WHERE is_active IS TRUE" if _is_pg(conn) else "WHERE is_active = 1")
        rows = conn.execute(
            f"SELECT * FROM workshop_employees {where} ORDER BY is_active DESC, name ASC"
        ).fetchall()
        result = []
        for r in rows:
            d = _row_to_dict(r)
            d["is_active"] = bool(d.get("is_active"))
            d["weekly_assembly_quota"] = int(d.get("weekly_assembly_quota") or 0)
            d["weekly_revision_quota"] = int(d.get("weekly_revision_quota") or 0)
            result.append(d)
        return result


def create_employee(data: Dict[str, Any]) -> Dict[str, Any]:
    """Cadastra um novo funcionário da oficina com cota semanal."""
    name = (data.get("name") or "").strip()
    if not name:
        raise ValueError("Nome do funcionário é obrigatório.")
    role_label = (data.get("role_label") or "Mecânico").strip()
    assembly_q = max(0, int(data.get("weekly_assembly_quota") or 0))
    revision_q = max(0, int(data.get("weekly_revision_quota") or 0))

    with db() as conn:
        ensure_workshop_schema(conn)
        pg = _is_pg(conn)
        returning = " RETURNING id" if pg else ""
        cur = _exec(
            conn,
            f"""
            INSERT INTO workshop_employees (name, role_label, weekly_assembly_quota, weekly_revision_quota)
            VALUES (?, ?, ?, ?){returning}
            """,
            (name, role_label, assembly_q, revision_q),
        )
        emp_id = cur.lastrowid
        conn.commit()
        row = _exec(conn, "SELECT * FROM workshop_employees WHERE id = ?", (emp_id,)).fetchone()
        d = _row_to_dict(row)
        d["is_active"] = bool(d.get("is_active"))
        return d


def update_employee(emp_id: int, data: Dict[str, Any]) -> Dict[str, Any]:
    """Atualiza dados e cotas semanais de um funcionário da oficina."""
    with db() as conn:
        ensure_workshop_schema(conn)
        existing = _exec(conn, "SELECT * FROM workshop_employees WHERE id = ?", (emp_id,)).fetchone()
        if not existing:
            raise ValueError("Funcionário não encontrado.")
        curr = _row_to_dict(existing)

        name = (data.get("name") if "name" in data else curr["name"]) or ""
        name = name.strip()
        if not name:
            raise ValueError("Nome do funcionário não pode ficar vazio.")

        role_label = ((data.get("role_label") if "role_label" in data else curr["role_label"]) or "Mecânico").strip()
        assembly_q = max(0, int(data.get("weekly_assembly_quota", curr["weekly_assembly_quota"]) or 0))
        revision_q = max(0, int(data.get("weekly_revision_quota", curr["weekly_revision_quota"]) or 0))

        is_active_val = data.get("is_active", curr["is_active"])
        active_bool = bool(is_active_val) if isinstance(is_active_val, bool) else str(is_active_val).lower() in ("1", "true", "sim")
        active_db = active_bool if _is_pg(conn) else (1 if active_bool else 0)

        _exec(
            conn,
            """
            UPDATE workshop_employees
            SET name = ?, role_label = ?, weekly_assembly_quota = ?, weekly_revision_quota = ?,
                is_active = ?, updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
            """,
            (name, role_label, assembly_q, revision_q, active_db, emp_id),
        )
        conn.commit()
        row = _exec(conn, "SELECT * FROM workshop_employees WHERE id = ?", (emp_id,)).fetchone()
        d = _row_to_dict(row)
        d["is_active"] = bool(d.get("is_active"))
        return d


def get_week_bounds(ref_date_str: Optional[str] = None) -> Dict[str, Any]:
    """Calcula início (segunda), fim (domingo) e dias úteis da semana de referência."""
    if ref_date_str:
        try:
            ref = datetime.strptime(ref_date_str[:10], "%Y-%m-%d").date()
        except ValueError:
            ref = date.today()
    else:
        ref = date.today()

    monday = ref - timedelta(days=ref.weekday())
    sunday = monday + timedelta(days=6)
    days = []
    for idx in range(6):
        d = monday + timedelta(days=idx)
        days.append({
            "date": d.isoformat(),
            "label": WEEKDAY_LABELS[idx],
            "short": d.strftime("%d/%m"),
            "is_today": d == date.today(),
            "is_maintenance_day": idx == 3,
        })
    return {
        "week_start": monday.isoformat(),
        "week_end": sunday.isoformat(),
        "prev_week": (monday - timedelta(days=7)).isoformat(),
        "next_week": (monday + timedelta(days=7)).isoformat(),
        "label": f"{monday.strftime('%d/%m')} a {sunday.strftime('%d/%m/%Y')}",
        "days": days,
    }


def _enrich_schedule(row_dict: Dict[str, Any], emp_map: Dict[int, Dict[str, Any]], user: Dict[str, Any]) -> Dict[str, Any]:
    today_iso = date.today().isoformat()
    emp_id = row_dict.get("employee_id")
    emp = emp_map.get(int(emp_id)) if emp_id else None
    row_dict["employee_name"] = emp["name"] if emp else "A definir"
    row_dict["employee_active"] = emp["is_active"] if emp else True

    status = row_dict.get("status") or "agendada"
    delivery_date = (row_dict.get("scheduled_delivery_date") or "")[:10]
    is_overdue = status not in ("concluida", "cancelada") and bool(delivery_date) and delivery_date < today_iso
    row_dict["is_overdue"] = is_overdue
    row_dict["effective_status"] = "atrasada" if is_overdue else status

    uname = (user.get("username") or "").strip().lower()
    is_owner = (row_dict.get("seller_username") or "").strip().lower() == uname
    manager = is_workshop_manager(user)
    row_dict["can_edit"] = manager or is_owner
    row_dict["can_delete"] = manager or is_owner
    return row_dict


def list_schedules_dashboard(
    user: Dict[str, Any],
    week_start_str: Optional[str] = None,
    filters: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    """Retorna agendamentos, metas dinâmicas por funcionário e KPIs da semana."""
    filters = filters or {}
    week = get_week_bounds(week_start_str)
    all_employees = list_employees(include_inactive=True)
    active_employees = [e for e in all_employees if e["is_active"]]
    emp_map = {int(e["id"]): e for e in all_employees}

    with db() as conn:
        ensure_workshop_schema(conn)
        week_rows = _exec(
            conn,
            """
            SELECT * FROM workshop_schedules
            WHERE (scheduled_assembly_date BETWEEN ? AND ?)
               OR (scheduled_delivery_date BETWEEN ? AND ?)
            ORDER BY scheduled_assembly_date ASC, id DESC
            """,
            (week["week_start"], week["week_end"], week["week_start"], week["week_end"]),
        ).fetchall()

        all_pending_rows = conn.execute(
            "SELECT * FROM workshop_schedules WHERE status NOT IN ('concluida', 'cancelada')"
        ).fetchall()

    week_items = [_enrich_schedule(_row_to_dict(r), emp_map, user) for r in week_rows]
    today_iso = date.today().isoformat()

    # Contadores semanais (excluindo canceladas)
    active_week = [i for i in week_items if i["status"] != "cancelada"]
    assemblies_week = sum(1 for i in active_week if i["service_type"] == "montagem")
    revisions_week = sum(1 for i in active_week if i["service_type"] == "revisao")
    completed_week = sum(1 for i in active_week if i["status"] == "concluida")
    in_progress_count = sum(1 for i in active_week if i["status"] == "em_montagem")

    pending_deliveries = len(all_pending_rows)
    overdue_count = sum(
        1
        for r in all_pending_rows
        if ((_row_to_dict(r).get("scheduled_delivery_date") or "")[:10] < today_iso)
    )

    assemblies_quota = sum(e["weekly_assembly_quota"] for e in active_employees)
    revisions_quota = sum(e["weekly_revision_quota"] for e in active_employees)

    # Carga por funcionário na semana
    emp_load = []
    for emp in active_employees:
        eid = int(emp["id"])
        emp_items = [i for i in active_week if i.get("employee_id") == eid]
        m_count = sum(1 for i in emp_items if i["service_type"] == "montagem")
        r_count = sum(1 for i in emp_items if i["service_type"] == "revisao")
        emp_load.append({
            **emp,
            "assemblies_count": m_count,
            "revisions_count": r_count,
            "total_count": len(emp_items),
        })

    # Resumo por vendedor
    seller_stats: Dict[str, Dict[str, Any]] = {}
    for item in active_week:
        su = item["seller_username"]
        if su not in seller_stats:
            seller_stats[su] = {
                "seller_username": su,
                "seller_name": item["seller_name"],
                "total": 0,
                "agendada": 0,
                "em_montagem": 0,
                "concluida": 0,
                "atrasada": 0,
            }
        st = seller_stats[su]
        st["total"] += 1
        eff = item["effective_status"]
        if eff in st:
            st[eff] += 1

    # Aplicar filtros na lista retornada para a tabela
    filtered_items = week_items
    if filters.get("status"):
        f_st = filters["status"]
        filtered_items = [i for i in filtered_items if i["effective_status"] == f_st]
    if filters.get("service_type"):
        f_tp = filters["service_type"]
        filtered_items = [i for i in filtered_items if i["service_type"] == f_tp]
    if filters.get("employee_id"):
        f_eid = str(filters["employee_id"])
        if f_eid == "unassigned":
            filtered_items = [i for i in filtered_items if not i.get("employee_id")]
        else:
            filtered_items = [i for i in filtered_items if str(i.get("employee_id") or "") == f_eid]
    if filters.get("search"):
        q = filters["search"].strip().lower()
        filtered_items = [
            i for i in filtered_items
            if q in (i.get("customer_name") or "").lower()
            or q in (i.get("vehicle_model") or "").lower()
            or q in (i.get("order_number") or "").lower()
            or q in (i.get("seller_name") or "").lower()
        ]

    return {
        "week": week,
        "employees": all_employees,
        "active_employees": active_employees,
        "employee_load": emp_load,
        "by_seller": sorted(seller_stats.values(), key=lambda x: x["total"], reverse=True),
        "items": filtered_items,
        "all_week_items": week_items,
        "kpis": {
            "assemblies_week": assemblies_week,
            "assemblies_quota": assemblies_quota,
            "revisions_week": revisions_week,
            "revisions_quota": revisions_quota,
            "in_progress_count": in_progress_count,
            "pending_deliveries": pending_deliveries,
            "overdue_count": overdue_count,
            "completed_week": completed_week,
        },
    }


def create_schedule(data: Dict[str, Any], user: Dict[str, Any]) -> Dict[str, Any]:
    """Cria um novo agendamento de montagem/revisão e entrega."""
    customer_name = (data.get("customer_name") or "").strip()
    vehicle_model = (data.get("vehicle_model") or "").strip()
    assembly_date = (data.get("scheduled_assembly_date") or "").strip()[:10]
    delivery_date = (data.get("scheduled_delivery_date") or "").strip()[:10]

    if not customer_name or not vehicle_model or not assembly_date or not delivery_date:
        raise ValueError("Cliente, modelo, data de montagem e data de entrega são obrigatórios.")

    service_type = (data.get("service_type") or "montagem").strip().lower()
    if service_type not in VALID_SERVICE_TYPES:
        service_type = "montagem"

    emp_raw = data.get("employee_id")
    employee_id = int(emp_raw) if emp_raw not in (None, "", "null") else None

    seller_username = (user.get("username") or "").strip().lower()
    seller_name = (user.get("name") or seller_username or "Vendedor").strip()
    if is_workshop_manager(user) and data.get("seller_name"):
        seller_name = str(data.get("seller_name")).strip()
        if data.get("seller_username"):
            seller_username = str(data.get("seller_username")).strip().lower()

    with db() as conn:
        ensure_workshop_schema(conn)
        pg = _is_pg(conn)
        returning = " RETURNING id" if pg else ""
        cur = _exec(
            conn,
            f"""
            INSERT INTO workshop_schedules (
                service_type, customer_name, customer_phone, order_number,
                vehicle_model, chassis, seller_username, seller_name,
                employee_id, scheduled_assembly_date, scheduled_delivery_date,
                status, notes, created_by
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'agendada', ?, ?){returning}
            """,
            (
                service_type,
                customer_name,
                (data.get("customer_phone") or "").strip(),
                (data.get("order_number") or "").strip(),
                vehicle_model,
                (data.get("chassis") or "").strip().upper(),
                seller_username,
                seller_name,
                employee_id,
                assembly_date,
                delivery_date,
                (data.get("notes") or "").strip(),
                user.get("username"),
            ),
        )
        item_id = cur.lastrowid
        conn.commit()
        row = _exec(conn, "SELECT * FROM workshop_schedules WHERE id = ?", (item_id,)).fetchone()
        emp_map = {int(e["id"]): e for e in list_employees(include_inactive=True)}
        return _enrich_schedule(_row_to_dict(row), emp_map, user)


def update_schedule(item_id: int, data: Dict[str, Any], user: Dict[str, Any]) -> Dict[str, Any]:
    """Atualiza um agendamento respeitando ownership (dono ou gerência)."""
    with db() as conn:
        ensure_workshop_schema(conn)
        row = _exec(conn, "SELECT * FROM workshop_schedules WHERE id = ?", (item_id,)).fetchone()
        if not row:
            raise ValueError("Agendamento não encontrado.")
        curr = _row_to_dict(row)

        uname = (user.get("username") or "").strip().lower()
        if not is_workshop_manager(user) and (curr.get("seller_username") or "").lower() != uname:
            raise PermissionError("Você só pode editar agendamentos criados por você.")

        status = (data.get("status") or curr["status"]).strip().lower()
        if status not in VALID_STATUSES:
            status = curr["status"]

        service_type = (data.get("service_type") or curr["service_type"]).strip().lower()
        if service_type not in VALID_SERVICE_TYPES:
            service_type = curr["service_type"]

        emp_raw = data.get("employee_id", curr.get("employee_id"))
        employee_id = int(emp_raw) if emp_raw not in (None, "", "null") else None

        completed_at = curr.get("completed_at")
        if status == "concluida" and not completed_at:
            completed_at = datetime.now().isoformat(timespec="seconds")
        elif status != "concluida":
            completed_at = None

        _exec(
            conn,
            """
            UPDATE workshop_schedules
            SET service_type = ?, customer_name = ?, customer_phone = ?,
                order_number = ?, vehicle_model = ?, chassis = ?,
                employee_id = ?, scheduled_assembly_date = ?, scheduled_delivery_date = ?,
                status = ?, notes = ?, completed_at = ?, updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
            """,
            (
                service_type,
                (data.get("customer_name") or curr["customer_name"]).strip(),
                (data.get("customer_phone") if "customer_phone" in data else (curr.get("customer_phone") or "")).strip(),
                (data.get("order_number") if "order_number" in data else (curr.get("order_number") or "")).strip(),
                (data.get("vehicle_model") or curr["vehicle_model"]).strip(),
                (data.get("chassis") if "chassis" in data else (curr.get("chassis") or "")).strip().upper(),
                employee_id,
                (data.get("scheduled_assembly_date") or curr["scheduled_assembly_date"])[:10],
                (data.get("scheduled_delivery_date") or curr["scheduled_delivery_date"])[:10],
                status,
                (data.get("notes") if "notes" in data else (curr.get("notes") or "")).strip(),
                completed_at,
                item_id,
            ),
        )
        conn.commit()
        updated = _exec(conn, "SELECT * FROM workshop_schedules WHERE id = ?", (item_id,)).fetchone()
        emp_map = {int(e["id"]): e for e in list_employees(include_inactive=True)}
        return _enrich_schedule(_row_to_dict(updated), emp_map, user)


def delete_schedule(item_id: int, user: Dict[str, Any]) -> None:
    """Exclui um agendamento respeitando ownership (dono ou gerência)."""
    with db() as conn:
        ensure_workshop_schema(conn)
        row = _exec(conn, "SELECT * FROM workshop_schedules WHERE id = ?", (item_id,)).fetchone()
        if not row:
            raise ValueError("Agendamento não encontrado.")
        curr = _row_to_dict(row)
        uname = (user.get("username") or "").strip().lower()
        if not is_workshop_manager(user) and (curr.get("seller_username") or "").lower() != uname:
            raise PermissionError("Você só pode excluir agendamentos criados por você.")
        _exec(conn, "DELETE FROM workshop_schedules WHERE id = ?", (item_id,))
        conn.commit()


def get_catalog_hints() -> Dict[str, Any]:
    """Retorna sugestões de modelos e pedidos recentes para autocomplete."""
    models: List[str] = []
    recent_orders: List[Dict[str, str]] = []
    try:
        with db() as conn:
            p_rows = conn.execute(
                "SELECT DISTINCT name FROM products WHERE name IS NOT NULL AND name != '' ORDER BY name ASC LIMIT 60"
            ).fetchall()
            models = [str(_row_to_dict(r)["name"]).strip() for r in p_rows if _row_to_dict(r).get("name")]

            s_rows = conn.execute(
                "SELECT order_number, customer, vehicle_model FROM sales ORDER BY id DESC LIMIT 25"
            ).fetchall()
            for r in s_rows:
                d = _row_to_dict(r)
                if d.get("order_number"):
                    recent_orders.append({
                        "order_number": str(d.get("order_number") or ""),
                        "customer": str(d.get("customer") or ""),
                        "vehicle_model": str(d.get("vehicle_model") or ""),
                    })
    except Exception as ex:
        logger.debug("Catalog hints fallback: %s", ex)
    return {"models": models, "recent_orders": recent_orders}
