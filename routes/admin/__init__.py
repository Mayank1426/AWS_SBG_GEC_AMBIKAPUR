"""Modular Admin Panel Blueprint package."""

from flask import Blueprint, g

from db import query_one

admin_bp = Blueprint("admin", __name__, url_prefix="/admin")


@admin_bp.context_processor
def inject_admin_badge_counts():
    """Inject lightweight sidebar counts only for authenticated admin views."""
    if g.get("current_admin") is None:
        return {"pending_apps_count": 0}
    row = query_one("SELECT COUNT(*) AS total FROM founding_member_applications WHERE status = 'pending'")
    return {"pending_apps_count": row["total"] if row else 0}


# Register modular route groups onto admin_bp
from routes.admin import certificates, community, content, core, events_certs, media, people, system  # noqa: E402, F401
