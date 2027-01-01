"""Flask application factory for AWS Student Builder Group - GEC Ambikapur."""

import getpass
import os
from datetime import datetime, timezone

import click
from flask import Flask, g, jsonify, make_response, render_template, request, send_from_directory
from werkzeug.middleware.proxy_fix import ProxyFix

from config import Config
from db import close_db, db_health_status, execute_db, init_db, query_one
from routes import register_blueprints
from routes.helpers import (
    asset_url,
    branch_short,
    format_display_date,
    get_site_settings,
    get_total_visits,
    is_valid_email,
    normalize_static_path,
    should_display_popup,
    static_asset_exists,
)
from services.storage import storage_health_status
from security import (
    USERNAME_RE,
    apply_security_headers,
    generate_csrf_token,
    get_role_label,
    has_permission,
    hash_password,
    load_current_admin,
    validate_csrf_request,
    validate_password_strength,
)


def _bootstrap_superadmin_from_env(app: Flask) -> None:
    """Optionally create the initial Super Admin once from env vars (for hosts without shell access)."""
    username = (os.environ.get("ADMIN_USERNAME") or "").strip()
    email = (os.environ.get("ADMIN_EMAIL") or "").strip().lower()
    full_name = (os.environ.get("ADMIN_FULL_NAME") or "").strip()
    password = os.environ.get("ADMIN_PASSWORD") or ""
    if not (username and email and full_name and password):
        return

    with app.app_context():
        existing_super = query_one("SELECT id FROM admins WHERE role = 'super_admin' LIMIT 1")
        if existing_super:
            return
        if not USERNAME_RE.match(username) or not is_valid_email(email) or len(full_name) < 2:
            app.logger.warning("Super Admin env bootstrap skipped: invalid username, email, or full name.")
            return
        pw_error = validate_password_strength(password)
        if pw_error:
            app.logger.warning("Super Admin env bootstrap skipped: %s", pw_error)
            return
        conflict = query_one(
            "SELECT id FROM admins WHERE LOWER(username) = LOWER(?) OR LOWER(email) = LOWER(?)",
            (username, email),
        )
        if conflict:
            return
        execute_db(
            """
            INSERT INTO admins (username, email, password_hash, full_name, role, is_active)
            VALUES (?, ?, ?, ?, 'super_admin', 1)
            """,
            (username, email, hash_password(password), full_name),
        )
        app.logger.info("Initial Super Admin account created from environment variables (%s).", username)


def _register_cli_commands(app: Flask) -> None:
    """Register secure interactive / env-driven CLI setup commands."""

    @app.cli.command("create-superadmin")
    def create_superadmin_command():
        """Create the initial Super Admin account securely (no hardcoded password)."""
        existing_super = query_one(
            "SELECT id, username, email FROM admins WHERE role = 'super_admin' LIMIT 1"
        )
        if existing_super:
            click.echo(
                f"A Super Admin account already exists ({existing_super['username']}). "
                "Duplicate Super Admin creation is blocked."
            )
            raise SystemExit(1)

        username = (os.environ.get("ADMIN_USERNAME") or "").strip() or click.prompt("Username").strip()
        email = (os.environ.get("ADMIN_EMAIL") or "").strip().lower() or click.prompt("Email").strip().lower()
        full_name = (os.environ.get("ADMIN_FULL_NAME") or "").strip() or click.prompt("Full name").strip()

        password = os.environ.get("ADMIN_PASSWORD") or ""
        if not password:
            password = getpass.getpass("Password (hidden): ")
            confirm = getpass.getpass("Confirm password: ")
            if password != confirm:
                click.echo("Error: Passwords do not match.", err=True)
                raise SystemExit(1)

        if not USERNAME_RE.match(username):
            click.echo("Error: Username must be 3-40 chars (letters, numbers, ., _, -).", err=True)
            raise SystemExit(1)
        if not is_valid_email(email):
            click.echo("Error: Please provide a valid email address.", err=True)
            raise SystemExit(1)
        if len(full_name) < 2:
            click.echo("Error: Full name must be at least 2 characters.", err=True)
            raise SystemExit(1)
        pw_error = validate_password_strength(password)
        if pw_error:
            click.echo(f"Error: {pw_error}", err=True)
            raise SystemExit(1)

        conflict = query_one(
            "SELECT id FROM admins WHERE LOWER(username) = LOWER(?) OR LOWER(email) = LOWER(?)",
            (username, email),
        )
        if conflict:
            click.echo("Error: An admin with that username or email already exists.", err=True)
            raise SystemExit(1)

        admin_id = execute_db(
            """
            INSERT INTO admins (username, email, password_hash, full_name, role, is_active)
            VALUES (?, ?, ?, ?, 'super_admin', 1)
            """,
            (username, email, hash_password(password), full_name),
        )
        click.echo(f"Super Admin created successfully (id={admin_id}, username={username}).")


