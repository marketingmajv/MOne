"""
M-One Workshop Schedule Service (services/workshop_schedule_service.py)
CRUD de agendamentos, cálculo de KPIs diários/semanais e autocomplete de catálogo/estoque.
Segregação estrita modular (< 500 linhas).
"""

from __future__ import annotations

import logging
import re
from collections import defaultdict
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

from database import db
from services.workshop_access_service import (
    create_employee,
    ensure_workshop_schema,
    exec_sql,
    get_tv_token,
    get_user_workshop_level,
    is_pg,
    is_workshop_manager,
    list_access_rules,
    list_employees,
    rotate_tv_token,
    row_to_dict,
    set_user_access_level,
    update_employee,
)

logger = logging.getLogger(__name__)

VALID_SERVICE_TYPES = {"montagem", "revisao", "manutencao"}
VALID_STATUSES = {"agendada", "em_montagem", "concluida", "cancelada"}
WEEKDAY_LABELS = ["Segunda", "Terça", "Quarta", "Quinta", "Sexta", "Sábado"]
FAKE_CHASSIS_TOKENS = {
    "SEM CHASSI", "SEMCHASSI", "NA", "N/A", "NONE", "NULL",
    "TESTE", "TEST", "FAKE", "INDISPONIVEL", "A DEFINIR", "PENDENTE",
}


def _is_missing_or_fake_chassis(chassis: Optional[str]) -> bool:
    """Retorna True se o chassi estiver vazio ou for preenchimento fictício (ex: 000000, N/A)."""
    raw = (chassis or "").strip().upper()
    if not raw or raw in FAKE_CHASSIS_TOKENS:
        return True
    alnum = re.sub(r"[^A-Z0-9]", "", raw)
    if not alnum or alnum in FAKE_CHASSIS_TOKENS or not re.search(r"[1-9]", alnum):
        return True
    return len(alnum) >= 2 and len(set(alnum)) == 1


def get_week_bounds(ref_date_str: Optional[str] = None) -> Dict[str, Any]:
    """Calcula início (segunda), fim (domingo) e dias úteis da semana."""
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


