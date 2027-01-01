"""Shared helpers, validators, and reusable database queries across blueprints."""

import re
import threading
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

from flask import current_app, g, url_for

from db import query_all, query_one
from services.storage import is_supabase_path, public_url as supabase_public_url

EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")
PHONE_RE = re.compile(r"^[0-9+\-\s()]{7,20}$")

BRANCH_CHOICES = (
    "Computer Science & Engineering (CSE)",
    "Electronics & Telecommunication (ETC)",
    "Electrical Engineering (EE)",
    "Mechanical Engineering (ME)",
    "Civil Engineering (CE)",
    "Mining Engineering",
    "Other",
)

YEAR_CHOICES = ("1st Year", "2nd Year", "3rd Year", "4th Year")

EXPERIENCE_CHOICES = (
    ("beginner", "Beginner — New to AWS & Cloud"),
    ("intermediate", "Intermediate — Used core AWS services"),
    ("advanced", "Advanced — Built or deployed cloud projects"),
)

# Single source of truth for per-page announcement popup targeting.
POPUP_PAGE_CHOICES = (
    ("home", "Homepage (/)"),
    ("about", "About SBG (/about)"),
    ("events", "Events (/events)"),
    ("certificates", "Certificates (/certificates)"),
    ("announcements", "Announcements (/announcements)"),
    ("media", "Media Gallery (/media)"),
    ("resources", "Learning Resources (/resources)"),
    ("team", "Our Team (/team)"),
    ("leaderboard", "Leaderboard (/leaderboard)"),
    ("contact", "Contact (/contact)"),
    ("join", "Join as Founding Member (/join)"),
)

_ENDPOINT_TO_POPUP_PAGE = {
    "main.home": "home",
    "main.about": "about",
    "main.contact": "contact",
    "community.announcements": "announcements",
    "community.media_gallery": "media",
    "community.resources": "resources",
    "community.team": "team",
    "community.leaderboard": "leaderboard",
    "membership.join": "join",
}


def endpoint_to_popup_page(endpoint: str | None) -> str:
    if not endpoint:
        return ""
    if endpoint in _ENDPOINT_TO_POPUP_PAGE:
        return _ENDPOINT_TO_POPUP_PAGE[endpoint]
    if endpoint.startswith("events."):
        return "events"
    if endpoint.startswith("certificates."):
        return "certificates"
    return ""


def should_display_popup(site_cfg: dict, endpoint: str | None, path: str = "") -> bool:
    """Return True when the announcement popup is enabled for the current public page."""
    if not site_cfg or site_cfg.get("popup_enabled", "0") != "1":
        return False
    if path.startswith("/admin"):
        return False
    if site_cfg.get("popup_target", "website") not in ("website", "both"):
        return False
    raw_pages = (site_cfg.get("popup_pages") or "all").strip().lower()
    if raw_pages == "all":
        return True
    if raw_pages == "none" or not raw_pages:
        return False
    allowed = {p.strip() for p in raw_pages.split(",") if p.strip()}
    page_key = endpoint_to_popup_page(endpoint)
    return bool(page_key and page_key in allowed)


_SETTINGS_TTL_SEC = 15.0
_settings_cache_lock = threading.Lock()
_settings_cache: dict[str, tuple[float, dict[str, str]]] = {}


def _settings_cache_key() -> str:
    url = (current_app.config.get("DATABASE_URL") or "").strip()
    if url:
        return f"pg:{url}"
    return f"sqlite:{current_app.config.get('DATABASE_PATH', '')}"


def invalidate_settings_cache() -> None:
    """Clear both per-request and short-TTL website_settings caches immediately after updates."""
    try:
        g.pop("_site_settings", None)
    except RuntimeError:
        pass
    with _settings_cache_lock:
        _settings_cache.clear()


def get_site_settings() -> dict[str, str]:
    """Load all website_settings rows using per-request + 15s TTL cache (instant invalidation on write)."""
    cached_req = g.get("_site_settings")
    if cached_req is not None:
        return cached_req

    key = _settings_cache_key()
    now = time.monotonic()
    with _settings_cache_lock:
        entry = _settings_cache.get(key)
        if entry is not None and (now - entry[0]) < _SETTINGS_TTL_SEC:
            data = dict(entry[1])
            g._site_settings = data
            return data

    rows = query_all("SELECT setting_key, setting_value FROM website_settings")
    data = {row["setting_key"]: row["setting_value"] for row in rows}
    with _settings_cache_lock:
        _settings_cache[key] = (now, dict(data))
    g._site_settings = data
    return data


