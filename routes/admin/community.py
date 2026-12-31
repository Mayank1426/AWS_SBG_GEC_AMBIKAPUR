"""Admin community management routes: Announcements, Resources, Team, Leaderboard, Feedback Messages."""

import re

from flask import flash, redirect, render_template, request, url_for

_HEX_COLOR_RE = re.compile(r"^#?([0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")
_ALLOWED_RING_STYLES = ("dashed", "dotted", "solid", "double", "none")


def _parse_optional_hex(raw: str) -> tuple[str, bool]:
    """Validate optional hex color (#RGB or #RRGGBB). Returns (normalized_hex_or_empty, is_valid)."""
    val = (raw or "").strip()
    if not val:
        return "", True
    m = _HEX_COLOR_RE.match(val)
    if not m:
        return "", False
    hex_part = m.group(1).lower()
    if len(hex_part) == 3:
        hex_part = "".join(ch * 2 for ch in hex_part)
    return f"#{hex_part}", True

from db import DB_INTEGRITY_ERRORS, execute_db, get_db, query_all, query_one
from routes.admin import admin_bp
from routes.admin.common import get_media_choices, log_activity
from routes.helpers import (
    BRANCH_CHOICES,
    YEAR_CHOICES,
    clean_form_text,
    generate_member_code,
    is_valid_email,
    is_valid_url,
    normalize_email,
)
from security import permission_required


# ---------- Announcements ----------
@admin_bp.route("/announcements")
@admin_bp.route("/announcements/<int:ann_id>/edit")
@permission_required("manage_announcements")
def announcements_list(ann_id: int | None = None):
    q = clean_form_text(request.args, "q", 120)
    category = clean_form_text(request.args, "category", 40)
    sql = "SELECT * FROM announcements WHERE 1=1"
    params: list = []
    if q:
        like = f"%{q}%"
        sql += " AND (title LIKE ? OR summary LIKE ?)"
        params.extend([like, like])
    if category:
        sql += " AND category = ?"
        params.append(category)
    sql += " ORDER BY is_pinned DESC, published_date DESC, id DESC"
    items = query_all(sql, tuple(params))
    categories = [r["category"] for r in query_all("SELECT DISTINCT category FROM announcements ORDER BY category ASC")]
    edit_item = query_one("SELECT * FROM announcements WHERE id = ?", (ann_id,)) if ann_id else None
    return render_template(
        "admin/announcements.html",
        announcements=items,
        categories=categories,
        media_items=get_media_choices(),
        edit_item=edit_item,
        q=q,
        category=category,
    )


