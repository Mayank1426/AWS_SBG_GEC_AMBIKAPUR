"""Admin Website Content, Settings (Super Admin only), and Activity Logs routes."""

import re

from flask import flash, redirect, render_template, request, url_for

from db import query_all
from routes.admin import admin_bp
from routes.admin.common import get_media_choices, log_activity, upsert_settings
from routes.admin.media import MEDIA_CATEGORIES
from routes.helpers import clean_form_text, get_site_settings, is_valid_email, is_valid_url
from security import permission_required

HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
VALID_BORDER_STYLES = ("solid", "dashed", "double", "none")
VALID_SLIDER_MODES = ("card", "background")

CONTENT_FIELDS = (
    ("site_name", 120),
    ("college_name", 80),
    ("college_full_name", 160),
    ("hero_tagline", 400),
    ("hero_primary_cta_text", 60),
    ("hero_primary_cta_url", 200),
    ("hero_secondary_cta_text", 60),
    ("hero_secondary_cta_url", 200),
    ("about_summary", 1200),
    ("about_mission", 1200),
    ("about_vision", 1200),
    ("motto", 80),
    ("footer_tagline", 200),
    ("contact_email", 160),
    ("contact_phone", 40),
    ("contact_location", 240),
    ("social_linkedin", 300),
    ("social_instagram", 300),
    ("social_youtube", 300),
    ("social_github", 300),
    ("campus_image_path", 300),
)

VISIBILITY_KEYS = (
    "show_stats_section",
    "show_events_section",
    "show_quick_access_section",
    "show_announcements_section",
    "show_leaderboard_section",
    "show_gallery_section",
    "show_join_cta_section",
)


def _is_safe_cta_url(value: str) -> bool:
    if not value:
        return True
    if value.startswith("/") and not value.startswith("//"):
        return True
    return is_valid_url(value)


@admin_bp.route("/content", methods=("GET", "POST"))
@permission_required("manage_content")
def website_content():
    if request.method == "POST":
        updates: dict[str, str] = {}
        errors = []

        for key, max_len in CONTENT_FIELDS:
            val = clean_form_text(request.form, key, max_len)
            if key in ("social_linkedin", "social_instagram", "social_youtube", "social_github") and not is_valid_url(val):
                errors.append(f"Invalid URL for {key.replace('social_', '').title()}.")
            if key in ("hero_primary_cta_url", "hero_secondary_cta_url") and not _is_safe_cta_url(val):
                errors.append("Hero button links must start with '/', 'https://', or 'http://'.")
            if key == "contact_email" and val and not is_valid_email(val):
                errors.append("Please enter a valid contact email address.")
            updates[key] = val

        for flag in VISIBILITY_KEYS:
            updates[flag] = "1" if request.form.get(flag) == "1" else "0"

        # Hero slider settings (clamped safely to sane bounds)
        def _clamp_int(name: str, default: int, lo: int, hi: int) -> str:
            raw = clean_form_text(request.form, name, 10)
            try:
                val = int(raw)
            except ValueError:
                return str(default)
            return str(max(lo, min(hi, val)))

        slider_mode = clean_form_text(request.form, "hero_slider_mode", 20).lower()
        slider_cat = clean_form_text(request.form, "hero_slider_category", 40)
        border_style = clean_form_text(request.form, "hero_slider_border_style", 20).lower()
        border_color = clean_form_text(request.form, "hero_slider_border_color", 12).strip()

        updates["hero_slider_enabled"] = "1" if request.form.get("hero_slider_enabled") == "1" else "0"
        updates["hero_slider_show_controls"] = "1" if request.form.get("hero_slider_show_controls") == "1" else "0"
        updates["hero_slider_mode"] = slider_mode if slider_mode in VALID_SLIDER_MODES else "background"
        updates["hero_slider_category"] = slider_cat if slider_cat in MEDIA_CATEGORIES else ""
        updates["hero_slider_limit"] = _clamp_int("hero_slider_limit", 5, 1, 20)
        updates["hero_slider_interval"] = _clamp_int("hero_slider_interval", 4, 2, 30)
        updates["hero_slider_border_width"] = _clamp_int("hero_slider_border_width", 3, 0, 12)
        updates["hero_slider_border_radius"] = _clamp_int("hero_slider_border_radius", 24, 0, 40)
        updates["hero_slider_border_style"] = border_style if border_style in VALID_BORDER_STYLES else "solid"
        updates["hero_slider_border_color"] = border_color if HEX_COLOR_RE.match(border_color) else "#ffffff"

        if not updates.get("site_name"):
            errors.append("Site name cannot be empty.")

        if errors:
            for err in errors:
                flash(err, "error")
        else:
            upsert_settings(updates)
            log_activity("content_updated", "content", "Updated public website content, hero slider, and section visibility.")
            flash("Website content saved! Changes are now live on the public website.", "success")
            return redirect(url_for("admin.website_content"))

    return render_template(
        "admin/content.html",
        settings=get_site_settings(),
        media_items=get_media_choices(),
        media_categories=MEDIA_CATEGORIES,
    )


