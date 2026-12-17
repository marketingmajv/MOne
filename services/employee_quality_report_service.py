"""
M-One Employee Quality & Social Psychology Report Service
(services/employee_quality_report_service.py)
Gera o Relatório Individual focado na qualidade das informações recebidas,
sua importância estratégica para a MAJ, confirmação viva de análise pela
Gerência e mecânica de consistência estilo Duolingo (Escudo de Streak).
Segregação modular estrita (< 500 linhas).
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any, Dict, List

from database import db
from services.date_utils import format_brasilia_dt, get_brasilia_now
from services.employee_gamification_service import (
    ensure_gamification_schema,
    get_employee_gamification_profile,
    mark_report_reviewed,
)
from services.employee_reports_data import get_reporting_employee_meta
from services.employee_reports_service import _is_pg, ensure_reports_schema, get_employee_report
from services.gemini_client import execute_gemini_payload

logger = logging.getLogger(__name__)

_quality_schema_ensured = False

IMPACT_BADGES: List[str] = [
    "🎯 Visão Estratégica",
    "🛡️ Transparência Exemplar",
    "⚡ Agilidade Operacional",
    "💎 Contribuição de Alto Valor",
    "🌱 Evolução Consistente",
]


def ensure_quality_report_schema() -> None:
    """Garante a coluna quality_feedback_json na tabela maj_employee_reports."""
    global _quality_schema_ensured
    if _quality_schema_ensured:
        return
    ensure_reports_schema()
    ensure_gamification_schema()
    with db() as conn:
        pg = _is_pg(conn)
        if pg:
            try:
                conn.execute(
                    "ALTER TABLE maj_employee_reports ADD COLUMN IF NOT EXISTS quality_feedback_json TEXT DEFAULT '{}';"
                )
                conn.commit()
            except Exception as exc:
                logger.debug("Aviso PG quality_feedback_json: %s", exc)
        else:
            try:
                cur = conn.execute("PRAGMA table_info(maj_employee_reports);")
                cols = {row[1] for row in cur.fetchall()}
                if "quality_feedback_json" not in cols:
                    conn.execute(
                        "ALTER TABLE maj_employee_reports ADD COLUMN quality_feedback_json TEXT DEFAULT '{}';"
                    )
                    conn.commit()
            except Exception as exc:
                logger.debug("Aviso SQLite quality_feedback_json: %s", exc)
    _quality_schema_ensured = True


def _clamp_score(val: Any, default: int = 4) -> int:
    try:
        n = int(val)
        return max(1, min(5, n))
    except (TypeError, ValueError):
        return default


def _parse_quality_json(raw: Any) -> Dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str) and raw.strip():
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                return parsed
        except Exception:
            pass
    return {}


def _get_brasilia_greeting() -> str:
    """Retorna Bom dia / Boa tarde / Boa noite conforme horário de Brasília."""
    hour = get_brasilia_now().hour
    if hour < 12:
        return "Bom dia"
    if hour < 18:
        return "Boa tarde"
    return "Boa noite"


def get_streak_shield_info(employee_key: str) -> Dict[str, Any]:
    """Calcula a sequência pontual e o progresso na Meta de 4 Semanas Seguidas no Prazo."""
    profile = get_employee_gamification_profile(employee_key)
    history = profile.get("history") or []
    on_time_count = sum(1 for h in history if h.get("status") == "submitted_on_time")
    current_streak = int(profile.get("current_streak") or 0)
    shields_earned = current_streak // 4
    if current_streak <= 0:
        progress = 0
        weeks_to_next = 4
    else:
        rem = current_streak % 4
        progress = 4 if rem == 0 else rem
        weeks_to_next = 0 if rem == 0 else (4 - rem)

    if current_streak > 0 and current_streak % 4 == 0:
        motivation = (
            f"Parabéns! Você completou {current_streak} semanas seguidas no prazo e conquistou {shields_earned} Selo(s) de Consistência (4/4)."
        )
    elif current_streak >= 4:
        motivation = (
            f"Sequência de {current_streak} semanas no prazo! Você já conquistou {shields_earned} Selo(s) de Consistência e está em {progress}/4 no novo ciclo."
        )
    elif current_streak > 0:
        motivation = (
            f"Falta(m) {weeks_to_next} semana(s) no prazo para completar a Meta de 4 Semanas e ganhar o Selo de Consistência."
        )
    else:
        motivation = (
            "Envie este ciclo no prazo para iniciar sua sequência rumo à Meta de 4 Semanas Seguidas."
        )

    return {
        "current_streak": current_streak,
        "on_time_count": on_time_count,
        "shields_earned": shields_earned,
        "progress_in_cycle": progress,
        "weeks_to_next_shield": weeks_to_next,
        "motivation_copy": motivation,
        "tier": (profile.get("badge_info") or {}).get("tier", "Bronze MAJ"),
        "total_points": int(profile.get("total_points") or 0),
    }


def _compute_management_status(report: Dict[str, Any], is_released: bool) -> Dict[str, str]:
    status = (report.get("status") or "draft").strip()
    reviewed_at = report.get("reviewed_at")
    if is_released:
        return {
            "code": "released",
            "label": "Avaliado pela Gerência",
            "headline": "Suas respostas já estão com a Gerência (Jam, Geysa e Fauzer) e sua contribuição foi reconhecida!",
        }
    if status in ("submitted_on_time", "submitted_late") or reviewed_at:
        return {
            "code": "evaluating",
            "label": "Em Avaliação pela Gerência",
            "headline": "Suas respostas já estão com a Gerência (Jam, Geysa e Fauzer) e estão sendo avaliadas para decisões da semana.",
        }
    return {
        "code": "pending_submission",
        "label": "Aguardando Envio",
        "headline": "Assim que você enviar seu relatório, ele vai direto para a mesa da Gerência para avaliação.",
    }


def build_quality_whatsapp_message(
    employee_name: str,
    cycle_title: str,
    quality_data: Dict[str, Any],
    streak_shield: Dict[str, Any],
) -> str:
    """Formata mensagem WhatsApp focada na qualidade da informação, importância e consistência."""
    clarity = _clamp_score(quality_data.get("clarity_score"), 4)
    depth = _clamp_score(quality_data.get("depth_score"), 4)
    utility = _clamp_score(quality_data.get("utility_score"), 4)
    badge = quality_data.get("impact_badge") or IMPACT_BADGES[0]
    impact_msg = (quality_data.get("impact_message") or "").strip()
    streak = int(streak_shield.get("current_streak") or 0)
    shields = int(streak_shield.get("shields_earned") or 0)

    def _stars(n: int) -> str:
        return "★" * n + "☆" * (5 - n)

    greeting = _get_brasilia_greeting()
    lines = [
        f"Ei, *{employee_name}*! {greeting}!",
        "",
        f"Passando para confirmar que *suas respostas do {cycle_title}* já estão com a Gerência (*Jam, Geysa e Comigo*) e estão sendo avaliadas na nossa pauta estratégica.",
        "",
        f"🏅 *Reconhecimento de Qualidade das suas respostas ({badge}):*",
        f"• Clareza & Objetividade: {_stars(clarity)} ({clarity}/5)",
        f"• Profundidade & Contexto: {_stars(depth)} ({depth}/5)",
        f"• Utilidade para Decisão: {_stars(utility)} ({utility}/5)",
    ]
    if impact_msg:
        lines.extend(["", "💡 *Por que sua informação importa para a MAJ:*", impact_msg])

    progress = int(streak_shield.get("progress_in_cycle") or 0)
    consistency_line = f"🔥 *Sua Consistência:* {streak} semana(s) seguida(s) no prazo • 🎯 Meta 4/4: {progress}/4"
    if shields > 0:
        consistency_line += f" (🏅 {shields} Selo(s) de Consistência)"
    lines.extend([
        "",
        consistency_line,
        "Contamos com você no próximo ciclo — cada informação bem estruturada ajuda a diretoria a destravar a operação mais rápido!",
        "",
        "Em nome da MAJ,",
        "Muito obrigado!",
    ])
    return "\n".join(lines)


def get_quality_report(cycle_id: int, employee_key: str, cycle_title: str = "") -> Dict[str, Any]:
    """Retorna os dados consolidados do Relatório de Qualidade & Psicologia Social."""
    ensure_quality_report_schema()
    emp_key = employee_key.lower().strip()
    if not cycle_title:
        from services.employee_reports_service import get_all_cycles
        cycle_obj = next((c for c in get_all_cycles() if c.get("id") == cycle_id), None)
        cycle_title = cycle_obj.get("title", "Ciclo Atual") if cycle_obj else "Ciclo Atual"
    report = get_employee_report(cycle_id, emp_key) or {}
    meta = get_reporting_employee_meta(emp_key) or {}
    emp_name = meta.get("name") or report.get("employee_name") or emp_key.capitalize()

    raw_q = _parse_quality_json(report.get("quality_feedback_json"))
    is_released = bool(raw_q.get("is_released"))
    clarity = _clamp_score(raw_q.get("clarity_score"), 4)
    depth = _clamp_score(raw_q.get("depth_score"), 4)
    utility = _clamp_score(raw_q.get("utility_score"), 4)
    overall_pct = round(((clarity + depth + utility) / 15.0) * 100)

    quality_data = {
        "clarity_score": clarity,
        "depth_score": depth,
        "utility_score": utility,
        "overall_quality_pct": overall_pct,
        "impact_badge": raw_q.get("impact_badge") or IMPACT_BADGES[0],
        "impact_message": raw_q.get("impact_message") or "",
        "is_released": is_released,
        "released_at": raw_q.get("released_at") or "",
        "released_by": raw_q.get("released_by") or "",
    }
    streak_shield = get_streak_shield_info(emp_key)
    mgmt_status = _compute_management_status(report, is_released)
    whatsapp_msg = build_quality_whatsapp_message(emp_name, cycle_title, quality_data, streak_shield)

    return {
        "cycle_id": cycle_id,
        "employee_key": emp_key,
        "employee_name": emp_name,
        "report_status": report.get("status") or "draft",
        "management_status": mgmt_status,
        "quality": quality_data,
        "streak_shield": streak_shield,
        "impact_badges": IMPACT_BADGES,
        "whatsapp_message": whatsapp_msg,
    }


def save_quality_report(
    cycle_id: int,
    employee_key: str,
    payload: Dict[str, Any],
    reviewer_name: str,
) -> Dict[str, Any]:
    """Salva (e opcionalmente libera) o Relatório de Qualidade da Informação."""
    ensure_quality_report_schema()
    emp_key = employee_key.lower().strip()
    now = get_brasilia_now()
    is_released = bool(payload.get("is_released"))

    existing = get_employee_report(cycle_id, emp_key) or {}
    prev_q = _parse_quality_json(existing.get("quality_feedback_json"))

    released_at = prev_q.get("released_at") or ""
    released_by = prev_q.get("released_by") or ""
    if is_released and not released_at:
        released_at = format_brasilia_dt(now)
        released_by = reviewer_name

    quality_obj = {
        "clarity_score": _clamp_score(payload.get("clarity_score"), 4),
        "depth_score": _clamp_score(payload.get("depth_score"), 4),
        "utility_score": _clamp_score(payload.get("utility_score"), 4),
        "impact_badge": (payload.get("impact_badge") or IMPACT_BADGES[0]).strip(),
        "impact_message": (payload.get("impact_message") or "").strip(),
        "is_released": is_released,
        "released_at": released_at,
        "released_by": released_by,
    }
    quality_json = json.dumps(quality_obj, ensure_ascii=False)

    with db() as conn:
        pg = _is_pg(conn)
        ph = "%s" if pg else "?"
        cur = conn.execute(
            f"SELECT id FROM maj_employee_reports WHERE cycle_id = {ph} AND employee_key = {ph} LIMIT 1",
            (cycle_id, emp_key),
        )
        row = cur.fetchone()
        if row:
            conn.execute(
                f"UPDATE maj_employee_reports SET quality_feedback_json = {ph}, updated_at = {ph} "
                f"WHERE cycle_id = {ph} AND employee_key = {ph}",
                (quality_json, now, cycle_id, emp_key),
            )
        else:
            meta = get_reporting_employee_meta(emp_key) or {}
            conn.execute(
                f"INSERT INTO maj_employee_reports "
                f"(cycle_id, employee_key, employee_name, role_title, answers_json, quality_feedback_json, status, updated_at) "
                f"VALUES ({ph}, {ph}, {ph}, {ph}, '{{}}', {ph}, 'draft', {ph})",
                (cycle_id, emp_key, meta.get("name", emp_key.capitalize()), meta.get("role_title", "Colaborador"), quality_json, now),
            )
        conn.commit()

    if is_released:
        mark_report_reviewed(cycle_id, emp_key, reviewer_name)

    return get_quality_report(cycle_id, emp_key)


def suggest_quality_report_with_ai(cycle_id: int, employee_key: str) -> Dict[str, Any]:
    """Usa Gemini para sugerir notas de qualidade da informação e mensagem de importância (sem expor respostas)."""
    ensure_quality_report_schema()
    emp_key = employee_key.lower().strip()
    report = get_employee_report(cycle_id, emp_key) or {}
    meta = get_reporting_employee_meta(emp_key) or {}
    emp_name = meta.get("name") or emp_key.capitalize()
    role_title = meta.get("role_title") or "Colaborador"
    answers = report.get("answers") or {}

    answers_block = "\n".join(
        f"- {q.get('label', q.get('id'))}: {(answers.get(q.get('id')) or '[Sem preenchimento]').strip()}"
        for q in (meta.get("questions") or [])
    )

    prompt = f"""Você é especialista em Psicologia Social Organizacional e Gestão de Pessoas da MAJ Mobilidade.
