"""Shared database connection manager supporting Supabase PostgreSQL and local SQLite fallback.

When ``DATABASE_URL`` is set to a ``postgres://`` or ``postgresql://`` URI (Render / Supabase),
all queries automatically run against PostgreSQL with SSL, ``dict_row``, and parameterized
placeholders. When unset, the app falls back cleanly to local SQLite for offline development.
"""

import re
import sqlite3
import threading
from pathlib import Path

from flask import current_app, g

try:
    import psycopg
    from psycopg.rows import dict_row

    HAS_PSYCOPG = True
    DB_INTEGRITY_ERRORS = (sqlite3.IntegrityError, psycopg.IntegrityError)
except ImportError:  # pragma: no cover
    psycopg = None
    dict_row = None
    HAS_PSYCOPG = False
    DB_INTEGRITY_ERRORS = (sqlite3.IntegrityError,)

SCHEMA_FILE = Path(__file__).resolve().parent / "schema.sql"
SCHEMA_PG_FILE = Path(__file__).resolve().parent / "schema_pg.sql"

_PG_NOW_TS = "to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS')"
_PG_NOW_DATE = "to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD')"

# Tables that do NOT have an `id` column (skip auto RETURNING id on INSERT).
_TABLES_WITHOUT_ID = frozenset({"website_settings", "daily_visits"})