def get_unique_founding_cert_count() -> int:
    """Count unique issued Founding Member certificates (deduplicated by member, code, email, or name)."""
    row = query_one(
        """
        SELECT COUNT(DISTINCT
            CASE
                WHEN member_id IS NOT NULL THEN 'M:' || CAST(member_id AS TEXT)
                WHEN NULLIF(TRIM(COALESCE(member_code_ref, '')), '') IS NOT NULL THEN 'C:' || UPPER(TRIM(member_code_ref))
                WHEN NULLIF(TRIM(COALESCE(recipient_email, '')), '') IS NOT NULL THEN 'E:' || LOWER(TRIM(recipient_email))
                ELSE 'N:' || LOWER(TRIM(recipient_name))
            END
        ) AS total
        FROM certificates
        WHERE certificate_type = 'founding_member' AND status = 'issued'
        """
    )
    return int(row["total"]) if row and row["total"] is not None else 0


def get_raw_visits() -> int:
    """Return actual recorded public website visits from daily_visits (cached per request)."""
    cached = g.get("_raw_visits")
    if cached is not None:
        return cached
    row = query_one("SELECT COALESCE(SUM(visits), 0) AS total FROM daily_visits")
    val = int(row["total"]) if row and row["total"] is not None else 0
    g._raw_visits = val
    return val


def get_visitor_count_mode() -> str:
    """Return active visitor counter display mode: 'actual' or 'dummy'."""
    mode = (get_site_settings().get("visitor_count_mode") or "actual").strip().lower()
    return "dummy" if mode == "dummy" else "actual"


def get_dummy_visits() -> int:
    """Return dummy visitor count (raw recorded visits + admin-configured offset)."""
    raw = get_raw_visits()
    try:
        offset = int((get_site_settings().get("visitor_count_offset") or "0") or 0)
    except (ValueError, TypeError):
        offset = 0
    return max(0, raw + offset)


def get_total_visits() -> int:
    """Return public visitor count according to admin mode ('actual' or 'dummy')."""
    if get_visitor_count_mode() == "dummy":
        return get_dummy_visits()
    return get_raw_visits()


def get_community_stats() -> dict:
    """Compute real database-driven homepage statistics in minimal DB round-trips."""
    founding_count = get_unique_founding_cert_count()
    counts_row = query_one(
        """
        SELECT
            (SELECT COUNT(*) FROM events WHERE status IN ('completed', 'ongoing', 'upcoming')) AS total_events,
            (SELECT COUNT(*) FROM events WHERE status = 'completed') AS completed_events,
            (SELECT COUNT(*) FROM certificates WHERE status = 'issued') AS certificates_issued
        """
    )
    top_student = query_one(
        """
        SELECT m.full_name, m.branch, m.year_of_study, l.points, l.events_attended
        FROM leaderboard l
        JOIN members m ON m.id = l.member_id
        WHERE m.status = 'active' AND m.is_deleted = 0 AND l.is_visible = 1
        ORDER BY l.points DESC, l.events_attended DESC, m.full_name ASC
        LIMIT 1
        """
    )
    return {
        "founding_members": founding_count,
        "events_conducted": counts_row["completed_events"] if counts_row else 0,
        "total_events": counts_row["total_events"] if counts_row else 0,
        "certificates_issued": counts_row["certificates_issued"] if counts_row else 0,
        "total_visits": get_total_visits(),
        "top_student": top_student,
    }


def get_leaderboard_entries(limit: int | None = None) -> list:
    """Return active leaderboard rows ordered by points and events attended."""
    sql = """
        SELECT m.id AS member_id, m.full_name, m.branch, m.year_of_study,
               m.member_type, m.avatar_path,
               l.points, l.events_attended, l.badges_count, l.contributions_note
        FROM leaderboard l
        JOIN members m ON m.id = l.member_id
        WHERE m.status = 'active' AND m.is_deleted = 0 AND l.is_visible = 1
        ORDER BY l.points DESC, l.events_attended DESC, m.full_name ASC
    """
    params: tuple = ()
    if limit is not None:
        sql += " LIMIT ?"
        params = (limit,)
    return query_all(sql, params)


