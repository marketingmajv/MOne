"""
M-One Meta WhatsApp Webhook Blueprint (routes/webhook_routes.py)
Recepção oficial de webhooks da Meta Cloud API (subscrição, mensagens inbound e atribuição de Ads).
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os

from flask import Blueprint, jsonify, request

from database import db
from services.whatsapp_service import get_whatsapp_config

webhook_bp = Blueprint("webhook", __name__)


@webhook_bp.route("/webhook/whatsapp", methods=["GET", "POST"])
def whatsapp_webhook():
    if request.method == "GET":
        mode = request.args.get("hub.mode")
        verify_token = request.args.get("hub.verify_token")
        challenge = request.args.get("hub.challenge")
        cfg = get_whatsapp_config()
        expected_token = (
            os.environ.get("WHATSAPP_VERIFY_TOKEN")
            or cfg.get("verify_token")
            or "mone_whatsapp_verify_token_2026"
        )
        if mode == "subscribe" and verify_token == expected_token:
            print("[WhatsApp Webhook Verified Successfully!]")
            return challenge, 200
        return "Verification failed", 403

    if request.method == "POST":
        app_secret = (os.environ.get("META_APP_SECRET") or os.environ.get("WHATSAPP_APP_SECRET") or "").strip()
        if app_secret:
            sig_header = (request.headers.get("X-Hub-Signature-256") or "").strip()
            expected_sig = "sha256=" + hmac.new(app_secret.encode("utf-8"), request.get_data(), hashlib.sha256).hexdigest()
            if not sig_header or not hmac.compare_digest(sig_header, expected_sig):
                return jsonify({"status": "error", "message": "Invalid webhook signature"}), 403

        data = request.get_json(silent=True) or {}
        try:
            entries = data.get("entry", [])
            for entry in entries:
                changes = entry.get("changes", [])
                for change in changes:
                    value = change.get("value", {})
                    contacts = value.get("contacts", [])
                    messages = value.get("messages", [])

                    metadata = value.get("metadata", {})
                    recipient_phone_id = metadata.get("phone_number_id")

                    sender_name = (
                        contacts[0].get("profile", {}).get("name", "Cliente WhatsApp")
                        if contacts
                        else "Cliente WhatsApp"
                    )

                    for msg in messages:
                        wam_id = msg.get("id")
                        from_phone = msg.get("from")
                        msg_type = msg.get("type", "text")
                        body = ""

                        if msg_type == "text":
                            body = msg.get("text", {}).get("body", "")
                        elif msg_type == "interactive":
                            inter = msg.get("interactive", {})
                            itype = inter.get("type")
                            if itype == "button_reply":
                                body = (
                                    inter.get("button_reply", {}).get("id")
                                    or inter.get("button_reply", {}).get("title", "")
                                )
                            elif itype == "list_reply":
                                body = (
                                    inter.get("list_reply", {}).get("id")
                                    or inter.get("list_reply", {}).get("title", "")
                                )
                            else:
                                body = "[Resposta Interativa]"
                        elif msg_type in ["image", "video", "document", "audio"]:
                            body = f"[{msg_type.upper()} recebido]"

                        # Extração de Atribuição Meta Ads (Click-to-WhatsApp Referral)
                        referral = msg.get("referral", {})
                        ad_id = referral.get("source_id") if referral.get("source_type") == "ad" else None
                        ad_headline = referral.get("headline")
                        ctwa_clid = referral.get("ctwa_clid")
                        traffic_source = "meta_ads" if ad_id else "whatsapp_organic"

                        if from_phone:
                            with db() as conn:
                                # Registrar no monitor de telemetria de webhooks
                                summary = f"Mensagem de {sender_name} ({from_phone}): {body[:40]}"
                                if ad_id:
                                    summary += f" [Origem: Meta Ad #{ad_id}]"

                                try:
                                    conn.execute(
                                        """
                                        INSERT INTO webhook_event_logs (service, event_type, sender, summary, payload)
                                        VALUES (%s, %s, %s, %s, %s)
                                        """,
                                        ("meta_whatsapp", msg_type, from_phone, summary, json.dumps(data)),
                                    )
                                    conn.commit()
                                except Exception as log_err:
                                    print("[Webhook Log Insert Warning]:", log_err)
        except Exception as e:
            print("[WhatsApp Webhook POST Error]:", e)

        return jsonify({"status": "ok"}), 200
