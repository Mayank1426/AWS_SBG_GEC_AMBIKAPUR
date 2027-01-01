"""Admin core routes: login, logout, and full database-driven dashboard."""

from flask import flash, g, make_response, redirect, render_template, request, session, url_for

from db import execute_db, query_all, query_one
from routes.admin import admin_bp
from routes.admin.common import log_activity, upsert_settings
from routes.helpers import (
    clean_form_text,
    get_dummy_visits,
    get_raw_visits,
    get_site_settings,
    get_total_visits,
    get_unique_founding_cert_count,
    get_visitor_count_mode,
)
from security import (
    clear_failed_logins,
    generate_csrf_token,
    get_client_ip,
    is_login_rate_limited,
    is_safe_next_url,
    login_required,
    permission_required,
    record_failed_login,
    verify_password,
)


@admin_bp.route("/")
def index():
    if g.get("current_admin") is not None:
        return redirect(url_for("admin.dashboard"))
    return redirect(url_for("admin.login"))


@admin_bp.route("/login", methods=("GET", "POST"))
def login():
    if g.get("current_admin") is not None:
        return redirect(url_for("admin.dashboard"))

    next_url = request.values.get("next", "")
    identifier = ""

    if request.method == "POST":
        identifier = clean_form_text(request.form, "identifier", 180)
        password = request.form.get("password") or ""
        ip_address = get_client_ip()

        if not identifier or not password:
            flash("Please enter both your username/email and password.", "error")
            return render_template("pages/admin_login.html", identifier=identifier, next_url=next_url), 400

        if is_login_rate_limited(identifier, ip_address):
            flash("Too many failed login attempts. Please wait a few minutes before trying again.", "error")
            return render_template("pages/admin_login.html", identifier=identifier, next_url=next_url), 429

        admin = query_one(
            """
            SELECT id, username, email, password_hash, full_name, role, is_active
            FROM admins
            WHERE LOWER(username) = LOWER(?) OR LOWER(email) = LOWER(?)
            LIMIT 1
            """,
            (identifier, identifier),
        )

        password_ok = verify_password(admin["password_hash"] if admin else None, password)
        if not admin or not admin["is_active"] or not password_ok:
            record_failed_login(identifier, ip_address)
            log_activity(
                "login_failed",
                "auth",
                f"Failed login attempt for identifier '{identifier[:60]}'",
                admin=None,
            )
            flash("Invalid username/email or password.", "error")
            return render_template("pages/admin_login.html", identifier=identifier, next_url=next_url), 401

        clear_failed_logins(identifier, ip_address)
        session.clear()
        session["admin_id"] = admin["id"]
        session["admin_role"] = admin["role"]
        session.permanent = True
        generate_csrf_token()

        execute_db(
            "UPDATE admins SET last_login = datetime('now'), updated_at = datetime('now') WHERE id = ?",
            (admin["id"],),
        )
        log_activity("login", "auth", f"Admin {admin['username']} signed in.", admin=admin)

        flash(f"Welcome back, {admin['full_name']}!", "success")
        target = next_url if is_safe_next_url(next_url) else url_for("admin.dashboard")
        return redirect(target)

    return render_template("pages/admin_login.html", identifier=identifier, next_url=next_url)


@admin_bp.route("/logout", methods=("POST",))
def logout():
    actor = g.get("current_admin")
    if actor:
        log_activity("logout", "auth", f"Admin {actor['username']} signed out.", admin=actor)
    session.clear()
    flash("You have been signed out safely.", "info")
    response = make_response(redirect(url_for("admin.login")))
    response.delete_cookie("session")
    return response


@admin_bp.route("/visitors/toggle", methods=("POST",))
@permission_required("manage_content")
def toggle_public_visitors():
    current_val = get_site_settings().get("show_total_visitors", "1")
    action = clean_form_text(request.form, "action", 10).lower()
    if action == "show":
        new_val = "1"
    elif action == "hide":
        new_val = "0"
    else:
        new_val = "0" if current_val == "1" else "1"
    upsert_settings({"show_total_visitors": new_val})
    label = "PUBLIC (visible on website)" if new_val == "1" else "HIDDEN from public website"
    log_activity("visitors_visibility_toggled", "content", f"Total Visitors counter set to {label}.")
    flash(f"Total Visitors counter is now {label}.", "success")
    return redirect(url_for("admin.dashboard"))


@admin_bp.route("/visitors/mode", methods=("POST",))
@permission_required("manage_content")
def set_visitor_mode():
    mode = clean_form_text(request.form, "mode", 16).lower()
    if mode not in ("actual", "dummy"):
        flash("Invalid visitor counter mode.", "error")
        return redirect(url_for("admin.dashboard"))
    upsert_settings({"visitor_count_mode": mode})
    if mode == "actual":
        actual = get_raw_visits()
        log_activity("visitors_mode_changed", "content", f"Switched Total Visitors display to ACTUAL count ({actual:,}).")
        flash(f"Now showing ACTUAL visitor count ({actual:,}). It updates automatically as new users visit.", "success")
    else:
        dummy = get_dummy_visits()
        log_activity("visitors_mode_changed", "content", f"Switched Total Visitors display to DUMMY count ({dummy:,}).")
        flash(f"Now showing DUMMY visitor count ({dummy:,}). Your actual count is still safely tracked.", "success")
    return redirect(url_for("admin.dashboard"))