def create_app(config_class: type[Config] = Config) -> Flask:
    app = Flask(__name__)
    app.config.from_object(config_class)

    # Trust reverse-proxy headers (Render / Nginx) when explicitly enabled.
    if os.environ.get("TRUST_PROXY", "0") == "1":
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_prefix=1)

    # Database lifecycle & idempotent initialization
    app.teardown_appcontext(close_db)
    init_db(app)
    _bootstrap_superadmin_from_env(app)

    # Lightweight health check verifying DB + Storage connectivity (bypasses maintenance mode).
    @app.route("/health")
    def health_check():
        db_stat = db_health_status()
        st_stat = storage_health_status()
        overall_ok = db_stat["ok"]
        payload = {
            "status": "ok" if overall_ok else "error",
            "database": db_stat["backend"],
            "database_ok": db_stat["ok"],
            "storage": st_stat["backend"],
            "storage_ok": st_stat["ok"],
        }
        return jsonify(payload), (200 if overall_ok else 503)

    # Serve favicon at root path for Google Search & browser crawlers (no 404).
    @app.route("/favicon.ico")
    def favicon():
        return send_from_directory(app.config["STATIC_DIR"], "favicon.ico", mimetype="image/vnd.microsoft.icon")

    # Request security & maintenance lifecycle hooks
    @app.before_request
    def security_before_request():
        if request.path in ("/health", "/favicon.ico") or request.path.startswith("/static/"):
            return None
        load_current_admin()
        validate_csrf_request()
        # Backend-enforced maintenance mode: blocks all public routes while keeping
        # /admin/*, /static/*, /health, /favicon.ico, and signed-in admins accessible.
        if (
            not request.path.startswith(("/admin", "/static"))
            and g.get("current_admin") is None
        ):
            site_cfg = get_site_settings()
            if site_cfg.get("maintenance_mode", "0") == "1":
                resp = make_response(
                    render_template(
                        "pages/maintenance.html",
                        site=site_cfg,
                        is_preview=False,
                        show_popup=(
                            site_cfg.get("popup_enabled", "0") == "1"
                            and site_cfg.get("popup_target", "website") in ("maintenance", "both")
                        ),
                    ),
                    503,
                )
                resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
                resp.headers["Pragma"] = "no-cache"
                resp.headers["Retry-After"] = "3600"
                return resp

    @app.after_request
    def security_after_request(response):
        # Track real public HTML page visits (1 compact daily counter row; ignores admin/bots/health).
        try:
            if (
                request.method == "GET"
                and response.status_code == 200
                and response.mimetype == "text/html"
                and g.get("current_admin") is None
                and not request.path.startswith(("/admin", "/static", "/health", "/favicon", "/certificates/view", "/certificates/download"))
            ):
                ua = (request.headers.get("User-Agent") or "").lower()
                if not any(b in ua for b in ("cron-job", "uptimerobot", "bot", "crawler", "spider", "pingdom", "render")):
                    today_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d")
                    execute_db(
                        """
                        INSERT INTO daily_visits (visit_date, visits, updated_at)
                        VALUES (?, 1, datetime('now'))
                        ON CONFLICT(visit_date) DO UPDATE SET
                            visits = daily_visits.visits + 1,
                            updated_at = datetime('now')
                        """,
                        (today_iso,),
                    )
        except Exception:
            pass
        # Override Flask's default no-cache on public static assets (CSS/JS/images/favicon) for instant page switches.
        if (
            request.path.startswith("/static/")
            and not request.path.startswith("/static/generated_certificates/")
            and response.status_code == 200
        ):
            response.headers["Cache-Control"] = "public, max-age=86400"
        return apply_security_headers(response)

    # Register modular blueprints & CLI commands
    register_blueprints(app)
    _register_cli_commands(app)

    # Shared Jinja2 filters
    app.jinja_env.filters["fmt_date"] = format_display_date
    app.jinja_env.filters["asset_exists"] = static_asset_exists
    app.jinja_env.filters["asset_path"] = normalize_static_path
    app.jinja_env.filters["asset_url"] = asset_url
    app.jinja_env.filters["branch_short"] = branch_short
    app.jinja_env.filters["role_label"] = get_role_label

    # Global template context (single source of truth for branding, CSRF & current admin)
    @app.context_processor
    def inject_globals():
        site_cfg = get_site_settings()
        show_visitors = site_cfg.get("show_total_visitors", "1") == "1"
        total_visitors = (
            get_total_visits()
            if (show_visitors and not request.path.startswith(("/admin", "/static")))
            else 0
        )
        return {
            "site": site_cfg,
            "current_year": datetime.now().year,
            "csrf_token": generate_csrf_token,
            "current_admin": g.get("current_admin"),
            "has_permission": has_permission,
            "show_website_popup": should_display_popup(site_cfg, request.endpoint, request.path),
            "show_total_visitors": show_visitors,
            "total_visitors": total_visitors,
        }

    # Clean error pages reusing base template
    @app.errorhandler(403)
    def forbidden(err):
        return (
            render_template(
                "pages/error.html",
                code=403,
                title="Access Denied",
                message=getattr(err, "description", None)
                or "You do not have permission to access this resource.",
            ),
            403,
        )

    @app.errorhandler(404)
    def not_found(_err):
        return (
            render_template(
                "pages/error.html",
                code=404,
                title="Page Not Found",
                message="The page you're looking for doesn't exist or may have moved.",
            ),
            404,
        )

    @app.errorhandler(500)
    def server_error(_err):
        return (
            render_template(
                "pages/error.html",
                code=500,
                title="Something Went Wrong",
                message="We ran into an unexpected server error. Please try again in a moment.",
            ),
            500,
        )

    return app


app = create_app()

if __name__ == "__main__":
    app.run(
        debug=os.environ.get("FLASK_DEBUG", "1") == "1",
        host=os.environ.get("HOST", "127.0.0.1"),
        port=int(os.environ.get("PORT", "5000")),
    )