@admin_bp.route("/announcements/save", methods=("POST",))
@admin_bp.route("/announcements/<int:ann_id>/save", methods=("POST",))
@permission_required("manage_announcements")
def announcements_save(ann_id: int | None = None):
    title = clean_form_text(request.form, "title", 180)
    summary = clean_form_text(request.form, "summary", 400)
    content = clean_form_text(request.form, "content", 3000)
    category = clean_form_text(request.form, "category", 60) or "General"
    priority = clean_form_text(request.form, "priority", 20)
    if priority not in ("normal", "important"):
        priority = "normal"
    published_date = clean_form_text(request.form, "published_date", 20)
    expires_at = clean_form_text(request.form, "expires_at", 20) or None
    image_path = clean_form_text(request.form, "image_path", 300)
    is_pinned = 1 if request.form.get("is_pinned") == "1" else 0
    is_active = 1 if request.form.get("is_active") == "1" else 0

    if len(title) < 3 or len(summary) < 5 or not published_date:
        flash("Title, summary, and publication date are required.", "error")
        return redirect(url_for("admin.announcements_list", ann_id=ann_id) if ann_id else url_for("admin.announcements_list"))

    if ann_id:
        execute_db(
            """
            UPDATE announcements
            SET title=?, summary=?, content=?, category=?, priority=?, published_date=?,
                expires_at=?, image_path=?, is_pinned=?, is_active=?, updated_at=datetime('now')
            WHERE id=?
            """,
            (title, summary, content, category, priority, published_date, expires_at, image_path, is_pinned, is_active, ann_id),
        )
        log_activity("announcement_updated", "announcements", f"Updated announcement '{title}' (#{ann_id}).")
        flash(f"Announcement '{title}' updated.", "success")
    else:
        new_id = execute_db(
            """
            INSERT INTO announcements (title, summary, content, category, priority, published_date, expires_at, image_path, is_pinned, is_active)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (title, summary, content, category, priority, published_date, expires_at, image_path, is_pinned, is_active),
        )
        log_activity("announcement_created", "announcements", f"Created announcement '{title}' (#{new_id}).")
        flash(f"Announcement '{title}' created.", "success")
    return redirect(url_for("admin.announcements_list"))


@admin_bp.route("/announcements/<int:ann_id>/delete", methods=("POST",))
@permission_required("manage_announcements")
def announcements_delete(ann_id: int):
    row = query_one("SELECT title FROM announcements WHERE id = ?", (ann_id,))
    if row:
        execute_db("DELETE FROM announcements WHERE id = ?", (ann_id,))
        log_activity("announcement_deleted", "announcements", f"Deleted announcement '{row['title']}' (#{ann_id}).")
        flash(f"Deleted announcement '{row['title']}'.", "info")
    return redirect(url_for("admin.announcements_list"))


# ---------- Learning Resources ----------
@admin_bp.route("/resources")
@admin_bp.route("/resources/<int:res_id>/edit")
@permission_required("manage_resources")
def resources_list(res_id: int | None = None):
    items = query_all("SELECT * FROM resources ORDER BY sort_order ASC, id DESC")
    edit_item = query_one("SELECT * FROM resources WHERE id = ?", (res_id,)) if res_id else None
    return render_template("admin/resources.html", resources=items, edit_item=edit_item)


@admin_bp.route("/resources/save", methods=("POST",))
@admin_bp.route("/resources/<int:res_id>/save", methods=("POST",))
@permission_required("manage_resources")
def resources_save(res_id: int | None = None):
    title = clean_form_text(request.form, "title", 140)
    category = clean_form_text(request.form, "category", 60) or "Cloud Fundamentals"
    resource_type = clean_form_text(request.form, "resource_type", 20)
    if resource_type not in ("course", "documentation", "lab", "video", "tool", "guide"):
        resource_type = "course"
    difficulty = clean_form_text(request.form, "difficulty", 20)
    if difficulty not in ("beginner", "intermediate", "advanced"):
        difficulty = "beginner"
    description = clean_form_text(request.form, "description", 600)
    url = clean_form_text(request.form, "url", 400)
    sort_raw = clean_form_text(request.form, "sort_order", 10)
    sort_order = int(sort_raw) if sort_raw.lstrip("-").isdigit() else 0
    is_featured = 1 if request.form.get("is_featured") == "1" else 0
    is_active = 1 if request.form.get("is_active") == "1" else 0

    if len(title) < 2 or len(description) < 8 or not url or not is_valid_url(url):
        flash("Please provide a valid title, description, and https:// or http:// URL.", "error")
        return redirect(url_for("admin.resources_list"))

    if res_id:
        execute_db(
            """
            UPDATE resources
            SET title=?, category=?, resource_type=?, difficulty=?, description=?, url=?,
                sort_order=?, is_featured=?, is_active=?, updated_at=datetime('now')
            WHERE id=?
            """,
            (title, category, resource_type, difficulty, description, url, sort_order, is_featured, is_active, res_id),
        )
        log_activity("resource_updated", "resources", f"Updated resource '{title}' (#{res_id}).")
        flash(f"Resource '{title}' updated.", "success")
    else:
        new_id = execute_db(
            """
            INSERT INTO resources (title, category, resource_type, difficulty, description, url, sort_order, is_featured, is_active)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (title, category, resource_type, difficulty, description, url, sort_order, is_featured, is_active),
        )
        log_activity("resource_created", "resources", f"Created resource '{title}' (#{new_id}).")
        flash(f"Resource '{title}' added.", "success")
    return redirect(url_for("admin.resources_list"))


@admin_bp.route("/resources/<int:res_id>/delete", methods=("POST",))
@permission_required("manage_resources")
def resources_delete(res_id: int):
    row = query_one("SELECT title FROM resources WHERE id = ?", (res_id,))
    if row:
        execute_db("DELETE FROM resources WHERE id = ?", (res_id,))
        log_activity("resource_deleted", "resources", f"Deleted resource '{row['title']}' (#{res_id}).")
        flash(f"Deleted resource '{row['title']}'.", "info")
    return redirect(url_for("admin.resources_list"))


