"""Admin Website Content, Settings (Super Admin only), and Activity Logs routes."""

import re

from flask import current_app, flash, make_response, redirect, render_template, request, url_for

from db import query_all
from routes.admin import admin_bp
from routes.admin.common import get_media_choices, log_activity, save_uploaded_file, upsert_settings
from routes.admin.media import MEDIA_CATEGORIES
from routes.helpers import POPUP_PAGE_CHOICES, clean_form_text, get_site_settings, is_valid_email, is_valid_url

VALID_POPUP_PAGE_KEYS = {k for k, _ in POPUP_PAGE_CHOICES}
from security import permission_required

HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
VALID_BORDER_STYLES = ("solid", "dashed", "double", "none")
VALID_SLIDER_MODES = ("card", "background")
VALID_POPUP_TARGETS = ("website", "maintenance", "both")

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
    "show_total_visitors",
    "show_events_section",
    "show_quick_access_section",
    "show_announcements_section",
    "show_leaderboard_section",
    "show_gallery_section",
    "show_join_cta_section",
    "show_cert_stats_section",
    "show_cert_issued_stat",
    "show_cert_founding_stat",
    "show_cert_events_stat",
    "show_cert_downloads_stat",
    "show_recent_certificates",
    "show_cert_how_to",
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
    current_cfg = get_site_settings()
    if request.method == "POST":
        popup_target = clean_form_text(request.form, "popup_target", 20).lower()
        if popup_target not in VALID_POPUP_TARGETS:
            popup_target = "website"

        if request.form.get("popup_all_pages") == "1":
            popup_pages_val = "all"
        else:
            picked_pages = [p for p in request.form.getlist("popup_pages") if p in VALID_POPUP_PAGE_KEYS]
            # Preserve deterministic order and avoid empty silently becoming 'all'
            popup_pages_val = ",".join(dict.fromkeys(picked_pages)) if picked_pages else "none"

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
            "founding_member_form_url": clean_form_text(request.form, "founding_member_form_url", 400),
            # Maintenance Mode & custom maintenance page
            "maintenance_mode": "1" if request.form.get("maintenance_mode") == "1" else "0",
            "maintenance_heading": clean_form_text(request.form, "maintenance_heading", 160) or "We'll Be Right Back!",
            "maintenance_message": clean_form_text(request.form, "maintenance_message", 1000),
            "maintenance_image_path": clean_form_text(request.form, "maintenance_image_path", 300),
            "maintenance_show_image": "1" if request.form.get("maintenance_show_image") == "1" else "0",
            "maintenance_show_announcement": "1" if request.form.get("maintenance_show_announcement") == "1" else "0",
            "maintenance_announcement_title": clean_form_text(request.form, "maintenance_announcement_title", 180),
            "maintenance_announcement_body": clean_form_text(request.form, "maintenance_announcement_body", 1000),
            "maintenance_show_link": "1" if request.form.get("maintenance_show_link") == "1" else "0",
            "maintenance_button_text": clean_form_text(request.form, "maintenance_button_text", 60) or "Learn More",
            "maintenance_button_url": clean_form_text(request.form, "maintenance_button_url", 400),
            # Announcement / Promotional Popup
            "popup_enabled": "1" if request.form.get("popup_enabled") == "1" else "0",
            "popup_target": popup_target,
            "popup_pages": popup_pages_val,
            "popup_title": clean_form_text(request.form, "popup_title", 180),
            "popup_description": clean_form_text(request.form, "popup_description", 1000),
            "popup_image_path": clean_form_text(request.form, "popup_image_path", 300),
            "popup_button_text": clean_form_text(request.form, "popup_button_text", 60) or "Learn More",
            "popup_button_url": clean_form_text(request.form, "popup_button_url", 400),
        }

        errors = []
        if not updates["site_name"]:
            errors.append("Website name is required.")
        if updates["contact_email"] and not is_valid_email(updates["contact_email"]):
            errors.append("Please enter a valid contact email.")
        for key in (
            "social_linkedin",
            "social_instagram",
            "social_youtube",
            "social_github",
            "founding_member_form_url",
            "maintenance_button_url",
            "popup_button_url",
        ):
            if not is_valid_url(updates[key]):
                label = key.replace("_", " ").title()
                errors.append(f"Invalid URL for {label} (must start with https:// or http://).")

        # Optional image clear toggles
        if request.form.get("clear_maintenance_image") == "1":
            updates["maintenance_image_path"] = ""
        if request.form.get("clear_popup_image") == "1":
            updates["popup_image_path"] = ""

        # Optional direct image uploads (validated by MIME, extension & magic bytes)
        maint_file = request.files.get("maintenance_image_file")
        if maint_file and maint_file.filename:
            saved_path, err = save_uploaded_file(
                maint_file, "announcements", current_app.config["ALLOWED_IMAGE_EXTENSIONS"]
            )
            if err:
                errors.append(f"Maintenance image: {err}")
            else:
                updates["maintenance_image_path"] = saved_path
                updates["maintenance_show_image"] = "1"

        popup_file = request.files.get("popup_image_file")
        if popup_file and popup_file.filename:
            saved_path, err = save_uploaded_file(
                popup_file, "announcements", current_app.config["ALLOWED_IMAGE_EXTENSIONS"]
            )
            if err:
                errors.append(f"Popup image: {err}")
            else:
                updates["popup_image_path"] = saved_path

        if errors:
            for err in errors:
                flash(err, "error")
        else:
            upsert_settings(updates)
            prev_mode = current_cfg.get("maintenance_mode", "0")
            new_mode = updates["maintenance_mode"]
            if prev_mode != new_mode:
                state = "ENABLED" if new_mode == "1" else "DISABLED"
                log_activity("maintenance_toggled", "settings", f"Maintenance Mode {state} via settings save.")
            else:
                log_activity("settings_updated", "settings", "Updated website, maintenance, and popup settings.")
            flash("Settings saved! Changes take effect immediately.", "success")
            return redirect(url_for("admin.settings_page"))

    raw_pages = (current_cfg.get("popup_pages") or "all").strip().lower()
    popup_all_pages = raw_pages == "all"
    popup_selected_pages = (
        set(VALID_POPUP_PAGE_KEYS)
        if popup_all_pages
        else ({p.strip() for p in raw_pages.split(",") if p.strip()} if raw_pages != "none" else set())
    )
    return render_template(
        "admin/settings.html",
        settings=current_cfg,
        media_items=get_media_choices(),
        popup_page_choices=POPUP_PAGE_CHOICES,
        popup_all_pages=popup_all_pages,
        popup_selected_pages=popup_selected_pages,
    )