Analise as informações enviadas por {emp_name} ({role_title}) para sugerir um feedback focado EXCLUSIVAMENTE na QUALIDADE DA INFORMAÇÃO e na sua IMPORTÂNCIA para a diretoria — NÃO resuma nem repita o conteúdo das respostas.

RESPOSTAS RECEBIDAS:
{answers_block}

REGRAS:
1. Avalie de 1 a 5:
   - clarity_score: Clareza & Objetividade na escrita
   - depth_score: Profundidade & Contexto (se trouxe fatos/números/detalhes úteis)
   - utility_score: Utilidade para Decisão da Gerência
2. Escolha 1 selo exato da lista: {json.dumps(IMPACT_BADGES, ensure_ascii=False)}
3. Escreva impact_message (2 a 3 frases curtas, tom humano e motivador) explicando POR QUE a qualidade dessas informações ajuda Jam, Geysa e Fauzer a tomarem melhores decisões pela equipe e pela MAJ, reforçando que a consistência do colaborador faz diferença. NÃO cite nem julgue respostas específicas.
4. Retorne APENAS JSON válido no formato:
{{"clarity_score": 4, "depth_score": 4, "utility_score": 5, "impact_badge": "🎯 Visão Estratégica", "impact_message": "..."}}"""

    fallback = {
        "clarity_score": 4,
        "depth_score": 4,
        "utility_score": 4,
        "impact_badge": IMPACT_BADGES[0],
        "impact_message": (
            f"{emp_name}, a forma estruturada como você trouxe os pontos da sua área dá à Diretoria "
            f"visibilidade real para priorizar recursos e destravar gargalos mais rápido. "
            f"Sua consistência semanal fortalece diretamente as decisões da MAJ."
        ),
    }

    try:
        resp = execute_gemini_payload({"contents": [{"parts": [{"text": prompt}]}]})
        candidates = resp.get("candidates", [])
        if candidates:
            parts = candidates[0].get("content", {}).get("parts", [])
            if parts and "text" in parts[0]:
                raw_txt = parts[0]["text"].strip()
                match = re.search(r"\{.*\}", raw_txt, re.DOTALL)
                if match:
                    parsed = json.loads(match.group(0))
                    return {
                        "clarity_score": _clamp_score(parsed.get("clarity_score"), 4),
                        "depth_score": _clamp_score(parsed.get("depth_score"), 4),
                        "utility_score": _clamp_score(parsed.get("utility_score"), 4),
                        "impact_badge": parsed.get("impact_badge") if parsed.get("impact_badge") in IMPACT_BADGES else IMPACT_BADGES[0],
                        "impact_message": (parsed.get("impact_message") or fallback["impact_message"]).strip(),
                    }
    except Exception as exc:
        logger.warning("Fallback na sugestão IA de qualidade (%s): %s", emp_key, exc)

    return fallback
