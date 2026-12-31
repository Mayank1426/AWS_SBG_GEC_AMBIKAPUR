"""Modular Admin Panel Blueprint package."""

import os

from flask import Blueprint, current_app, g

from db import query_one

admin_bp = Blueprint("admin", __name__, url_prefix="/admin")


@admin_bp.context_processor
def inject_admin_badge_counts():
    """Inject lightweight sidebar counts and storage status for authenticated admin views."""
    if g.get("current_admin") is None:
        return {
            "pending_apps_count": 0,
            "unread_messages_count": 0,
            "is_ephemeral_storage": False,
        }
    apps_row = query_one("SELECT COUNT(*) AS total FROM founding_member_applications WHERE status = 'pending'")
    msg_row = query_one("SELECT COUNT(*) AS total FROM contact_messages WHERE status = 'unread'")
    data_dir = str(current_app.config.get("DATA_DIR", ""))
    is_ephemeral = (
        os.environ.get("RENDER", "").lower() == "true"
        and not data_dir.startswith("/var/data")
    )
    return {
        "pending_apps_count": apps_row["total"] if apps_row else 0,
        "unread_messages_count": msg_row["total"] if msg_row else 0,
        "is_ephemeral_storage": is_ephemeral,
    }


# Register modular route groups onto admin_bp
from routes.admin import certificates, community, content, core, events_certs, media, people, system  # noqa: E402, F401