@admin_bp.route("/settings/whatsapp", methods=("POST",))
@permission_required("manage_settings")
def save_whatsapp_settings():
    wa_url = clean_form_text(request.form, "social_whatsapp", 400)
    wa_label = clean_form_text(request.form, "whatsapp_float_label", 40) or "Join WhatsApp"
    wa_enabled = "1" if request.form.get("whatsapp_float_enabled") == "1" else "0"

    if wa_url and not is_valid_url(wa_url):
        flash("WhatsApp link must start with https:// or http:// (e.g. https://chat.whatsapp.com/...).", "error")
        return redirect(url_for("admin.settings_page"))

    upsert_settings({
        "social_whatsapp": wa_url,
        "whatsapp_float_label": wa_label,
        "whatsapp_float_enabled": wa_enabled,
    })
    state = "ENABLED" if (wa_enabled == "1" and wa_url) else "HIDDEN"
    log_activity("whatsapp_updated", "settings", f"Updated WhatsApp Community link (button={state}).")
    if wa_url and wa_enabled == "1":
        flash("WhatsApp link saved! The pulsing Join WhatsApp button is now live on the website.", "success")
    elif not wa_url:
        flash("WhatsApp link cleared. The floating button is hidden until you add a link.", "info")
    else:
        flash("WhatsApp link saved, with the floating button currently hidden.", "info")
    return redirect(url_for("admin.settings_page"))


@admin_bp.route("/settings/maintenance-toggle", methods=("POST",))
@permission_required("manage_settings")
def maintenance_toggle():
    action = clean_form_text(request.form, "action", 20).lower()
    if action not in ("enable", "disable"):
        flash("Invalid maintenance toggle action.", "error")
        return redirect(url_for("admin.settings_page"))
    new_val = "1" if action == "enable" else "0"
    upsert_settings({"maintenance_mode": new_val})
    label = "ENABLED" if new_val == "1" else "DISABLED"
    log_activity("maintenance_toggled", "settings", f"Maintenance Mode {label} via quick control.")
    flash(
        "Maintenance Mode is now ON — public visitors see your maintenance page."
        if new_val == "1"
        else "Maintenance Mode is now OFF — the public website is live again!",
        "info" if new_val == "1" else "success",
    )
    return redirect(url_for("admin.settings_page"))


@admin_bp.route("/settings/maintenance-preview")
@permission_required("manage_settings")
def maintenance_preview():
    site_cfg = get_site_settings()
    resp = make_response(
        render_template(
            "pages/maintenance.html",
            site=site_cfg,
            is_preview=True,
            show_popup=(
                site_cfg.get("popup_enabled", "0") == "1"
                and site_cfg.get("popup_target", "website") in ("maintenance", "both")
            ),
        )
    )
    resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    return resp


@admin_bp.route("/settings/popup-preview")
@permission_required("manage_settings")
def popup_preview():
    site_cfg = get_site_settings()
    resp = make_response(
        render_template(
            "pages/popup_preview.html",
            site=site_cfg,
        )
    )
    resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    return resp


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
