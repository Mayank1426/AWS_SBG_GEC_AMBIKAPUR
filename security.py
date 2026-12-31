"""Security utilities: password hashing, CSRF protection, RBAC decorators, and login rate limiting."""

import hmac
import re
import secrets
from datetime import datetime, timedelta, timezone
from functools import wraps
from urllib.parse import urlparse

from flask import abort, current_app, flash, g, redirect, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from db import execute_db, query_one

USERNAME_RE = re.compile(r"^[A-Za-z0-9_.\-]{3,40}$")

# Single source of truth for admin role labels and backend permissions.
ROLE_LABELS = {
    "super_admin": "Super Admin",
    "admin": "Admin",
    "editor": "Editor",
}

ROLE_PERMISSIONS = {
    "super_admin": (
        "view_dashboard",
        "manage_admins",
        "manage_settings",
        "manage_backups",
        "view_logs",
        "manage_members",
        "manage_applications",
        "manage_events",
        "manage_certificates",
        "manage_announcements",
        "manage_media",
        "manage_resources",
        "manage_team",
        "manage_leaderboard",
        "manage_messages",
        "manage_content",
    ),
    "admin": (
        "view_dashboard",
        "view_logs",
        "manage_members",
        "manage_applications",
        "manage_events",
        "manage_certificates",
        "manage_announcements",
        "manage_media",
        "manage_resources",
        "manage_team",
        "manage_leaderboard",
        "manage_messages",
        "manage_content",
    ),
    "editor": (
        "view_dashboard",
        "manage_announcements",
        "manage_media",
        "manage_resources",
        "manage_content",
    ),
}

PERMISSION_LABELS = {
    "view_dashboard": "Access admin dashboard",
    "manage_admins": "Manage admin accounts & roles",
    "manage_settings": "Manage website & security settings",
    "manage_backups": "Create & restore database backups",
    "view_logs": "View admin activity logs",
    "manage_members": "Manage Founding & Community members",
    "manage_applications": "Review Founding Member applications",
    "manage_events": "Manage events & registrations",
    "manage_certificates": "Manage & generate certificates",
    "manage_announcements": "Create & publish announcements",
    "manage_media": "Upload & manage media gallery",
    "manage_resources": "Manage learning resources",
    "manage_team": "Manage team directory",
    "manage_leaderboard": "Update leaderboard rankings",
    "manage_messages": "View & manage feedback messages",
    "manage_content": "Edit permitted website content",
}

# Precomputed dummy hash to equalize login timing when a user does not exist.
_DUMMY_HASH = generate_password_hash(secrets.token_urlsafe(32))


def hash_password(plain_password: str) -> str:
    """Hash a password using Werkzeug's default strong algorithm."""
    return generate_password_hash(plain_password)


def verify_password(password_hash: str | None, plain_password: str) -> bool:
    """Verify a plain-text password against a stored Werkzeug hash."""
    target = password_hash or _DUMMY_HASH
    matched = check_password_hash(target, plain_password)
    return bool(password_hash) and matched


def validate_password_strength(password: str) -> str | None:
    """Return an error message if password is too weak, or None if acceptable."""
    if len(password) < 8:
        return "Password must be at least 8 characters long."
    if not any(ch.isalpha() for ch in password) or not any(ch.isdigit() for ch in password):
        return "Password must include at least one letter and one number."
    return None


def get_role_label(role: str | None) -> str:
    return ROLE_LABELS.get((role or "").lower(), "Unknown")


def get_role_permissions(role: str | None) -> tuple[str, ...]:
    return ROLE_PERMISSIONS.get((role or "").lower(), ())


def has_permission(admin, permission: str) -> bool:
    if not admin:
        return False
    role = admin["role"]
    if role == "super_admin":
        return True
    return permission in get_role_permissions(role)