DEFAULT_SETTINGS = (
    ("site_name", "AWS Student Builder Group", "text", "Primary community brand name"),
    ("college_name", "GEC Ambikapur", "text", "Short college name shown in header & hero"),
    ("college_full_name", "Government Engineering College, Ambikapur", "text", "Full institution name"),
    (
        "hero_tagline",
        "Empowering students through cloud computing, innovation and collaboration.",
        "textarea",
        "Short subtitle displayed in the homepage hero section",
    ),
    ("motto", "Build. Learn. Connect.", "text", "Community motto"),
    (
        "footer_tagline",
        "Together, we build a stronger tech community.",
        "text",
        "Centered message in the website footer",
    ),
    (
        "about_summary",
        "AWS Student Builder Group at Government Engineering College, Ambikapur is a student-led "
        "technical community focused on hands-on cloud computing, AWS services, collaborative "
        "projects, and career readiness.",
        "textarea",
        "Summary paragraph displayed on the About page",
    ),
    ("campus_image_path", "", "path", "Relative path under static/ for the real college campus hero photo"),
    (
        "certificate_template_path",
        "",
        "path",
        "Relative path for the original Canva Founding Member certificate background (future PDF engine)",
    ),
    ("contact_email", "", "text", "Official community email address"),
    ("contact_phone", "", "text", "Official community contact phone"),
    ("contact_location", "Government Engineering College, Ambikapur, Chhattisgarh", "text", "Campus location"),
    ("social_linkedin", "", "url", "LinkedIn profile or page URL"),
    ("social_instagram", "", "url", "Instagram page URL"),
    ("social_youtube", "", "url", "YouTube channel URL"),
    ("social_github", "", "url", "GitHub organization URL"),
    ("social_whatsapp", "", "url", "Official WhatsApp group or channel invite URL"),
    ("whatsapp_float_enabled", "1", "boolean", "Show floating pulsing WhatsApp join button on public website (1=on, 0=off)"),
    ("whatsapp_float_label", "Join WhatsApp", "text", "Hover label shown beside the floating WhatsApp button"),
    ("applications_open", "1", "boolean", "Toggle public Founding Member applications (1=open, 0=closed)"),
    ("founding_member_form_url", "", "url", "Google Form URL for Founding Member applications (replaces default form)"),
    ("hero_primary_cta_text", "Join as Founding Member", "text", "Primary hero button label"),
    ("hero_primary_cta_url", "/join", "text", "Primary hero button destination"),
    ("hero_secondary_cta_text", "Explore Events", "text", "Secondary hero button label"),
    ("hero_secondary_cta_url", "/events/", "text", "Secondary hero button destination"),
    (
        "about_mission",
        "We exist to bridge classroom engineering concepts with practical, industry-aligned cloud skills. "
        "Through peer-led workshops, architectural study jams, certification prep tracks, and real student "
        "projects, we help every student build confidence on AWS.",
        "textarea",
        "Mission text displayed on the About page",
    ),
    (
        "about_vision",
        "To build a thriving, inclusive student cloud community where engineering students learn by doing, "
        "mentor one another, and launch impactful technology careers.",
        "textarea",
        "Vision text displayed on the About page",
    ),
    ("site_logo_path", "", "path", "Optional custom logo image uploaded via Media Manager"),
    ("show_stats_section", "1", "boolean", "Show Statistics strip on homepage"),
    ("show_total_visitors", "1", "boolean", "Show Total Visitors counter publicly on homepage & footer (1=public, 0=hidden)"),
    ("visitor_count_mode", "actual", "text", "Visitor counter display mode: actual (real tracked visits) or dummy (custom count)"),
    ("visitor_count_offset", "0", "text", "Offset applied to recorded daily_visits when visitor_count_mode is dummy"),
    ("show_events_section", "1", "boolean", "Show Upcoming Events section on homepage"),
    ("show_quick_access_section", "1", "boolean", "Show Quick Access tiles on homepage"),
    ("show_announcements_section", "1", "boolean", "Show Latest Announcements section on homepage"),
    ("show_leaderboard_section", "1", "boolean", "Show Community Leaderboard section on homepage"),
    ("show_gallery_section", "1", "boolean", "Show Media Gallery section on homepage"),
    ("show_join_cta_section", "1", "boolean", "Show Join AWS Community CTA card on homepage"),
    ("show_cert_stats_section", "1", "boolean", "Show Statistics strip on public Certificate page"),
    ("show_cert_issued_stat", "1", "boolean", "Show Issued Certificates count card"),
    ("show_cert_founding_stat", "1", "boolean", "Show Founding Certificates count card"),
    ("show_cert_events_stat", "1", "boolean", "Show Event Certificates count card"),
    ("show_cert_downloads_stat", "0", "boolean", "Show Total Downloads count card on public Certificate page"),
    ("show_recent_certificates", "0", "boolean", "Show Recently Issued Certificates list before search (0=hidden for privacy)"),
    ("show_cert_how_to", "1", "boolean", "Show How to Download card on public Certificate page"),
    ("maintenance_mode", "0", "boolean", "Enable maintenance screen for public visitors (1=on, 0=off)"),
    ("maintenance_heading", "We'll Be Right Back!", "text", "Heading shown on the public maintenance page"),
    (
        "maintenance_message",
        "We are updating the AWS Student Builder Group portal. Please check back shortly.",
        "textarea",
        "Message displayed when maintenance mode is enabled",
    ),
    ("maintenance_image_path", "", "path", "Optional banner image shown on the maintenance page"),
    ("maintenance_show_image", "1", "boolean", "Show uploaded banner image on maintenance page"),
    ("maintenance_show_announcement", "0", "boolean", "Show announcement block on maintenance page"),
    ("maintenance_announcement_title", "", "text", "Optional announcement title on maintenance page"),
    ("maintenance_announcement_body", "", "textarea", "Optional announcement details on maintenance page"),
    ("maintenance_show_link", "0", "boolean", "Show external CTA button on maintenance page"),
    ("maintenance_button_text", "Learn More", "text", "Button label for maintenance page external link"),
    ("maintenance_button_url", "", "url", "External URL for maintenance page button"),
    ("popup_enabled", "0", "boolean", "Enable announcement/promotional popup modal"),
    ("popup_target", "website", "text", "Where popup appears: website, maintenance, or both"),
    ("popup_pages", "all", "text", "Comma-separated public page keys where popup appears (or 'all' / 'none')"),
    ("popup_title", "", "text", "Announcement popup title"),
    ("popup_description", "", "textarea", "Announcement popup description"),
    ("popup_image_path", "", "path", "Optional image displayed inside the announcement popup"),
    ("popup_button_text", "Learn More", "text", "Announcement popup CTA button text"),
    ("popup_button_url", "", "url", "Announcement popup clickable external URL"),
    ("hero_slider_enabled", "1", "boolean", "Enable sliding picture showcase in the homepage hero"),
    ("hero_slider_mode", "background", "text", "Slider display mode: background (entire hero) or card (right frame)"),
    ("hero_slider_limit", "5", "text", "Maximum number of pictures shown in the hero slider (1-20)"),
    ("hero_slider_interval", "4", "text", "Seconds each slide stays visible before transitioning (2-30)"),
    ("hero_slider_category", "", "text", "Media Manager category for hero slides (empty = all published)"),
    ("hero_slider_border_width", "3", "text", "Hero slider border width in pixels (0-12)"),
    ("hero_slider_border_style", "solid", "text", "Hero slider border style: solid, dashed, double, none"),
    ("hero_slider_border_color", "#ffffff", "text", "Hero slider border hex color"),
    ("hero_slider_border_radius", "24", "text", "Hero slider corner radius in pixels (0-40)"),
    ("hero_slider_show_controls", "1", "boolean", "Show previous/next arrows and dots on the hero slider"),
)