# ---------- Team Management ----------
@admin_bp.route("/team")
@admin_bp.route("/team/<int:member_id>/edit")
@permission_required("manage_team")
def team_list(member_id: int | None = None):
    team = query_all(
        """
        SELECT * FROM team_members
        ORDER BY CASE group_type WHEN 'faculty' THEN 0 WHEN 'core' THEN 1 ELSE 2 END,
                 sort_order ASC, full_name ASC
        """
    )
    edit_item = query_one("SELECT * FROM team_members WHERE id = ?", (member_id,)) if member_id else None
    return render_template(
        "admin/team.html",
        team=team,
        media_items=get_media_choices(),
        edit_item=edit_item,
    )


@admin_bp.route("/team/save", methods=("POST",))
@admin_bp.route("/team/<int:member_id>/save", methods=("POST",))
@permission_required("manage_team")
def team_save(member_id: int | None = None):
    full_name = clean_form_text(request.form, "full_name", 120)
    role = clean_form_text(request.form, "role", 100)
    group_type = clean_form_text(request.form, "group_type", 20)
    if group_type not in ("faculty", "core", "volunteer"):
        group_type = "core"
    department = clean_form_text(request.form, "department", 100)
    year_of_study = clean_form_text(request.form, "year_of_study", 30)
    bio = clean_form_text(request.form, "bio", 400)
    photo_path = clean_form_text(request.form, "photo_path", 300)
    email = clean_form_text(request.form, "email", 180)
    linkedin_url = clean_form_text(request.form, "linkedin_url", 300)
    github_url = clean_form_text(request.form, "github_url", 300)
    sort_raw = clean_form_text(request.form, "sort_order", 10)
    sort_order = int(sort_raw) if sort_raw.lstrip("-").isdigit() else 0
    is_active = 1 if request.form.get("is_active") == "1" else 0

    ring_color, ok_c1 = _parse_optional_hex(clean_form_text(request.form, "ring_color", 20))
    ring_color_2, ok_c2 = _parse_optional_hex(clean_form_text(request.form, "ring_color_2", 20))
    ring_style = clean_form_text(request.form, "ring_style", 20).lower()
    if ring_style not in _ALLOWED_RING_STYLES:
        ring_style = "dashed"
    ring_width_raw = clean_form_text(request.form, "ring_width", 5)
    ring_width = max(1, min(8, int(ring_width_raw))) if ring_width_raw.isdigit() else 3
    ring_speed_raw = clean_form_text(request.form, "ring_speed", 5)
    ring_speed = max(3, min(40, int(ring_speed_raw))) if ring_speed_raw.isdigit() else 13
    ring_direction = clean_form_text(request.form, "ring_direction", 15).lower()
    if ring_direction not in ("normal", "reverse"):
        ring_direction = "normal"

    redirect_target = url_for("admin.team_list", member_id=member_id) if member_id else url_for("admin.team_list")

    if len(full_name) < 2 or len(role) < 2:
        flash("Name and designation/role are required.", "error")
        return redirect(redirect_target)
    if email and not is_valid_email(email):
        flash("Please enter a valid email address.", "error")
        return redirect(redirect_target)
    if not is_valid_url(linkedin_url) or not is_valid_url(github_url):
        flash("Social links must start with https:// or http://.", "error")
        return redirect(redirect_target)
    if not ok_c1 or not ok_c2:
        flash("Ring colors must be valid hex codes like #7c3aed or #ff9900 (or left blank for auto colors).", "error")
        return redirect(redirect_target)

    if member_id:
        execute_db(
            """
            UPDATE team_members
            SET full_name=?, role=?, group_type=?, department=?, year_of_study=?, bio=?, photo_path=?,
                email=?, linkedin_url=?, github_url=?,
                ring_color=?, ring_color_2=?, ring_style=?, ring_width=?, ring_speed=?, ring_direction=?,
                sort_order=?, is_active=?, updated_at=datetime('now')
            WHERE id=?
            """,
            (
                full_name, role, group_type, department, year_of_study, bio, photo_path,
                email, linkedin_url, github_url,
                ring_color, ring_color_2, ring_style, ring_width, ring_speed, ring_direction,
                sort_order, is_active, member_id,
            ),
        )
        log_activity("team_updated", "team", f"Updated team member '{full_name}' (#{member_id}).")
        flash(f"Updated '{full_name}'.", "success")
    else:
        new_id = execute_db(
            """
            INSERT INTO team_members (
                full_name, role, group_type, department, year_of_study, bio, photo_path,
                email, linkedin_url, github_url,
                ring_color, ring_color_2, ring_style, ring_width, ring_speed, ring_direction,
                sort_order, is_active
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                full_name, role, group_type, department, year_of_study, bio, photo_path,
                email, linkedin_url, github_url,
                ring_color, ring_color_2, ring_style, ring_width, ring_speed, ring_direction,
                sort_order, is_active,
            ),
        )
        log_activity("team_added", "team", f"Added team member '{full_name}' ({role}).")
        flash(f"Added '{full_name}' to team.", "success")
    return redirect(url_for("admin.team_list"))


@admin_bp.route("/team/<int:member_id>/delete", methods=("POST",))
@permission_required("manage_team")
def team_delete(member_id: int):
    row = query_one("SELECT full_name FROM team_members WHERE id = ?", (member_id,))
    if row:
        execute_db("DELETE FROM team_members WHERE id = ?", (member_id,))
        log_activity("team_deleted", "team", f"Removed team member '{row['full_name']}' (#{member_id}).")
        flash(f"Removed '{row['full_name']}'.", "info")
    return redirect(url_for("admin.team_list"))


# ---------- Leaderboard Management ----------
@admin_bp.route("/leaderboard")
@admin_bp.route("/leaderboard/<int:entry_id>/edit")
@permission_required("manage_leaderboard")
def leaderboard_list(entry_id: int | None = None):
    entries = query_all(
        """
        SELECT l.*, m.full_name, m.email, m.branch, m.year_of_study, m.member_type, m.status AS member_status
        FROM leaderboard l
        JOIN members m ON m.id = l.member_id
        ORDER BY l.points DESC, l.events_attended DESC, m.full_name ASC
        """
    )
    available_members = query_all(
        """
        SELECT id, full_name, branch, year_of_study
        FROM members
        WHERE id NOT IN (SELECT member_id FROM leaderboard)
        ORDER BY full_name ASC
        """
    )
    edit_item = query_one(
        """
        SELECT l.*, m.full_name, m.email, m.branch, m.year_of_study
        FROM leaderboard l
        JOIN members m ON m.id = l.member_id
        WHERE l.id = ?
        """,
        (entry_id,),
    ) if entry_id else None
    return render_template(
        "admin/leaderboard.html",
        entries=entries,
        available_members=available_members,
        edit_item=edit_item,
        branches=BRANCH_CHOICES,
        years=YEAR_CHOICES,
    )


@admin_bp.route("/leaderboard/save", methods=("POST",))
@permission_required("manage_leaderboard")
def leaderboard_save():
    member_id_raw = clean_form_text(request.form, "member_id", 20)
    points_raw = clean_form_text(request.form, "points", 10)
    events_raw = clean_form_text(request.form, "events_attended", 10)
    badges_raw = clean_form_text(request.form, "badges_count", 10)
    note = clean_form_text(request.form, "contributions_note", 300)
    is_visible = 1 if request.form.get("is_visible") == "1" else 0

    if not member_id_raw.isdigit() or not points_raw.isdigit():
        flash("Please select a valid member and enter non-negative points.", "error")
        return redirect(url_for("admin.leaderboard_list"))

    member_id = int(member_id_raw)
    points = max(0, int(points_raw))
    events_attended = max(0, int(events_raw)) if events_raw.isdigit() else 0
    badges_count = max(0, int(badges_raw)) if badges_raw.isdigit() else 0

    member = query_one("SELECT full_name FROM members WHERE id = ?", (member_id,))
    if not member:
        flash("Selected member not found.", "error")
        return redirect(url_for("admin.leaderboard_list"))

    execute_db(
        """
        INSERT INTO leaderboard (member_id, points, events_attended, badges_count, contributions_note, is_visible, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, datetime('now'))
        ON CONFLICT(member_id) DO UPDATE SET
            points = excluded.points,
            events_attended = excluded.events_attended,
            badges_count = excluded.badges_count,
            contributions_note = excluded.contributions_note,
            is_visible = excluded.is_visible,
            updated_at = datetime('now')
        """,
        (member_id, points, events_attended, badges_count, note, is_visible),
    )
    log_activity("leaderboard_updated", "leaderboard", f"Set {member['full_name']} to {points} pts (visible={is_visible}).")
    flash(f"Leaderboard updated for {member['full_name']}.", "success")
    return redirect(url_for("admin.leaderboard_list"))


@admin_bp.route("/leaderboard/create-member", methods=("POST",))
@permission_required("manage_leaderboard")
def leaderboard_create_member():
    """Create a real community member and their initial leaderboard entry atomically."""
    full_name = " ".join(clean_form_text(request.form, "full_name", 120).split())
    email = normalize_email(clean_form_text(request.form, "email", 180))
    branch = clean_form_text(request.form, "branch", 100) or "Other"
    year_of_study = clean_form_text(request.form, "year_of_study", 20) or "1st Year"
    points_raw = clean_form_text(request.form, "points", 10)
    events_raw = clean_form_text(request.form, "events_attended", 10)
    badges_raw = clean_form_text(request.form, "badges_count", 10)
    note = clean_form_text(request.form, "contributions_note", 300)
    is_visible = 1 if request.form.get("is_visible") == "1" else 0

    if len(full_name) < 2 or not is_valid_email(email) or not points_raw.isdigit():
        flash("Please provide a valid student name, email address, and non-negative points.", "error")
        return redirect(url_for("admin.leaderboard_list"))

    points = max(0, int(points_raw))
    events_attended = max(0, int(events_raw)) if events_raw.isdigit() else 0
    badges_count = max(0, int(badges_raw)) if badges_raw.isdigit() else 0

    conn = get_db()
    created_new_member = False
    try:
        conn.execute("BEGIN IMMEDIATE")
        existing = conn.execute(
            "SELECT id, full_name FROM members WHERE LOWER(TRIM(email)) = ? LIMIT 1",
            (email,),
        ).fetchone()
        if existing:
            member_id = existing["id"]
            member_name = existing["full_name"]
        else:
            member_code = generate_member_code(conn, "community")
            cur = conn.execute(
                """
                INSERT INTO members
                    (member_code, full_name, email, branch, year_of_study, member_type, status)
                VALUES (?, ?, ?, ?, ?, 'community', 'active')
                """,
                (member_code, full_name, email, branch, year_of_study),
            )
            member_id = cur.lastrowid
            member_name = full_name
            created_new_member = True

        conn.execute(
            """
            INSERT INTO leaderboard (member_id, points, events_attended, badges_count, contributions_note, is_visible, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, datetime('now'))
            ON CONFLICT(member_id) DO UPDATE SET
                points = excluded.points,
                events_attended = excluded.events_attended,
                badges_count = excluded.badges_count,
                contributions_note = excluded.contributions_note,
                is_visible = excluded.is_visible,
                updated_at = datetime('now')
            """,
            (member_id, points, events_attended, badges_count, note, is_visible),
        )
        conn.commit()
    except DB_INTEGRITY_ERRORS:
        conn.rollback()
        flash("Could not save leaderboard entry due to a duplicate constraint conflict.", "error")
        return redirect(url_for("admin.leaderboard_list"))

    action = "leaderboard_created" if created_new_member else "leaderboard_updated"
    log_activity(action, "leaderboard", f"Saved {member_name} with {points} pts (new_member={created_new_member}).")
    flash(f"Added {member_name} ({points} pts) to the leaderboard.", "success")
    return redirect(url_for("admin.leaderboard_list"))


@admin_bp.route("/leaderboard/<int:entry_id>/toggle", methods=("POST",))
@permission_required("manage_leaderboard")
def leaderboard_toggle(entry_id: int):
    row = query_one(
        "SELECT l.id, l.is_visible, m.full_name FROM leaderboard l JOIN members m ON m.id = l.member_id WHERE l.id = ?",
        (entry_id,),
    )
    if not row:
        flash("Leaderboard entry not found.", "error")
        return redirect(url_for("admin.leaderboard_list"))
    new_vis = 0 if row["is_visible"] else 1
    execute_db(
        "UPDATE leaderboard SET is_visible = ?, updated_at = datetime('now') WHERE id = ?",
        (new_vis, entry_id),
    )
    state = "visible" if new_vis else "hidden"
    log_activity("leaderboard_updated", "leaderboard", f"Set leaderboard entry for {row['full_name']} to {state}.")
    flash(f"{row['full_name']} is now {state} on the public leaderboard.", "success")
    return redirect(url_for("admin.leaderboard_list"))


@admin_bp.route("/leaderboard/<int:entry_id>/delete", methods=("POST",))
@permission_required("manage_leaderboard")
def leaderboard_delete(entry_id: int):
    row = query_one(
        "SELECT l.id, m.full_name FROM leaderboard l JOIN members m ON m.id = l.member_id WHERE l.id = ?",
        (entry_id,),
    )
    if row:
        execute_db("DELETE FROM leaderboard WHERE id = ?", (entry_id,))
        log_activity("leaderboard_removed", "leaderboard", f"Removed {row['full_name']} from leaderboard.")
        flash(f"Removed {row['full_name']} from leaderboard.", "info")
    return redirect(url_for("admin.leaderboard_list"))


# ---------- Feedback & Contact Messages Management ----------
@admin_bp.route("/messages")
@permission_required("manage_messages")
def messages_list():
    status = clean_form_text(request.args, "status", 20).lower()
    q = clean_form_text(request.args, "q", 120)

    sql = "SELECT * FROM contact_messages WHERE 1=1"
    params: list = []
    if status in ("unread", "read", "replied"):
        sql += " AND status = ?"
        params.append(status)
    if q:
        like = f"%{q}%"
        sql += " AND (full_name LIKE ? OR email LIKE ? OR subject LIKE ? OR message LIKE ?)"
        params.extend([like, like, like, like])
    sql += " ORDER BY CASE status WHEN 'unread' THEN 0 WHEN 'read' THEN 1 ELSE 2 END, created_at DESC, id DESC"

    messages = query_all(sql, tuple(params))
    counts = {
        "all": query_one("SELECT COUNT(*) AS c FROM contact_messages")["c"],
        "unread": query_one("SELECT COUNT(*) AS c FROM contact_messages WHERE status = 'unread'")["c"],
        "read": query_one("SELECT COUNT(*) AS c FROM contact_messages WHERE status = 'read'")["c"],
        "replied": query_one("SELECT COUNT(*) AS c FROM contact_messages WHERE status = 'replied'")["c"],
    }
    return render_template(
        "admin/messages.html",
        messages=messages,
        counts=counts,
        status=status,
        q=q,
    )


@admin_bp.route("/messages/<int:msg_id>/status", methods=("POST",))
@permission_required("manage_messages")
def messages_set_status(msg_id: int):
    new_status = clean_form_text(request.form, "status", 20).lower()
    if new_status not in ("unread", "read", "replied"):
        flash("Invalid message status.", "error")
        return redirect(url_for("admin.messages_list"))
    row = query_one("SELECT id, full_name, subject FROM contact_messages WHERE id = ?", (msg_id,))
    if not row:
        flash("Message not found.", "error")
        return redirect(url_for("admin.messages_list"))
    execute_db("UPDATE contact_messages SET status = ? WHERE id = ?", (new_status, msg_id))
    log_activity("message_status_updated", "messages", f"Marked message #{msg_id} from '{row['full_name']}' as {new_status}.")
    flash(f"Message from {row['full_name']} marked as {new_status.title()}.", "success")
    return redirect(url_for("admin.messages_list", status=clean_form_text(request.form, "filter_status", 20)))


@admin_bp.route("/messages/<int:msg_id>/delete", methods=("POST",))
@permission_required("manage_messages")
def messages_delete(msg_id: int):
    row = query_one("SELECT id, full_name, subject FROM contact_messages WHERE id = ?", (msg_id,))
    if row:
        execute_db("DELETE FROM contact_messages WHERE id = ?", (msg_id,))
        log_activity("message_deleted", "messages", f"Deleted feedback message #{msg_id} from '{row['full_name']}'.")
        flash(f"Deleted message from {row['full_name']}.", "info")
    return redirect(url_for("admin.messages_list"))


@admin_bp.route("/messages/bulk-action", methods=("POST",))
@permission_required("manage_messages")
def messages_bulk_action():
    action = clean_form_text(request.form, "bulk_action", 20).lower()
    ids = [int(x) for x in request.form.getlist("message_ids") if x.isdigit()]
    if not ids:
        flash("Select at least one message first.", "info")
        return redirect(url_for("admin.messages_list"))

    placeholders = ",".join("?" for _ in ids)
    conn = get_db()
    if action in ("read", "unread", "replied"):
        conn.execute(f"UPDATE contact_messages SET status = ? WHERE id IN ({placeholders})", (action, *ids))
        conn.commit()
        log_activity("messages_bulk_updated", "messages", f"Marked {len(ids)} message(s) as {action}.")
        flash(f"Marked {len(ids)} message(s) as {action.title()}.", "success")
    elif action == "delete":
        cur = conn.execute(f"DELETE FROM contact_messages WHERE id IN ({placeholders})", tuple(ids))
        deleted = cur.rowcount
        conn.commit()
        log_activity("messages_bulk_deleted", "messages", f"Deleted {deleted} selected message(s).")
        flash(f"Deleted {deleted} selected message(s).", "info")
    else:
        flash("Invalid bulk action requested.", "error")
    return redirect(url_for("admin.messages_list"))