def generate_csrf_token() -> str:
    """Return the session-bound CSRF token, creating one if absent."""
    token = session.get("_csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        session["_csrf_token"] = token
    return token


def validate_csrf_request() -> None:
    """Enforce CSRF token validation on all state-changing HTTP requests."""
    if not current_app.config.get("CSRF_ENABLED", True):
        return
    if request.method not in ("POST", "PUT", "PATCH", "DELETE"):
        return

    expected = session.get("_csrf_token", "")
    provided = request.form.get("csrf_token") or request.headers.get("X-CSRF-Token") or ""
    if not expected or not provided or not hmac.compare_digest(expected, provided):
        abort(403, description="Invalid or missing CSRF token. Please refresh the page and try again.")


def is_safe_next_url(target: str | None) -> bool:
    """Allow only relative internal redirect paths to prevent open redirects."""
    if not target or not target.startswith("/") or target.startswith("//"):
        return False
    parsed = urlparse(target)
    return not parsed.scheme and not parsed.netloc


def load_current_admin():
    """Load the active authenticated admin row (without password_hash) into flask.g."""
    admin_id = session.get("admin_id")
    g.current_admin = None
    if not admin_id:
        return None

    admin = query_one(
        """
        SELECT id, username, email, full_name, role, is_active, created_at, updated_at, last_login
        FROM admins
        WHERE id = ? AND is_active = 1
        """,
        (admin_id,),
    )
    if not admin:
        # Invalidate stale session if account was removed or deactivated.
        session.clear()
        return None

    # Keep session role synchronized with database state.
    session["admin_role"] = admin["role"]
    g.current_admin = admin
    return admin


def login_required(view):
    """Redirect unauthenticated users to the admin login page."""

    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.get("current_admin") is None:
            flash("Please sign in to access the admin area.", "info")
            next_path = request.full_path if request.query_string else request.path
            next_path = next_path.rstrip("?")
            return redirect(url_for("admin.login", next=next_path))
        return view(*args, **kwargs)

    return wrapped


def role_required(*allowed_roles: str):
    """Enforce role-based access control on the backend."""
    allowed = {r.lower() for r in allowed_roles}

    def decorator(view):
        @wraps(view)
        @login_required
        def wrapped(*args, **kwargs):
            admin = g.current_admin
            if admin["role"] not in allowed:
                abort(403, description="You do not have permission to access this section.")
            return view(*args, **kwargs)

        return wrapped

    return decorator


def permission_required(permission: str):
    """Enforce granular capability-based authorization on the backend."""

    def decorator(view):
        @wraps(view)
        @login_required
        def wrapped(*args, **kwargs):
            if not has_permission(g.current_admin, permission):
                abort(403, description="You do not have permission to perform this action.")
            return view(*args, **kwargs)

        return wrapped

    return decorator


def _lockout_cutoff_iso() -> str:
    minutes = current_app.config.get("LOGIN_LOCKOUT_MINUTES", 15)
    cutoff = datetime.now(timezone.utc) - timedelta(minutes=minutes)
    return cutoff.strftime("%Y-%m-%d %H:%M:%S")


def get_client_ip() -> str:
    """Return remote client IP address cleanly."""
    return (request.remote_addr or "unknown")[:64]


def is_login_rate_limited(identifier: str, ip_address: str) -> bool:
    """Check whether too many recent failed logins occurred for this IP or identifier."""
    max_attempts = current_app.config.get("LOGIN_MAX_ATTEMPTS", 5)
    cutoff = _lockout_cutoff_iso()

    # Periodically purge expired rows to keep login_attempts compact.
    execute_db("DELETE FROM login_attempts WHERE attempted_at < ?", (cutoff,))

    ip_count = query_one(
        "SELECT COUNT(*) AS total FROM login_attempts WHERE ip_address = ? AND attempted_at >= ?",
        (ip_address, cutoff),
    )["total"]
    id_count = query_one(
        "SELECT COUNT(*) AS total FROM login_attempts WHERE LOWER(identifier) = LOWER(?) AND attempted_at >= ?",
        (identifier, cutoff),
    )["total"]
    return ip_count >= max_attempts or id_count >= max_attempts


def record_failed_login(identifier: str, ip_address: str) -> None:
    """Log a failed login attempt for rate limiting."""
    execute_db(
        "INSERT INTO login_attempts (identifier, ip_address, attempted_at) VALUES (?, ?, ?)",
        (identifier[:180], ip_address[:64], datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")),
    )


def clear_failed_logins(identifier: str, ip_address: str) -> None:
    """Clear prior failed login records after a successful authentication."""
    execute_db(
        "DELETE FROM login_attempts WHERE LOWER(identifier) = LOWER(?) OR ip_address = ?",
        (identifier[:180], ip_address[:64]),
    )


def apply_security_headers(response):
    """Attach baseline defensive HTTP security headers."""
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    if request.path.startswith("/admin"):
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
        response.headers["Pragma"] = "no-cache"
    return response