# Official public AWS documentation & learning links (factual external resources, zero fake data).
DEFAULT_RESOURCES = (
    (
        "AWS Skill Builder",
        "Cloud Fundamentals",
        "course",
        "beginner",
        "Official AWS learning center featuring 600+ free digital courses, ramp-up guides, and hands-on learning plans.",
        "https://skillbuilder.aws/",
        1,
        1,
    ),
    (
        "AWS Cloud Practitioner Essentials",
        "Certifications",
        "course",
        "beginner",
        "Foundational course covering AWS cloud concepts, core services, security, architecture, pricing, and support.",
        "https://explore.skillbuilder.aws/learn/course/external/view/elearning/134/aws-cloud-practitioner-essentials",
        1,
        2,
    ),
    (
        "AWS Documentation",
        "Core Services",
        "documentation",
        "beginner",
        "Comprehensive official reference guides, API docs, and tutorials for every AWS service.",
        "https://docs.aws.amazon.com/",
        1,
        3,
    ),
    (
        "AWS Free Tier",
        "Hands-on Practice",
        "tool",
        "beginner",
        "Explore and experiment with select AWS services at no cost to build real cloud prototypes.",
        "https://aws.amazon.com/free/",
        0,
        4,
    ),
    (
        "AWS Architecture Center",
        "Architecture",
        "guide",
        "intermediate",
        "Reference architectures, best practices, and Well-Architected Framework guidance curated by AWS experts.",
        "https://aws.amazon.com/architecture/",
        0,
        5,
    ),
    (
        "AWS Educate",
        "Student Programs",
        "lab",
        "beginner",
        "Free cloud learning pathway designed specifically for students to build in-demand skills with zero credit card required.",
        "https://aws.amazon.com/education/awseducate/",
        1,
        6,
    ),
)


def is_postgres() -> bool:
    """Return True when the active app is configured to use Supabase PostgreSQL."""
    url = (current_app.config.get("DATABASE_URL") or "").strip()
    return url.startswith(("postgresql://", "postgres://"))


def _adapt_sql_for_pg(sql: str) -> tuple[str, bool]:
    """Translate minor SQLite dialect idioms cleanly into PostgreSQL SQL.

    Returns (adapted_sql, returns_id_automatically).
    """
    s = sql.strip()
    upper = s.upper()

    if upper == "BEGIN IMMEDIATE":
        return "BEGIN", False

    # Replace SQLite date/time functions cleanly with type-safe PostgreSQL expressions
    s = re.sub(r"\bdatetime\s*\(\s*'now'\s*\)", _PG_NOW_TS, s, flags=re.IGNORECASE)
    s = re.sub(r"\bdate\s*\(\s*'now'\s*\)", "CURRENT_DATE", s, flags=re.IGNORECASE)
    s = re.sub(r"\bdate\s*\(\s*([A-Za-z_][A-Za-z0-9_.]*)\s*\)", r"NULLIF(\1, '')::date", s, flags=re.IGNORECASE)

    # Replace SQLite `IS ?` with PostgreSQL null-safe equality
    s = re.sub(r"\bIS\s+\?", "IS NOT DISTINCT FROM ?", s, flags=re.IGNORECASE)

    # Replace `INSERT OR IGNORE INTO` -> `INSERT INTO ... ON CONFLICT DO NOTHING`
    is_insert_ignore = False
    if re.search(r"^\s*INSERT\s+OR\s+IGNORE\s+INTO\b", s, flags=re.IGNORECASE):
        s = re.sub(r"^\s*INSERT\s+OR\s+IGNORE\s+INTO\b", "INSERT INTO", s, flags=re.IGNORECASE)
        is_insert_ignore = True

    # Convert positional `?` placeholders -> `%s` (skipping single-quoted string literals)
    out = []
    in_quote = False
    i = 0
    while i < len(s):
        ch = s[i]
        if ch == "'":
            out.append(ch)
            if in_quote and i + 1 < len(s) and s[i + 1] == "'":
                out.append("'")
                i += 2
                continue
            in_quote = not in_quote
        elif ch == "?" and not in_quote:
            out.append("%s")
        elif ch == "%" and not in_quote:
            out.append("%%")
        else:
            out.append(ch)
        i += 1
    s = "".join(out)

    if is_insert_ignore and "ON CONFLICT" not in s.upper():
        s = s.rstrip(";") + " ON CONFLICT DO NOTHING"

    # Append RETURNING id on normal INSERTs so .lastrowid works identically to SQLite
    wants_returning_id = False
    m_ins = re.match(r"^\s*INSERT\s+INTO\s+([A-Za-z_][A-Za-z0-9_]*)\b", s, flags=re.IGNORECASE)
    if m_ins and not is_insert_ignore and "RETURNING " not in s.upper():
        tbl = m_ins.group(1).lower()
        if tbl not in _TABLES_WITHOUT_ID:
            s = s.rstrip(";") + " RETURNING id"
            wants_returning_id = True

    return s, wants_returning_id


