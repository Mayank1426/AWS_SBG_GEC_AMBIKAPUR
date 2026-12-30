"""Core public pages blueprint: Home, About SBG, Contact."""

from flask import Blueprint, flash, redirect, render_template, request, url_for

from db import execute_db, query_all
from routes.helpers import (
    clean_form_text,
    get_community_stats,
    get_leaderboard_entries,
    get_site_settings,
    is_valid_email,
    normalize_static_path,
    static_asset_exists,
)

main_bp = Blueprint("main", __name__)


def _build_hero_slides(settings: dict[str, str]) -> list[dict[str, str]]:
    """Collect real published hero slides respecting admin limit & category settings."""
    slides: list[dict[str, str]] = []
    if settings.get("hero_slider_enabled", "1") == "1":
        try:
            limit = max(1, min(20, int(settings.get("hero_slider_limit", "5"))))
        except ValueError:
            limit = 5
        category = (settings.get("hero_slider_category") or "").strip()

        sql = "SELECT title, image_path FROM media WHERE is_published = 1"
        params: list = []
        if category:
            sql += " AND category = ?"
            params.append(category)
        sql += " ORDER BY sort_order ASC, uploaded_at DESC, id DESC LIMIT ?"
        params.append(limit)

        for row in query_all(sql, tuple(params)):
            if static_asset_exists(row["image_path"]):
                slides.append({
                    "path": normalize_static_path(row["image_path"]),
                    "alt": row["title"] or settings.get("college_full_name", "AWS SBG"),
                })

    if not slides:
        fallback = settings.get("campus_image_path", "")
        if static_asset_exists(fallback):
            slides.append({
                "path": normalize_static_path(fallback),
                "alt": f"{settings.get('college_full_name', 'Campus')} Photo",
            })
    return slides


@main_bp.route("/")
def home():
    settings = get_site_settings()
    stats = get_community_stats()
    hero_slides = _build_hero_slides(settings)

    upcoming_events = query_all(
        """
        SELECT * FROM events
        WHERE status IN ('upcoming', 'ongoing') AND is_published = 1
        ORDER BY is_featured DESC, event_date ASC
        LIMIT 2
        """
    )
    announcements = query_all(
        """
        SELECT id, title, summary, category, priority, published_date, is_pinned
        FROM announcements
        WHERE is_active = 1
          AND (expires_at IS NULL OR expires_at = '' OR date(expires_at) >= date('now'))
        ORDER BY is_pinned DESC, published_date DESC, id DESC
        LIMIT 4
        """
    )
    leaderboard = get_leaderboard_entries(limit=5)
    media_items = query_all(
        """
        SELECT id, title, caption, category, image_path, uploaded_at
        FROM media
        WHERE is_published = 1
        ORDER BY sort_order ASC, uploaded_at DESC
        LIMIT 3
        """
    )
    return render_template(
        "pages/home.html",
        stats=stats,
        hero_slides=hero_slides,
        upcoming_events=upcoming_events,
        announcements=announcements,
        leaderboard=leaderboard,
        media_items=media_items,
    )


@main_bp.route("/about")
def about():
    stats = get_community_stats()
    return render_template("pages/about.html", stats=stats)


@main_bp.route("/contact", methods=("GET", "POST"))
def contact():
    form_data = {}
    if request.method == "POST":
        full_name = clean_form_text(request.form, "full_name", 120)
        email = clean_form_text(request.form, "email", 180).lower()
        subject = clean_form_text(request.form, "subject", 160)
        message = clean_form_text(request.form, "message", 2000)
        form_data = {
            "full_name": full_name,
            "email": email,
            "subject": subject,
            "message": message,
        }

        errors = []
        if len(full_name) < 2:
            errors.append("Please enter your full name.")
        if not is_valid_email(email):
            errors.append("Please enter a valid email address.")
        if len(subject) < 3:
            errors.append("Please include a short subject.")
        if len(message) < 10:
            errors.append("Please write a message of at least 10 characters.")

        if errors:
            for err in errors:
                flash(err, "error")
        else:
            execute_db(
                """
                INSERT INTO contact_messages (full_name, email, subject, message)
                VALUES (?, ?, ?, ?)
                """,
                (full_name, email, subject, message),
            )
            flash("Thank you! Your message has been received and saved for our team.", "success")
            return redirect(url_for("main.contact"))

    return render_template("pages/contact.html", form_data=form_data)