def _enrich_schedule(
    row_dict: Dict[str, Any],
    emp_map: Dict[int, Dict[str, Any]],
    user: Optional[Dict[str, Any]],
    photos_map: Optional[Dict[int, Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    today_iso = date.today().isoformat()
    emp_id = row_dict.get("employee_id")
    emp = emp_map.get(int(emp_id)) if emp_id else None
    row_dict["employee_name"] = emp["name"] if emp else "A definir"

    status = row_dict.get("status") or "agendada"
    delivery_date = (row_dict.get("scheduled_delivery_date") or "")[:10]
    is_overdue = status not in ("concluida", "cancelada") and bool(delivery_date) and delivery_date < today_iso
    row_dict["is_overdue"] = is_overdue
    row_dict["effective_status"] = "atrasada" if is_overdue else status
    row_dict["overflow_approved"] = bool(row_dict.get("overflow_approved"))
    missing_chassis = _is_missing_or_fake_chassis(row_dict.get("chassis"))
    row_dict["missing_chassis_alert"] = missing_chassis
    reg_alerts: List[str] = []
    if missing_chassis:
        reg_alerts.append("Sem Chassi")
    if not (row_dict.get("customer_phone") or "").strip():
        reg_alerts.append("Sem Telefone")
    if not row_dict.get("employee_id"):
        reg_alerts.append("Sem Mecânico")
    row_dict["registration_alerts"] = reg_alerts

    if user:
        lvl = get_user_workshop_level(user)
        uname = (user.get("username") or "").strip().lower()
        is_owner = (row_dict.get("seller_username") or "").strip().lower() == uname
        can_mod = (lvl == "manager") or (lvl == "seller" and is_owner)
        row_dict["can_edit"] = can_mod
        row_dict["can_delete"] = can_mod
    else:
        row_dict["can_edit"] = False
        row_dict["can_delete"] = False
    from services.workshop_photo_check_service import attach_photo_check_metadata
    return attach_photo_check_metadata(row_dict, user, photos_map=photos_map)


def list_schedules_dashboard(
    user: Optional[Dict[str, Any]],
    week_start_str: Optional[str] = None,
    filters: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    """Retorna agendamentos, metas diárias/semanais por funcionário e KPIs."""
    filters = filters or {}
    week = get_week_bounds(week_start_str)
    all_employees = list_employees(include_inactive=True)
    active_employees = [e for e in all_employees if e["is_active"]]
    emp_map = {int(e["id"]): e for e in all_employees}

    with db() as conn:
        ensure_workshop_schema(conn)
        week_rows = exec_sql(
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

    from services.workshop_photo_check_service import get_photos_map_for_schedules
    week_ids = [int(row_to_dict(r)["id"]) for r in week_rows]
    photos_map = get_photos_map_for_schedules(week_ids)
    week_items = [_enrich_schedule(row_to_dict(r), emp_map, user, photos_map=photos_map) for r in week_rows]
    today_iso = date.today().isoformat()
    active_week = [i for i in week_items if i["status"] != "cancelada"]

    assemblies_week = sum(1 for i in active_week if i["service_type"] == "montagem")
    revisions_week = sum(1 for i in active_week if i["service_type"] == "revisao")
    assemblies_today = sum(1 for i in active_week if i["service_type"] == "montagem" and (i.get("scheduled_assembly_date") or "")[:10] == today_iso)
    revisions_today = sum(1 for i in active_week if i["service_type"] == "revisao" and (i.get("scheduled_assembly_date") or "")[:10] == today_iso)

    emp_load = []
    for emp in active_employees:
        eid = int(emp["id"])
        emp_items = [i for i in active_week if i.get("employee_id") == eid]
        emp_today = [i for i in emp_items if (i.get("scheduled_assembly_date") or "")[:10] == today_iso]
        emp_load.append({
            **emp,
            "today_assemblies": sum(1 for i in emp_today if i["service_type"] == "montagem"),
            "today_revisions": sum(1 for i in emp_today if i["service_type"] == "revisao"),
            "assemblies_count": sum(1 for i in emp_items if i["service_type"] == "montagem"),
            "revisions_count": sum(1 for i in emp_items if i["service_type"] == "revisao"),
            "total_count": len(emp_items),
        })

    seller_stats: Dict[str, Dict[str, Any]] = {}
    for item in active_week:
        su = item["seller_username"]
        if su not in seller_stats:
            seller_stats[su] = {"seller_username": su, "seller_name": item["seller_name"], "total": 0, "agendada": 0, "em_montagem": 0, "concluida": 0, "atrasada": 0}
        seller_stats[su]["total"] += 1
        eff = item["effective_status"]
        if eff in seller_stats[su]:
            seller_stats[su][eff] += 1

    filtered = week_items
    if filters.get("status"):
        filtered = [i for i in filtered if i["effective_status"] == filters["status"]]
    if filters.get("service_type"):
        filtered = [i for i in filtered if i["service_type"] == filters["service_type"]]
    if filters.get("employee_id"):
        feid = str(filters["employee_id"])
        filtered = [i for i in filtered if (not i.get("employee_id") if feid == "unassigned" else str(i.get("employee_id") or "") == feid)]
    if filters.get("search"):
        q = filters["search"].strip().lower()
        filtered = [i for i in filtered if any(q in (i.get(f) or "").lower() for f in ("customer_name", "vehicle_model", "order_number", "chassis", "seller_name"))]

    return {
        "week": week, "today_iso": today_iso, "employees": all_employees,
        "active_employees": active_employees, "employee_load": emp_load,
        "by_seller": sorted(seller_stats.values(), key=lambda x: x["total"], reverse=True),
        "items": filtered, "all_week_items": week_items,
        "overflow_alerts": _detect_quota_overflows(week_items, active_employees),
        "kpis": {
            "assemblies_today": assemblies_today, "daily_assemblies_quota": sum(e["effective_daily_assembly"] for e in active_employees),
            "revisions_today": revisions_today, "daily_revisions_quota": sum(e["effective_daily_revision"] for e in active_employees),
            "assemblies_week": assemblies_week, "assemblies_quota": sum(e["effective_weekly_assembly"] for e in active_employees),
            "revisions_week": revisions_week, "revisions_quota": sum(e["effective_weekly_revision"] for e in active_employees),
            "in_progress_count": sum(1 for i in active_week if i["status"] == "em_montagem"),
            "pending_deliveries": len(all_pending_rows),
            "overdue_count": sum(1 for r in all_pending_rows if ((row_to_dict(r).get("scheduled_delivery_date") or "")[:10] < today_iso)),
            "completed_week": sum(1 for i in active_week if i["status"] == "concluida"),
        },
    }


def create_schedule(data: Dict[str, Any], user: Dict[str, Any]) -> Dict[str, Any]:
    """Cria novo agendamento exigindo Chassi e Nº do Pedido obrigatórios."""
    if get_user_workshop_level(user) in ("viewer", "mechanic"):
        raise PermissionError("Seu nível na oficina não permite criar agendamentos.")

    customer_name = (data.get("customer_name") or "").strip()
    vehicle_model = (data.get("vehicle_model") or "").strip()
    order_number = (data.get("order_number") or "").strip()
    chassis = (data.get("chassis") or "").strip().upper()
    assembly_date = (data.get("scheduled_assembly_date") or "").strip()[:10]
    delivery_date = (data.get("scheduled_delivery_date") or "").strip()[:10]

    service_type = (data.get("service_type") or "montagem").strip().lower()
    if service_type not in VALID_SERVICE_TYPES:
        service_type = "montagem"

    if not customer_name or not vehicle_model or not order_number or not assembly_date or not delivery_date:
        raise ValueError("Cliente, modelo, Nº do Pedido, data de montagem e entrega são obrigatórios.")
    if service_type != "manutencao" and _is_missing_or_fake_chassis(chassis):
        raise ValueError("Chassi válido com numeração real é obrigatório para Montagem e Revisão (não use 000000).")

    emp_raw = data.get("employee_id")
    employee_id = int(emp_raw) if emp_raw not in (None, "", "null") else None
    seller_username = (user.get("username") or "").strip().lower()
    seller_name = (user.get("name") or seller_username or "Vendedor").strip()

    with db() as conn:
        ensure_workshop_schema(conn)
        returning = " RETURNING id" if is_pg(conn) else ""
        cur = exec_sql(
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
                service_type, customer_name, (data.get("customer_phone") or "").strip(),
                order_number, vehicle_model, chassis, seller_username, seller_name,
                employee_id, assembly_date, delivery_date,
                (data.get("notes") or "").strip(), user.get("username"),
            ),
        )
        item_id = cur.lastrowid
        conn.commit()
        row = exec_sql(conn, "SELECT * FROM workshop_schedules WHERE id = ?", (item_id,)).fetchone()
        emp_map = {int(e["id"]): e for e in list_employees(include_inactive=True)}
        return _enrich_schedule(row_to_dict(row), emp_map, user)


def _detect_quota_overflows(week_items: List[Dict[str, Any]], active_employees: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Identifica agendamentos acima da cota diária (global ou por funcionário) pendentes de moderação."""
    emp_map = {int(e["id"]): e for e in active_employees}
    global_daily = {
        "montagem": sum(int(e.get("effective_daily_assembly") or 0) for e in active_employees),
        "revisao": sum(int(e.get("effective_daily_revision") or 0) for e in active_employees),
    }
    day_counts: Dict[Tuple[str, str], int] = defaultdict(int)
    emp_day_counts: Dict[Tuple[str, int, str], int] = defaultdict(int)
    alerts: List[Dict[str, Any]] = []

    for item in week_items:
        if item.get("status") == "cancelada":
            continue
        st = (item.get("service_type") or "montagem").lower()
        if st not in ("montagem", "revisao"):
            continue
        d_str = (item.get("scheduled_assembly_date") or "")[:10]
        if not d_str:
            continue

        day_counts[(d_str, st)] += 1
        g_cnt = day_counts[(d_str, st)]
        g_quota = global_daily.get(st, 0)

        eid = item.get("employee_id")
        e_cnt, e_quota, e_name = 0, 0, item.get("employee_name") or "A definir"
        if eid and int(eid) in emp_map:
            emp = emp_map[int(eid)]
            e_name = emp["name"]
            emp_day_counts[(d_str, int(eid), st)] += 1
            e_cnt = emp_day_counts[(d_str, int(eid), st)]
            e_quota = int(emp.get("effective_daily_assembly" if st == "montagem" else "effective_daily_revision") or 0)

        if item.get("overflow_approved"):
            continue

        reasons = []
        if g_quota > 0 and g_cnt > g_quota:
            lbl = "Montagens" if st == "montagem" else "Revisões"
            reasons.append(f"Global {d_str[8:10]}/{d_str[5:7]}: {g_cnt}/{g_quota} {lbl}")
        if e_quota > 0 and e_cnt > e_quota:
            reasons.append(f"{e_name}: {e_cnt}/{e_quota}/dia")

        if reasons:
            alerts.append({
                "id": item["id"],
                "customer_name": item.get("customer_name"),
                "vehicle_model": item.get("vehicle_model"),
                "order_number": item.get("order_number"),
                "service_type": st,
                "employee_name": e_name,
                "seller_name": item.get("seller_name"),
                "scheduled_assembly_date": d_str,
                "scheduled_delivery_date": (item.get("scheduled_delivery_date") or "")[:10],
                "reason": " • ".join(reasons),
            })
    return alerts


def moderate_schedule_overflow(item_id: int, action: str, user: Dict[str, Any]) -> Dict[str, Any]:
    """Modera estouro de cota: aprova como cota excedente ou reagenda para próxima semana (+7 dias)."""
    if not is_workshop_manager(user):
        raise PermissionError("Apenas a gerência da oficina pode moderar estouros de cota.")

    with db() as conn:
        ensure_workshop_schema(conn)
        row = exec_sql(conn, "SELECT * FROM workshop_schedules WHERE id = ?", (item_id,)).fetchone()
        if not row:
            raise ValueError("Agendamento não encontrado.")
        curr = row_to_dict(row)

        if action == "approve_overflow":
            exec_sql(
                conn,
                "UPDATE workshop_schedules SET overflow_approved = 1, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                (item_id,),
            )
        elif action == "reschedule_next_week":
            asm_dt = date.fromisoformat((curr["scheduled_assembly_date"] or "")[:10]) + timedelta(days=7)
            del_dt = date.fromisoformat((curr["scheduled_delivery_date"] or "")[:10]) + timedelta(days=7)
            if asm_dt.weekday() == 6:
                asm_dt += timedelta(days=1)
            if del_dt.weekday() == 6:
                del_dt += timedelta(days=1)
            exec_sql(
                conn,
                """
                UPDATE workshop_schedules
                SET scheduled_assembly_date = ?, scheduled_delivery_date = ?, overflow_approved = 0, updated_at = CURRENT_TIMESTAMP
                WHERE id = ?
                """,
                (asm_dt.isoformat(), del_dt.isoformat(), item_id),
            )
        else:
            raise ValueError("Ação de moderação inválida.")

        conn.commit()
        updated = exec_sql(conn, "SELECT * FROM workshop_schedules WHERE id = ?", (item_id,)).fetchone()
        emp_map = {int(e["id"]): e for e in list_employees(include_inactive=True)}
        return _enrich_schedule(row_to_dict(updated), emp_map, user)


def update_schedule(item_id: int, data: Dict[str, Any], user: Dict[str, Any]) -> Dict[str, Any]:
    """Atualiza agendamento respeitando nível de acesso e obrigatoriedade de Chassi/Pedido."""
    lvl = get_user_workshop_level(user)
    if lvl in ("viewer", "mechanic"):
        raise PermissionError("Seu nível na oficina não permite alterar dados de pedidos ou agendamentos.")

    with db() as conn:
        ensure_workshop_schema(conn)
        row = exec_sql(conn, "SELECT * FROM workshop_schedules WHERE id = ?", (item_id,)).fetchone()
        if not row:
            raise ValueError("Agendamento não encontrado.")
        curr = row_to_dict(row)

        uname = (user.get("username") or "").strip().lower()
        if lvl != "manager" and (curr.get("seller_username") or "").lower() != uname:
            raise PermissionError("Você só pode editar agendamentos criados por você.")

        service_type = (data.get("service_type") or curr["service_type"]).strip().lower()
        if service_type not in VALID_SERVICE_TYPES:
            service_type = curr["service_type"]

        order_number = (data.get("order_number") if "order_number" in data else (curr.get("order_number") or "")).strip()
        chassis = (data.get("chassis") if "chassis" in data else (curr.get("chassis") or "")).strip().upper()
        if not order_number:
            raise ValueError("Nº do Pedido é obrigatório.")
        if service_type != "manutencao" and _is_missing_or_fake_chassis(chassis):
            raise ValueError("Chassi válido com numeração real é obrigatório para Montagem e Revisão (não use 000000).")

        status = (data.get("status") or curr["status"]).strip().lower()
        if status not in VALID_STATUSES:
            status = curr["status"]

        emp_raw = data.get("employee_id", curr.get("employee_id"))
        employee_id = int(emp_raw) if emp_raw not in (None, "", "null") else None
        completed_at = curr.get("completed_at")
        if status == "concluida" and curr.get("status") != "concluida":
            from services.workshop_photo_check_service import enforce_photo_check_on_conclude
            enforce_photo_check_on_conclude(item_id, user, force_without_photos=bool(data.get("force_without_photos")))
        if status == "concluida" and not completed_at:
            completed_at = datetime.now().isoformat(timespec="seconds")
        elif status != "concluida":
            completed_at = None

        exec_sql(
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
                order_number,
                (data.get("vehicle_model") or curr["vehicle_model"]).strip(),
                chassis,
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
        updated = exec_sql(conn, "SELECT * FROM workshop_schedules WHERE id = ?", (item_id,)).fetchone()
        emp_map = {int(e["id"]): e for e in list_employees(include_inactive=True)}
        return _enrich_schedule(row_to_dict(updated), emp_map, user)


def delete_schedule(item_id: int, user: Dict[str, Any]) -> None:
    """Exclui agendamento respeitando nível de acesso (gerência ou dono)."""
    lvl = get_user_workshop_level(user)
    if lvl in ("viewer", "mechanic"):
        raise PermissionError("Seu nível na oficina não permite excluir agendamentos.")
    with db() as conn:
        ensure_workshop_schema(conn)
        row = exec_sql(conn, "SELECT * FROM workshop_schedules WHERE id = ?", (item_id,)).fetchone()
        if not row:
            raise ValueError("Agendamento não encontrado.")
        curr = row_to_dict(row)
        uname = (user.get("username") or "").strip().lower()
        if lvl != "manager" and (curr.get("seller_username") or "").lower() != uname:
            raise PermissionError("Você só pode excluir agendamentos criados por você.")
        exec_sql(conn, "DELETE FROM workshop_schedules WHERE id = ?", (item_id,))
        conn.commit()


def get_catalog_hints() -> Dict[str, Any]:
    """Retorna sugestões de modelos, pedidos recentes e chassis do estoque."""
    models: List[str] = []
    recent_orders: List[Dict[str, str]] = []
    chassis_list: List[str] = []
    try:
        with db() as conn:
            p_rows = conn.execute("SELECT DISTINCT name FROM products WHERE name IS NOT NULL AND name != '' ORDER BY name ASC LIMIT 60").fetchall()
            models = [str(row_to_dict(r)["name"]).strip() for r in p_rows if row_to_dict(r).get("name")]
            s_rows = conn.execute("SELECT order_number, customer, vehicle_model FROM sales ORDER BY id DESC LIMIT 25").fetchall()
            for r in s_rows:
                d = row_to_dict(r)
                if d.get("order_number"):
                    recent_orders.append({
                        "order_number": str(d.get("order_number") or ""),
                        "customer": str(d.get("customer") or ""),
                        "vehicle_model": str(d.get("vehicle_model") or ""),
                    })
            c_rows = conn.execute("SELECT DISTINCT chassis FROM stock_units WHERE chassis IS NOT NULL AND chassis != '' ORDER BY chassis ASC LIMIT 120").fetchall()
            chassis_list = [str(row_to_dict(r)["chassis"]).strip().upper() for r in c_rows if row_to_dict(r).get("chassis")]
    except Exception as ex:
        logger.debug("Catalog hints fallback: %s", ex)
    return {"models": models, "recent_orders": recent_orders, "chassis_list": chassis_list}