class _PgRow(dict):
    """Row compatible with both dict-key (row['col']) and positional index (row[0]) access."""

    def __init__(self, data: dict):
        super().__init__(data)
        self._values = tuple(data.values())

    def __getitem__(self, key):
        if isinstance(key, int):
            return self._values[key]
        return super().__getitem__(key)


class _PgCursorWrapper:
    def __init__(self, cursor, lastrowid=None):
        self._cursor = cursor
        self.lastrowid = lastrowid

    @property
    def rowcount(self) -> int:
        return self._cursor.rowcount

    def fetchone(self):
        row = self._cursor.fetchone()
        return _PgRow(row) if isinstance(row, dict) else row

    def fetchall(self):
        rows = self._cursor.fetchall()
        return [_PgRow(r) if isinstance(r, dict) else r for r in rows]


class _PgConnectionWrapper:
    """Thin psycopg connection wrapper matching the sqlite3 interface used across blueprints."""

    def __init__(self, raw_conn):
        self._conn = raw_conn

    @property
    def closed(self) -> bool:
        return bool(getattr(self._conn, "closed", False))

    @property
    def broken(self) -> bool:
        return bool(getattr(self._conn, "broken", False))

    def execute(self, sql: str, params=()):
        pg_sql, wants_id = _adapt_sql_for_pg(sql)
        cur = self._conn.cursor(row_factory=dict_row)
        cur.execute(pg_sql, tuple(params) if params else None)
        last_id = None
        if wants_id:
            fetched = cur.fetchone()
            if fetched is not None:
                last_id = fetched["id"] if isinstance(fetched, dict) else fetched[0]
        return _PgCursorWrapper(cur, lastrowid=last_id)

    def executemany(self, sql: str, seq_of_params):
        pg_sql, _ = _adapt_sql_for_pg(sql)
        # Strip RETURNING id for executemany
        pg_sql = re.sub(r"\s+RETURNING\s+id\s*$", "", pg_sql, flags=re.IGNORECASE)
        cur = self._conn.cursor()
        cur.executemany(pg_sql, seq_of_params)
        return cur

    def executescript(self, script_sql: str):
        cur = self._conn.cursor()
        cur.execute(script_sql)
        return cur

    def commit(self):
        self._conn.commit()

    def rollback(self):
        self._conn.rollback()

    def close(self):
        self._conn.close()


_pg_local = threading.local()


def _open_pg_connection(database_url: str) -> _PgConnectionWrapper:
    if not HAS_PSYCOPG:
        raise RuntimeError(
            "DATABASE_URL points to PostgreSQL, but 'psycopg' is not installed. Run: pip install psycopg[binary]"
        )
    # Require SSL for Supabase / cloud Postgres unless explicitly disabled (e.g. localhost testing)
    kwargs = {
        "connect_timeout": 10,
        "prepare_threshold": None,  # Required for Supabase Transaction Pooler (port 6543)
        "keepalives": 1,
        "keepalives_idle": 30,
        "keepalives_interval": 10,
        "keepalives_count": 3,
    }
    if "sslmode=" not in database_url and "localhost" not in database_url and "127.0.0.1" not in database_url:
        kwargs["sslmode"] = "require"
    raw = psycopg.connect(database_url, **kwargs)
    return _PgConnectionWrapper(raw)


def _get_warm_pg_connection(database_url: str) -> _PgConnectionWrapper:
    """Reuse a persistent thread-local PostgreSQL connection to avoid TLS handshake per request."""
    cached = getattr(_pg_local, "conn", None)
    cached_url = getattr(_pg_local, "url", None)
    if cached is not None and cached_url == database_url and not cached.closed and not cached.broken:
        return cached
    if cached is not None:
        try:
            cached.close()
        except Exception:
            pass
    conn = _open_pg_connection(database_url)
    _pg_local.conn = conn
    _pg_local.url = database_url
    return conn