def static_asset_exists(relative_path: str | None) -> bool:
    """Verify a stored path exists in Supabase Storage (sb:) or safely inside local static/."""
    if not relative_path:
        return False
    if is_supabase_path(relative_path):
        return bool(supabase_public_url(relative_path))
    cleaned = relative_path.strip().lstrip("/").replace("\\", "/")
    if cleaned.startswith("static/"):
        cleaned = cleaned[len("static/") :]
    static_root = Path(current_app.config["STATIC_DIR"]).resolve()
    try:
        candidate = (static_root / cleaned).resolve()
        candidate.relative_to(static_root)
    except (OSError, ValueError):
        return False
    return candidate.is_file()


def normalize_static_path(relative_path: str | None) -> str:
    """Normalize a stored static asset path for Flask's url_for('static', filename=...)."""
    if not relative_path:
        return ""
    if is_supabase_path(relative_path):
        return relative_path.strip()
    cleaned = relative_path.strip().lstrip("/").replace("\\", "/")
    if cleaned.startswith("static/"):
        cleaned = cleaned[len("static/") :]
    return cleaned


def asset_url(relative_path: str | None) -> str:
    """Resolve either a Supabase Storage path (sb:) or a local static/ path into a browser URL."""
    if not relative_path:
        return ""
    if is_supabase_path(relative_path):
        return supabase_public_url(relative_path)
    return url_for("static", filename=normalize_static_path(relative_path))


def is_valid_email(value: str) -> bool:
    return bool(value and EMAIL_RE.match(value.strip()))


def normalize_email(value: str | None) -> str:
    """Trim and lowercase email addresses consistently for matching and storage."""
    return (value or "").strip().lower()


def normalize_student_id(value: str | None) -> str:
    """Trim, collapse whitespace, and uppercase student/enrollment IDs."""
    return re.sub(r"\s+", "", (value or "").strip()).upper()


def is_valid_phone(value: str) -> bool:
    if not value or not PHONE_RE.match(value.strip()):
        return False
    digits = re.sub(r"\D", "", value)
    return 10 <= len(digits) <= 15


def generate_application_code(app_id: int, year: str | None = None) -> str:
    """Format a deterministic unique application identifier (e.g. APP-2026-0001)."""
    yr = (year or str(datetime.now().year))[:4]
    return f"APP-{yr}-{app_id:04d}"


def generate_member_code(conn, member_type: str = "founding", year: str | None = None) -> str:
    """Generate the next unique immutable member code inside an active SQLite transaction."""
    prefix = "FM" if member_type == "founding" else "CM"
    yr = (year or str(datetime.now().year))[:4]
    pattern = f"SBG-{prefix}-{yr}-%"
    rows = conn.execute(
        "SELECT member_code FROM members WHERE member_code LIKE ?",
        (pattern,),
    ).fetchall()
    max_seq = 0
    for row in rows:
        parts = (row[0] or "").split("-")
        if len(parts) == 4 and parts[3].isdigit():
            max_seq = max(max_seq, int(parts[3]))
    return f"SBG-{prefix}-{yr}-{max_seq + 1:04d}"


def is_valid_url(value: str) -> bool:
    if not value:
        return True
    parsed = urlparse(value.strip())
    return parsed.scheme in ("http", "https") and bool(parsed.netloc)


def format_display_date(value: str | None, fmt: str = "%d %b %Y") -> str:
    """Format ISO date strings or date/datetime objects cleanly for display."""
    if not value:
        return ""
    if hasattr(value, "strftime"):
        return value.strftime(fmt)
    raw = str(value).strip()
    for pattern in ("%Y-%m-%d", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(raw[:19], pattern).strftime(fmt)
        except ValueError:
            continue
    return raw


def branch_short(branch: str | None) -> str:
    """Extract concise branch abbreviation like 'CSE' from full label."""
    if not branch:
        return ""
    match = re.search(r"\(([^)]+)\)", branch)
    return match.group(1) if match else branch


def clean_form_text(form, key: str, max_len: int = 500) -> str:
    """Trim and bound a text form input."""
    return (form.get(key) or "").strip()[:max_len]


def get_event_registration_count(event_id: int) -> int:
    row = query_one(
        "SELECT COUNT(*) AS total FROM event_registrations WHERE event_id = ? AND status != 'cancelled'",
        (event_id,),
    )
    return row["total"] if row else 0