@admin_bp.route("/settings", methods=("GET", "POST"))
@permission_required("manage_settings")
def settings_page():
    if request.method == "POST":
        updates = {
            "site_name": clean_form_text(request.form, "site_name", 120),
            "hero_tagline": clean_form_text(request.form, "hero_tagline", 400),
            "contact_email": clean_form_text(request.form, "contact_email", 160),
            "contact_phone": clean_form_text(request.form, "contact_phone", 40),
            "social_linkedin": clean_form_text(request.form, "social_linkedin", 300),
            "social_instagram": clean_form_text(request.form, "social_instagram", 300),
            "social_youtube": clean_form_text(request.form, "social_youtube", 300),
            "social_github": clean_form_text(request.form, "social_github", 300),
            "site_logo_path": clean_form_text(request.form, "site_logo_path", 300),
            "applications_open": "1" if request.form.get("applications_open") == "1" else "0",
            "maintenance_mode": "1" if request.form.get("maintenance_mode") == "1" else "0",
            "maintenance_message": clean_form_text(request.form, "maintenance_message", 500),
        }

        errors = []
        if not updates["site_name"]:
            errors.append("Website name is required.")
        if updates["contact_email"] and not is_valid_email(updates["contact_email"]):
            errors.append("Please enter a valid contact email.")
        for key in ("social_linkedin", "social_instagram", "social_youtube", "social_github"):
            if not is_valid_url(updates[key]):
                errors.append(f"Invalid URL for {key.replace('social_', '').title()}.")

        if errors:
            for err in errors:
                flash(err, "error")
        else:
            upsert_settings(updates)
            log_activity("settings_updated", "settings", "Updated website & operational settings.")
            flash("Settings saved successfully.", "success")
            return redirect(url_for("admin.settings_page"))

    return render_template(
        "admin/settings.html",
        settings=get_site_settings(),
        media_items=get_media_choices(),
    )


@admin_bp.route("/logs")
@permission_required("view_logs")
def activity_logs():
    module_filter = clean_form_text(request.args, "module", 40)
    search_q = clean_form_text(request.args, "q", 120)

    sql = "SELECT * FROM activity_logs WHERE 1=1"
    params: list = []
    if module_filter:
        sql += " AND module = ?"
        params.append(module_filter)
    if search_q:
        like = f"%{search_q}%"
        sql += " AND (admin_username LIKE ? OR action LIKE ? OR description LIKE ?)"
        params.extend([like, like, like])
    sql += " ORDER BY id DESC LIMIT 250"

    logs = query_all(sql, tuple(params))
    modules = [r["module"] for r in query_all("SELECT DISTINCT module FROM activity_logs ORDER BY module ASC")]
    return render_template(
        "admin/logs.html",
        logs=logs,
        modules=modules,
        module_filter=module_filter,
        search_q=search_q,
    )