def get_db():
    """Return the request-scoped DB connection (warm pooled PostgreSQL or SQLite fallback)."""
    if "db" not in g:
        if is_postgres():
            db_url = current_app.config["DATABASE_URL"]
            g.db = _get_warm_pg_connection(db_url)
            g._db_is_pg = True
        else:
            db_path = Path(current_app.config["DATABASE_PATH"])
            db_path.parent.mkdir(parents=True, exist_ok=True)
            conn = sqlite3.connect(db_path, timeout=15.0)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA busy_timeout = 5000;")
            conn.execute("PRAGMA foreign_keys = ON;")
            conn.execute("PRAGMA journal_mode = WAL;")
            g.db = conn
            g._db_is_pg = False
    return g.db


def close_db(exc=None) -> None:
    """Cleanly return warm PostgreSQL connection or close SQLite connection at teardown."""
    conn = g.pop("db", None)
    was_pg = g.pop("_db_is_pg", False)
    if conn is None:
        return
    if was_pg:
        try:
            if exc is not None or conn.closed or conn.broken:
                try:
                    conn.rollback()
                except Exception:
                    pass
                if conn.closed or conn.broken:
                    try:
                        conn.close()
                    except Exception:
                        pass
                    _pg_local.conn = None
            else:
                # Reset any lingering read transaction so connection stays idle & healthy
                conn.rollback()
        except Exception:
            try:
                conn.close()
            except Exception:
                pass
            _pg_local.conn = None
    else:
        try:
            conn.close()
        except Exception:
            pass


def query_all(sql: str, params: tuple = ()) -> list:
    """Execute a SELECT query and return all matching rows."""
    return get_db().execute(sql, params).fetchall()


def query_one(sql: str, params: tuple = ()):
    """Execute a SELECT query and return the first row or None."""
    return get_db().execute(sql, params).fetchone()


def execute_db(sql: str, params: tuple = ()) -> int | None:
    """Execute a write query, commit, and return inserted row ID (when applicable)."""
    conn = get_db()
    cursor = conn.execute(sql, params)
    conn.commit()
    return cursor.lastrowid


def db_health_status() -> dict:
    """Verify live database connectivity safely without leaking credentials."""
    backend = "postgresql" if is_postgres() else "sqlite"
    try:
        row = query_one("SELECT 1 AS ok")
        ok = bool(row and row["ok"] == 1)
        return {"backend": backend, "ok": ok, "error": None if ok else "Unexpected query result"}
    except Exception as exc:
        current_app.logger.error("Database health check failed (%s): %s", backend, exc)
        return {"backend": backend, "ok": False, "error": "Database connection failed"}


