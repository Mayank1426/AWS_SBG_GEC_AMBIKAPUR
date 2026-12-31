"""Modular Admin Panel Blueprint package."""

import os

from flask import Blueprint, current_app, g

from db import is_postgres, query_one
from services.storage import is_supabase_storage_enabled

admin_bp = Blueprint("admin", __name__, url_prefix="/admin")


@admin_bp.context_processor
def inject_admin_badge_counts():
    """Inject lightweight sidebar counts and storage status for authenticated admin views."""
    if g.get("current_admin") is None:
        return {
            "pending_apps_count": 0,
            "unread_messages_count": 0,
            "is_ephemeral_storage": False,
            "db_backend": "postgresql" if is_postgres() else "sqlite",
            "storage_backend": "supabase" if is_supabase_storage_enabled() else "local",
        }
    apps_row = query_one("SELECT COUNT(*) AS total FROM founding_member_applications WHERE status = 'pending'")
    msg_row = query_one("SELECT COUNT(*) AS total FROM contact_messages WHERE status = 'unread'")
    using_supabase_db = is_postgres()
    using_supabase_storage = is_supabase_storage_enabled()
    data_dir = str(current_app.config.get("DATA_DIR", ""))
    on_render_no_disk = (
        os.environ.get("RENDER", "").lower() == "true"
        and not data_dir.startswith("/var/data")
    )
    # No warning when persistent Supabase Postgres + Storage are active!
    is_ephemeral = on_render_no_disk and not (using_supabase_db and using_supabase_storage)
    return {
        "pending_apps_count": apps_row["total"] if apps_row else 0,
        "unread_messages_count": msg_row["total"] if msg_row else 0,
        "is_ephemeral_storage": is_ephemeral,
        "db_backend": "postgresql" if using_supabase_db else "sqlite",
        "storage_backend": "supabase" if using_supabase_storage else "local",
    }


# Register modular route groups onto admin_bp
from routes.admin import certificates, community, content, core, events_certs, media, people, system  # noqa: E402, F401
