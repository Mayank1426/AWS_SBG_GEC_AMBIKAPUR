"""Events blueprint: listing, event details, and student registration."""

from datetime import date

from flask import Blueprint, abort, flash, redirect, render_template, request, url_for

from db import DB_INTEGRITY_ERRORS, execute_db, query_all, query_one
from routes.helpers import (
    BRANCH_CHOICES,
    YEAR_CHOICES,
    clean_form_text,
    get_event_registration_count,
    is_valid_email,
    is_valid_phone,
)

events_bp = Blueprint("events", __name__, url_prefix="/events")


@events_bp.route("/")
def list_events():
    status_filter = clean_form_text(request.args, "status", 20).lower()
    category_filter = clean_form_text(request.args, "category", 60)

    sql = "SELECT * FROM events WHERE status != 'cancelled' AND is_published = 1"
    params: list = []

    if status_filter in ("upcoming", "ongoing", "completed"):
        sql += " AND status = ?"
        params.append(status_filter)
    if category_filter:
        sql += " AND category = ?"
        params.append(category_filter)

    sql += " ORDER BY CASE status WHEN 'ongoing' THEN 0 WHEN 'upcoming' THEN 1 ELSE 2 END, event_date DESC"
    events = query_all(sql, tuple(params))

    categories = [
        row["category"]
        for row in query_all(
            "SELECT DISTINCT category FROM events WHERE status != 'cancelled' AND is_published = 1 ORDER BY category ASC"
        )
    ]
    return render_template(
        "pages/events.html",
        events=events,
        categories=categories,
        status_filter=status_filter,
        category_filter=category_filter,
    )


def _registration_state(event, registered_count: int) -> tuple[bool, str]:
    """Determine whether an event is currently open for registration."""
    if event["status"] not in ("upcoming", "ongoing"):
        return False, "Registration is closed for this event."
    if not event["registration_enabled"]:
        return False, "Registration is currently paused for this event."
    deadline = (event["registration_deadline"] or "").strip()
    if deadline and deadline < date.today().isoformat():
        return False, "The registration deadline has passed."
    if event["max_participants"] and registered_count >= event["max_participants"]:
        return False, "This event has reached full capacity."
    return True, ""


@events_bp.route("/<slug>")
def event_detail(slug: str):
    event = query_one("SELECT * FROM events WHERE slug = ?", (slug,))
    if not event:
        abort(404)

    registered_count = get_event_registration_count(event["id"])
    can_register, closed_reason = _registration_state(event, registered_count)
    related_media = query_all(
        """
        SELECT id, title, caption, image_path, uploaded_at
        FROM media
        WHERE event_id = ? AND is_published = 1
        ORDER BY sort_order ASC, uploaded_at DESC
        """,
        (event["id"],),
    )
    return render_template(
        "pages/event_detail.html",
        event=event,
        registered_count=registered_count,
        can_register=can_register,
        closed_reason=closed_reason,
        related_media=related_media,
        branches=BRANCH_CHOICES,
        years=YEAR_CHOICES,
        form_data={},
    )


@events_bp.route("/<slug>/register", methods=("POST",))
def register_event(slug: str):
    event = query_one("SELECT * FROM events WHERE slug = ?", (slug,))
    if not event:
        abort(404)

    registered_count = get_event_registration_count(event["id"])
    can_register, closed_reason = _registration_state(event, registered_count)
    if not can_register:
        flash(closed_reason, "error")
        return redirect(url_for("events.event_detail", slug=slug))

    full_name = clean_form_text(request.form, "full_name", 120)
    email = clean_form_text(request.form, "email", 180).lower()
    phone = clean_form_text(request.form, "phone", 25)
    student_id = clean_form_text(request.form, "student_id", 40)
    branch = clean_form_text(request.form, "branch", 100)
    year_of_study = clean_form_text(request.form, "year_of_study", 20)
    expectation = clean_form_text(request.form, "expectation", 500)

    errors = []
    if len(full_name) < 2:
        errors.append("Please enter your full name.")
    if not is_valid_email(email):
        errors.append("Please enter a valid email address.")
    if phone and not is_valid_phone(phone):
        errors.append("Please enter a valid phone number.")
    if branch not in BRANCH_CHOICES:
        errors.append("Please select your branch.")
    if year_of_study not in YEAR_CHOICES:
        errors.append("Please select your year of study.")

    if errors:
        for err in errors:
            flash(err, "error")
        return render_template(
            "pages/event_detail.html",
            event=event,
            registered_count=registered_count,
            can_register=can_register,
            closed_reason=closed_reason,
            related_media=[],
            branches=BRANCH_CHOICES,
            years=YEAR_CHOICES,
            form_data=request.form,
        ), 400

    try:
        execute_db(
            """
            INSERT INTO event_registrations
                (event_id, full_name, email, phone, student_id, branch, year_of_study, expectation)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (event["id"], full_name, email, phone, student_id, branch, year_of_study, expectation),
        )
        flash(f"You are registered for {event['title']}! We look forward to seeing you there.", "success")
    except DB_INTEGRITY_ERRORS:
        flash("This email address is already registered for this event.", "info")

    return redirect(url_for("events.event_detail", slug=slug))
