"""Admin Media Manager routes: upload, preview, edit, replace, assign, and delete real images."""

from flask import current_app, flash, redirect, render_template, request, url_for

from db import execute_db, query_all, query_one
from routes.admin import admin_bp
from routes.admin.common import log_activity, safe_delete_upload, save_uploaded_file, upsert_settings
from routes.helpers import clean_form_text, get_site_settings
from security import permission_required

MEDIA_CATEGORIES = ("Campus", "Events", "Community", "Team", "Branding", "Announcements", "Other")
CATEGORY_SUBDIR = {
    "Campus": "campus",
    "Events": "events",
    "Community": "media",
    "Team": "team",
    "Branding": "branding",
    "Announcements": "announcements",
    "Other": "media",
}


@admin_bp.route("/media")
@permission_required("manage_media")
def media_manager():
    category_filter = clean_form_text(request.args, "category", 40)
    sql = """
        SELECT m.*, e.title AS event_title
        FROM media m
        LEFT JOIN events e ON e.id = m.event_id
        WHERE 1=1
    """
    params: list = []
    if category_filter:
        sql += " AND m.category = ?"
        params.append(category_filter)
    sql += " ORDER BY m.sort_order ASC, m.uploaded_at DESC, m.id DESC"

    items = query_all(sql, tuple(params))
    events = query_all("SELECT id, title FROM events ORDER BY event_date DESC")
    return render_template(
        "admin/media.html",
        media_items=items,
        events=events,
        categories=MEDIA_CATEGORIES,
        category_filter=category_filter,
        settings=get_site_settings(),
    )