def _ensure_column(conn: sqlite3.Connection, table: str, column: str, definition: str) -> None:
    """Idempotently add a column to an existing SQLite table without altering existing rows."""
    cols = {row[1] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
    if column not in cols:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")


def _seed_defaults(conn) -> None:
    """Seed default website_settings (INSERT OR IGNORE) and AWS learning resources if empty."""
    conn.executemany(
        """
        INSERT OR IGNORE INTO website_settings (setting_key, setting_value, value_type, description)
        VALUES (?, ?, ?, ?)
        """,
        DEFAULT_SETTINGS,
    )
    resource_count = conn.execute("SELECT COUNT(*) FROM resources").fetchone()[0]
    if resource_count == 0:
        conn.executemany(
            """
            INSERT INTO resources
                (title, category, resource_type, difficulty, description, url, is_featured, sort_order)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            DEFAULT_RESOURCES,
        )
    conn.commit()


def _init_postgres(app) -> None:
    """Initialize Supabase PostgreSQL schema and seed defaults idempotently."""
    with app.app_context():
        conn = get_db()
        conn.executescript(SCHEMA_PG_FILE.read_text(encoding="utf-8"))
        # Safe additive migrations for existing live Supabase PostgreSQL tables
        for col_sql in (
            "ALTER TABLE team_members ADD COLUMN IF NOT EXISTS ring_color TEXT DEFAULT ''",
            "ALTER TABLE team_members ADD COLUMN IF NOT EXISTS ring_color_2 TEXT DEFAULT ''",
            "ALTER TABLE team_members ADD COLUMN IF NOT EXISTS ring_style TEXT DEFAULT 'dashed'",
            "ALTER TABLE team_members ADD COLUMN IF NOT EXISTS ring_width INTEGER NOT NULL DEFAULT 3",
            "ALTER TABLE team_members ADD COLUMN IF NOT EXISTS ring_speed INTEGER NOT NULL DEFAULT 13",
            "ALTER TABLE team_members ADD COLUMN IF NOT EXISTS ring_direction TEXT DEFAULT 'normal'",
            "ALTER TABLE founding_member_applications ADD COLUMN IF NOT EXISTS college_name TEXT DEFAULT ''",
            "ALTER TABLE members ADD COLUMN IF NOT EXISTS college_name TEXT DEFAULT ''",
            "ALTER TABLE members ADD COLUMN IF NOT EXISTS is_deleted INTEGER NOT NULL DEFAULT 0",
            "ALTER TABLE members ADD COLUMN IF NOT EXISTS deleted_at TEXT",
        ):
            conn.execute(col_sql)
        conn.commit()
        _seed_defaults(conn)


def _init_sqlite(app) -> None:
    """Initialize local SQLite schema, additive migrations, and seed defaults."""
    db_path = Path(app.config["DATABASE_PATH"])
    db_path.parent.mkdir(parents=True, exist_ok=True)

    with app.app_context():
        conn = get_db()
        conn.executescript(SCHEMA_FILE.read_text(encoding="utf-8"))
        # Safe additive Phase 3 column migrations (never drops or rewrites existing data)
        _ensure_column(conn, "events", "is_published", "INTEGER NOT NULL DEFAULT 1")
        _ensure_column(conn, "events", "registration_url", "TEXT DEFAULT ''")
        _ensure_column(conn, "announcements", "image_path", "TEXT DEFAULT ''")
        _ensure_column(conn, "leaderboard", "is_visible", "INTEGER NOT NULL DEFAULT 1")
        # Safe additive Team concentric ring customization columns
        _ensure_column(conn, "team_members", "ring_color", "TEXT DEFAULT ''")
        _ensure_column(conn, "team_members", "ring_color_2", "TEXT DEFAULT ''")
        _ensure_column(conn, "team_members", "ring_style", "TEXT DEFAULT 'dashed'")
        _ensure_column(conn, "team_members", "ring_width", "INTEGER NOT NULL DEFAULT 3")
        _ensure_column(conn, "team_members", "ring_speed", "INTEGER NOT NULL DEFAULT 13")
        _ensure_column(conn, "team_members", "ring_direction", "TEXT DEFAULT 'normal'")
        # Safe additive Phase 4 Founding Member workflow columns
        _ensure_column(conn, "founding_member_applications", "application_code", "TEXT DEFAULT ''")
        _ensure_column(conn, "founding_member_applications", "personal_email", "TEXT DEFAULT ''")
        _ensure_column(conn, "founding_member_applications", "college_name", "TEXT DEFAULT ''")
        _ensure_column(conn, "members", "member_code", "TEXT DEFAULT ''")
        _ensure_column(conn, "members", "personal_email", "TEXT DEFAULT ''")
        _ensure_column(conn, "members", "college_name", "TEXT DEFAULT ''")
        _ensure_column(conn, "members", "is_deleted", "INTEGER NOT NULL DEFAULT 0")
        _ensure_column(conn, "members", "deleted_at", "TEXT")
        _ensure_column(conn, "members", "application_id", "INTEGER REFERENCES founding_member_applications (id) ON DELETE SET NULL")
        _ensure_column(conn, "members", "approved_at", "TEXT")
        conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_fma_code ON founding_member_applications (application_code) WHERE application_code != ''"
        )
        conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_members_code ON members (member_code) WHERE member_code != ''"
        )
        for row in conn.execute(
            "SELECT id, created_at FROM founding_member_applications WHERE application_code IS NULL OR application_code = ''"
        ).fetchall():
            yr = (row[1] or "2026")[:4]
            conn.execute(
                "UPDATE founding_member_applications SET application_code = ? WHERE id = ?",
                (f"APP-{yr}-{row[0]:04d}", row[0]),
            )
        existing_seq: dict[tuple[str, str], int] = {}
        for row in conn.execute(
            "SELECT member_code FROM members WHERE member_code IS NOT NULL AND member_code != ''"
        ).fetchall():
            parts = row[0].split("-")
            if len(parts) == 4 and parts[3].isdigit():
                key = (parts[1], parts[2])
                existing_seq[key] = max(existing_seq.get(key, 0), int(parts[3]))
        for row in conn.execute(
            "SELECT id, member_type, joined_at FROM members WHERE member_code IS NULL OR member_code = '' ORDER BY id ASC"
        ).fetchall():
            prefix = "FM" if row[1] == "founding" else "CM"
            yr = (row[2] or "2026")[:4]
            key = (prefix, yr)
            next_num = existing_seq.get(key, 0) + 1
            existing_seq[key] = next_num
            conn.execute(
                "UPDATE members SET member_code = ? WHERE id = ?",
                (f"SBG-{prefix}-{yr}-{next_num:04d}", row[0]),
            )
        for app_row in conn.execute(
            "SELECT id, member_id, reviewed_at, created_at FROM founding_member_applications WHERE status = 'approved' AND member_id IS NOT NULL"
        ).fetchall():
            conn.execute(
                """
                UPDATE members
                SET application_id = COALESCE(application_id, ?),
                    approved_at = COALESCE(approved_at, ?, ?)
                WHERE id = ?
                """,
                (app_row[0], app_row[2], app_row[3], app_row[1]),
            )
        # Safe additive Phase 5 Automated Certificate Generation columns
        _ensure_column(conn, "certificate_templates", "width_px", "INTEGER NOT NULL DEFAULT 0")
        _ensure_column(conn, "certificate_templates", "height_px", "INTEGER NOT NULL DEFAULT 0")
        _ensure_column(conn, "certificate_templates", "field_config", "TEXT DEFAULT ''")
        _ensure_column(conn, "certificates", "template_id", "INTEGER REFERENCES certificate_templates (id) ON DELETE SET NULL")
        _ensure_column(conn, "certificates", "member_code_ref", "TEXT DEFAULT ''")
        _ensure_column(conn, "certificates", "created_by", "TEXT DEFAULT ''")
        _ensure_column(conn, "certificates", "revoked_at", "TEXT")
        conn.execute("DROP INDEX IF EXISTS idx_certs_active_member_type")
        conn.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS idx_certs_active_member_founding
            ON certificates (member_id, certificate_type)
            WHERE member_id IS NOT NULL AND certificate_type = 'founding_member' AND status = 'issued'
            """
        )
        conn.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS idx_certs_active_event_recipient
            ON certificates (event_id, LOWER(recipient_email), certificate_type)
            WHERE event_id IS NOT NULL AND recipient_email != '' AND status = 'issued'
            """
        )
        tpl_sql_row = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='certificate_templates'"
        ).fetchone()
        if tpl_sql_row and "'volunteer'" not in (tpl_sql_row[0] or ""):
            conn.execute("PRAGMA foreign_keys = OFF;")
            conn.execute(
                """
                CREATE TABLE certificate_templates_new (
                    id           INTEGER PRIMARY KEY AUTOINCREMENT,
                    template_key TEXT NOT NULL UNIQUE,
                    name         TEXT NOT NULL,
                    category     TEXT NOT NULL DEFAULT 'founding_member'
                                 CHECK (category IN ('founding_member', 'participation', 'volunteer', 'speaker', 'organizer', 'core_team', 'appreciation', 'winner', 'other')),
                    file_path    TEXT NOT NULL,
                    description  TEXT DEFAULT '',
                    is_active    INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
                    width_px     INTEGER NOT NULL DEFAULT 0,
                    height_px    INTEGER NOT NULL DEFAULT 0,
                    field_config TEXT DEFAULT '',
                    uploaded_at  TEXT NOT NULL DEFAULT (datetime('now')),
                    updated_at   TEXT NOT NULL DEFAULT (datetime('now'))
                )
                """
            )
            conn.execute(
                """
                INSERT INTO certificate_templates_new
                    (id, template_key, name, category, file_path, description, is_active, width_px, height_px, field_config, uploaded_at, updated_at)
                SELECT id, template_key, name, category, file_path, description, is_active, width_px, height_px, field_config, uploaded_at, updated_at
                FROM certificate_templates
                """
            )
            conn.execute("DROP TABLE certificate_templates")
            conn.execute("ALTER TABLE certificate_templates_new RENAME TO certificate_templates")
            conn.execute("PRAGMA foreign_keys = ON;")

        cert_sql_row = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='certificates'"
        ).fetchone()
        if cert_sql_row and "'volunteer'" not in (cert_sql_row[0] or ""):
            conn.execute("PRAGMA foreign_keys = OFF;")
            conn.execute(
                """
                CREATE TABLE certificates_new (
                    id                INTEGER PRIMARY KEY AUTOINCREMENT,
                    certificate_id    TEXT NOT NULL UNIQUE COLLATE NOCASE,
                    member_id         INTEGER REFERENCES members (id) ON DELETE SET NULL,
                    event_id          INTEGER REFERENCES events (id) ON DELETE SET NULL,
                    recipient_name    TEXT NOT NULL,
                    recipient_email   TEXT DEFAULT '' COLLATE NOCASE,
                    certificate_type  TEXT NOT NULL DEFAULT 'participation'
                                      CHECK (certificate_type IN ('founding_member', 'participation', 'volunteer', 'speaker', 'organizer', 'core_team', 'appreciation', 'winner', 'other')),
                    title             TEXT NOT NULL DEFAULT '',
                    issue_date        TEXT NOT NULL DEFAULT (date('now')),
                    template_key      TEXT NOT NULL DEFAULT 'default',
                    pdf_path          TEXT DEFAULT '',
                    verification_hash TEXT DEFAULT '',
                    status            TEXT NOT NULL DEFAULT 'pending_generation'
                                      CHECK (status IN ('pending_generation', 'issued', 'revoked')),
                    otp_required      INTEGER NOT NULL DEFAULT 1 CHECK (otp_required IN (0, 1)),
                    download_count    INTEGER NOT NULL DEFAULT 0 CHECK (download_count >= 0),
                    template_id       INTEGER REFERENCES certificate_templates (id) ON DELETE SET NULL,
                    member_code_ref   TEXT DEFAULT '',
                    created_by        TEXT DEFAULT '',
                    revoked_at        TEXT,
                    created_at        TEXT NOT NULL DEFAULT (datetime('now')),
                    updated_at        TEXT NOT NULL DEFAULT (datetime('now'))
                )
                """
            )
            conn.execute(
                """
                INSERT INTO certificates_new
                    (id, certificate_id, member_id, event_id, recipient_name, recipient_email,
                     certificate_type, title, issue_date, template_key, pdf_path, verification_hash,
                     status, otp_required, download_count, template_id, member_code_ref, created_by,
                     revoked_at, created_at, updated_at)
                SELECT id, certificate_id, member_id, event_id, recipient_name, recipient_email,
                       certificate_type, title, issue_date, template_key, pdf_path, verification_hash,
                       status, otp_required, download_count, template_id, member_code_ref, created_by,
                       revoked_at, created_at, updated_at
                FROM certificates
                """
            )
            conn.execute("DROP TABLE certificates")
            conn.execute("ALTER TABLE certificates_new RENAME TO certificates")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_certificates_code ON certificates (certificate_id)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_certificates_status ON certificates (status, issue_date DESC)")
            conn.execute(
                """
                CREATE UNIQUE INDEX IF NOT EXISTS idx_certs_active_member_founding
                ON certificates (member_id, certificate_type)
                WHERE member_id IS NOT NULL AND certificate_type = 'founding_member' AND status = 'issued'
                """
            )
            conn.execute("PRAGMA foreign_keys = ON;")

        from services.certificate_generator import default_field_config, get_image_dimensions
        import json as _json
        static_root = Path(app.config["STATIC_DIR"]).resolve()
        for row in conn.execute(
            "SELECT id, file_path, category, width_px, height_px, field_config FROM certificate_templates"
        ).fetchall():
            tid, fpath, cat, wpx, hpx, fcfg = row
            if fpath and str(fpath).startswith("sb:"):
                continue
            abs_img = (static_root / fpath.lstrip("/")).resolve()
            if (not wpx or not hpx) and abs_img.is_file():
                try:
                    wpx, hpx = get_image_dimensions(abs_img)
                    conn.execute(
                        "UPDATE certificate_templates SET width_px=?, height_px=? WHERE id=?",
                        (wpx, hpx, tid),
                    )
                except Exception:
                    pass
            if not fcfg and wpx and hpx:
                cfg = default_field_config(wpx, hpx, cat)
                conn.execute(
                    "UPDATE certificate_templates SET field_config=? WHERE id=?",
                    (_json.dumps(cfg), tid),
                )
        _seed_defaults(conn)


def init_db(app) -> None:
    """Initialize local asset dirs (for fallback) and idempotently prepare PostgreSQL or SQLite."""
    upload_root = Path(app.config["UPLOAD_ROOT"])
    for subdir in app.config.get("UPLOAD_SUBDIRS", ()):
        (upload_root / subdir).mkdir(parents=True, exist_ok=True)
    Path(app.config["BACKUP_DIR"]).mkdir(parents=True, exist_ok=True)
    Path(app.config["GENERATED_CERT_DIR"]).mkdir(parents=True, exist_ok=True)
    Path(app.config["CERT_TEMP_DIR"]).mkdir(parents=True, exist_ok=True)

    url = (app.config.get("DATABASE_URL") or "").strip()
    if url.startswith(("postgresql://", "postgres://")):
        _init_postgres(app)
    else:
        _init_sqlite(app)