@admin_bp.route("/visitors/set", methods=("POST",))
@permission_required("manage_content")
def set_visitor_count():
    raw_input = clean_form_text(request.form, "visitor_count", 20).replace(",", "").strip()
    if not raw_input.isdigit():
        flash("Please enter a valid whole number (0 or higher) for the dummy visitor count.", "error")
        return redirect(url_for("admin.dashboard"))
    target = max(0, min(999_999_999, int(raw_input)))
    recorded = get_raw_visits()
    offset = target - recorded
    upsert_settings({
        "visitor_count_offset": str(offset),
        "visitor_count_mode": "dummy",
    })
    log_activity(
        "visitors_count_set",
        "content",
        f"Set DUMMY Total Visitors count to {target:,} and activated dummy mode (actual={recorded:,}, offset={offset:+,}).",
    )
    flash(
        f"Dummy count set to {target:,} and activated. Actual count ({recorded:,}) is still tracked separately.",
        "success",
    )
    return redirect(url_for("admin.dashboard"))


@admin_bp.route("/dashboard")
@login_required
def dashboard():
    from datetime import datetime, timezone

    today_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    actual_visits = get_raw_visits()
    dummy_visits = get_dummy_visits()
    visitor_mode = get_visitor_count_mode()
    total_visits = dummy_visits if visitor_mode == "dummy" else actual_visits
    today_visits = query_one("SELECT COALESCE(visits, 0) AS c FROM daily_visits WHERE visit_date = ?", (today_iso,))
    total_cert_downloads = query_one("SELECT COALESCE(SUM(download_count), 0) AS c FROM certificates")["c"]

    stats = {
        "total_visits": total_visits,
        "actual_visits": actual_visits,
        "dummy_visits": dummy_visits,
        "visitor_mode": visitor_mode,
        "today_visits": today_visits["c"] if today_visits else 0,
        "total_cert_downloads": total_cert_downloads,
        "total_members": query_one("SELECT COUNT(*) AS c FROM members WHERE is_deleted = 0")["c"],
        "founding_members": get_unique_founding_cert_count(),
        "pending_apps": query_one("SELECT COUNT(*) AS c FROM founding_member_applications WHERE status = 'pending'")["c"],
        "total_events": query_one("SELECT COUNT(*) AS c FROM events")["c"],
        "upcoming_events": query_one("SELECT COUNT(*) AS c FROM events WHERE status IN ('upcoming', 'ongoing')")["c"],
        "issued_certs": query_one("SELECT COUNT(*) AS c FROM certificates WHERE status = 'issued'")["c"],
        "total_announcements": query_one("SELECT COUNT(*) AS c FROM announcements")["c"],
        "total_resources": query_one("SELECT COUNT(*) AS c FROM resources")["c"],
        "total_media": query_one("SELECT COUNT(*) AS c FROM media")["c"],
        "total_team": query_one("SELECT COUNT(*) AS c FROM team_members")["c"],
        "total_registrations": query_one("SELECT COUNT(*) AS c FROM event_registrations WHERE status != 'cancelled'")["c"],
        "unread_messages": query_one("SELECT COUNT(*) AS c FROM contact_messages WHERE status = 'unread'")["c"],
    }

    recent_activities = query_all(
        "SELECT admin_username, action, module, description, created_at FROM activity_logs ORDER BY id DESC LIMIT 6"
    )
    recent_downloads = query_all(
        "SELECT certificate_id, recipient_name, certificate_type, downloaded_at FROM certificate_downloads ORDER BY id DESC LIMIT 10"
    )
    recent_applications = query_all(
        "SELECT id, application_code, full_name, branch, year_of_study, status, created_at FROM founding_member_applications ORDER BY id DESC LIMIT 5"
    )
    upcoming_events = query_all(
        "SELECT id, slug, title, event_date, venue, status, is_published FROM events WHERE status IN ('upcoming', 'ongoing') ORDER BY event_date ASC LIMIT 5"
    )
    recent_certs = query_all(
        "SELECT certificate_id, recipient_name, certificate_type, issue_date, status FROM certificates WHERE status = 'issued' ORDER BY issue_date DESC, id DESC LIMIT 5"
    )
    recent_announcements = query_all(
        "SELECT id, title, category, published_date, is_active FROM announcements ORDER BY published_date DESC, id DESC LIMIT 5"
    )

    return render_template(
        "admin/dashboard.html",
        stats=stats,
        recent_activities=recent_activities,
        recent_downloads=recent_downloads,
        recent_applications=recent_applications,
        upcoming_events=upcoming_events,
        recent_certs=recent_certs,
        recent_announcements=recent_announcements,
    )
