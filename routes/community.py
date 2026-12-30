"""Community pages blueprint: Announcements, Media Gallery, Resources, Our Team, Leaderboard."""

from flask import Blueprint, render_template, request

from db import query_all
from routes.helpers import clean_form_text, get_leaderboard_entries

community_bp = Blueprint("community", __name__)


@community_bp.route("/announcements")
def announcements():
    category_filter = clean_form_text(request.args, "category", 60)
    sql = """
        SELECT * FROM announcements
        WHERE is_active = 1
          AND (expires_at IS NULL OR expires_at = '' OR date(expires_at) >= date('now'))
    """
    params: list = []
    if category_filter:
        sql += " AND category = ?"
        params.append(category_filter)
    sql += " ORDER BY is_pinned DESC, published_date DESC, id DESC"

    items = query_all(sql, tuple(params))
    categories = [
        row["category"]
        for row in query_all(
            "SELECT DISTINCT category FROM announcements WHERE is_active = 1 ORDER BY category ASC"
        )
    ]
    return render_template(
        "pages/announcements.html",
        announcements=items,
        categories=categories,
        category_filter=category_filter,
    )


@community_bp.route("/media")
def media_gallery():
    category_filter = clean_form_text(request.args, "category", 60)
    sql = """
        SELECT m.*, e.title AS event_title, e.slug AS event_slug
        FROM media m
        LEFT JOIN events e ON e.id = m.event_id
        WHERE m.is_published = 1
    """
    params: list = []
    if category_filter:
        sql += " AND m.category = ?"
        params.append(category_filter)
    sql += " ORDER BY m.sort_order ASC, m.uploaded_at DESC"

    items = query_all(sql, tuple(params))
    categories = [
        row["category"]
        for row in query_all(
            "SELECT DISTINCT category FROM media WHERE is_published = 1 ORDER BY category ASC"
        )
    ]
    return render_template(
        "pages/media.html",
        media_items=items,
        categories=categories,
        category_filter=category_filter,
    )


@community_bp.route("/resources")
def resources():
    category_filter = clean_form_text(request.args, "category", 60)
    difficulty_filter = clean_form_text(request.args, "difficulty", 30).lower()

    sql = "SELECT * FROM resources WHERE is_active = 1"
    params: list = []
    if category_filter:
        sql += " AND category = ?"
        params.append(category_filter)
    if difficulty_filter in ("beginner", "intermediate", "advanced"):
        sql += " AND difficulty = ?"
        params.append(difficulty_filter)
    sql += " ORDER BY is_featured DESC, sort_order ASC, id ASC"

    items = query_all(sql, tuple(params))
    categories = [
        row["category"]
        for row in query_all(
            "SELECT DISTINCT category FROM resources WHERE is_active = 1 ORDER BY category ASC"
        )
    ]
    return render_template(
        "pages/resources.html",
        resources=items,
        categories=categories,
        category_filter=category_filter,
        difficulty_filter=difficulty_filter,
    )


@community_bp.route("/team")
def team():
    members = query_all(
        """
        SELECT * FROM team_members
        WHERE is_active = 1
        ORDER BY CASE group_type WHEN 'faculty' THEN 0 WHEN 'core' THEN 1 ELSE 2 END,
                 sort_order ASC, full_name ASC
        """
    )
    grouped = {
        "faculty": [m for m in members if m["group_type"] == "faculty"],
        "core": [m for m in members if m["group_type"] == "core"],
        "volunteer": [m for m in members if m["group_type"] == "volunteer"],
    }
    return render_template("pages/team.html", grouped_team=grouped, total_team=len(members))


@community_bp.route("/leaderboard")
def leaderboard():
    entries = get_leaderboard_entries(limit=None)
    top_points = entries[0]["points"] if entries else 0
    return render_template(
        "pages/leaderboard.html",
        entries=entries,
        top_points=top_points,
    )