@admin_bp.route("/media/upload", methods=("POST",))
@permission_required("manage_media")
def media_upload():
    title = clean_form_text(request.form, "title", 140)
    caption = clean_form_text(request.form, "caption", 400)
    category = clean_form_text(request.form, "category", 40) or "Community"
    if category not in MEDIA_CATEGORIES:
        category = "Other"
    event_id_raw = clean_form_text(request.form, "event_id", 20)
    event_id = int(event_id_raw) if event_id_raw.isdigit() else None
    is_published = 1 if request.form.get("is_published") == "1" else 0
    file_obj = request.files.get("image")

    if len(title) < 2:
        flash("Please provide a title for the image.", "error")
        return redirect(url_for("admin.media_manager"))

    subdir = CATEGORY_SUBDIR.get(category, "media")
    rel_path, err = save_uploaded_file(file_obj, subdir, current_app.config["ALLOWED_IMAGE_EXTENSIONS"])
    if err:
        flash(err, "error")
        return redirect(url_for("admin.media_manager"))

    media_id = execute_db(
        """
        INSERT INTO media (title, caption, category, image_path, event_id, is_published)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (title, caption, category, rel_path, event_id, is_published),
    )
    log_activity("media_uploaded", "media", f"Uploaded image '{title}' (#{media_id}, {category}).")
    flash(f"Image '{title}' uploaded successfully.", "success")
    return redirect(url_for("admin.media_manager"))


@admin_bp.route("/media/<int:media_id>/edit", methods=("POST",))
@permission_required("manage_media")
def media_edit(media_id: int):
    existing = query_one("SELECT * FROM media WHERE id = ?", (media_id,))
    if not existing:
        flash("Media item not found.", "error")
        return redirect(url_for("admin.media_manager"))

    title = clean_form_text(request.form, "title", 140)
    caption = clean_form_text(request.form, "caption", 400)
    category = clean_form_text(request.form, "category", 40) or existing["category"]
    if category not in MEDIA_CATEGORIES:
        category = "Other"
    event_id_raw = clean_form_text(request.form, "event_id", 20)
    event_id = int(event_id_raw) if event_id_raw.isdigit() else None
    is_published = 1 if request.form.get("is_published") == "1" else 0
    sort_order_raw = clean_form_text(request.form, "sort_order", 10)
    sort_order = int(sort_order_raw) if sort_order_raw.lstrip("-").isdigit() else existing["sort_order"]

    if len(title) < 2:
        flash("Image title cannot be empty.", "error")
        return redirect(url_for("admin.media_manager"))

    new_path = existing["image_path"]
    replacement = request.files.get("replacement_image")
    if replacement and replacement.filename:
        subdir = CATEGORY_SUBDIR.get(category, "media")
        uploaded_path, err = save_uploaded_file(
            replacement, subdir, current_app.config["ALLOWED_IMAGE_EXTENSIONS"]
        )
        if err:
            flash(err, "error")
            return redirect(url_for("admin.media_manager"))

        # Automatically update references across public tables/settings when replaced!
        old_path = existing["image_path"]
        execute_db("UPDATE events SET image_path = ? WHERE image_path = ?", (uploaded_path, old_path))
        execute_db("UPDATE team_members SET photo_path = ? WHERE photo_path = ?", (uploaded_path, old_path))
        execute_db("UPDATE announcements SET image_path = ? WHERE image_path = ?", (uploaded_path, old_path))
        execute_db("UPDATE website_settings SET setting_value = ?, updated_at = datetime('now') WHERE setting_value = ?", (uploaded_path, old_path))
        safe_delete_upload(old_path)
        new_path = uploaded_path

    execute_db(
        """
        UPDATE media
        SET title = ?, caption = ?, category = ?, image_path = ?, event_id = ?, is_published = ?, sort_order = ?
        WHERE id = ?
        """,
        (title, caption, category, new_path, event_id, is_published, sort_order, media_id),
    )
    log_activity("media_updated", "media", f"Updated media item '{title}' (#{media_id}).")
    flash(f"Updated '{title}'.", "success")
    return redirect(url_for("admin.media_manager"))


@admin_bp.route("/media/<int:media_id>/assign", methods=("POST",))
@permission_required("manage_media")
def media_assign(media_id: int):
    existing = query_one("SELECT * FROM media WHERE id = ?", (media_id,))
    if not existing:
        flash("Media item not found.", "error")
        return redirect(url_for("admin.media_manager"))

    target = clean_form_text(request.form, "target", 40)
    if target not in ("campus_image_path", "site_logo_path"):
        flash("Invalid section assignment target.", "error")
        return redirect(url_for("admin.media_manager"))

    upsert_settings({target: existing["image_path"]})
    label = "Campus Hero Photo" if target == "campus_image_path" else "Website Logo"
    log_activity("media_assigned", "media", f"Assigned '{existing['title']}' as {label}.")
    flash(f"Assigned '{existing['title']}' as {label}.", "success")
    return redirect(url_for("admin.media_manager"))


@admin_bp.route("/media/<int:media_id>/delete", methods=("POST",))
@permission_required("manage_media")
def media_delete(media_id: int):
    existing = query_one("SELECT * FROM media WHERE id = ?", (media_id,))
    if not existing:
        flash("Media item not found.", "error")
        return redirect(url_for("admin.media_manager"))

    old_path = existing["image_path"]
    execute_db("DELETE FROM media WHERE id = ?", (media_id,))
    # Clear stale references cleanly so public pages show CSS placeholders instead of broken images.
    execute_db("UPDATE events SET image_path = '' WHERE image_path = ?", (old_path,))
    execute_db("UPDATE team_members SET photo_path = '' WHERE photo_path = ?", (old_path,))
    execute_db("UPDATE announcements SET image_path = '' WHERE image_path = ?", (old_path,))
    execute_db("UPDATE website_settings SET setting_value = '' WHERE setting_value = ?", (old_path,))
    safe_delete_upload(old_path)

    log_activity("media_deleted", "media", f"Deleted image '{existing['title']}' (#{media_id}).")
    flash(f"Deleted '{existing['title']}'.", "info")
    return redirect(url_for("admin.media_manager"))
