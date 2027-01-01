"""Admin Events management routes: CRUD, Google Form link, CSV/Excel attendee import, attendance toggle."""

import csv
import io

from flask import Response, flash, redirect, render_template, request, url_for

from db import DB_INTEGRITY_ERRORS, execute_db, get_db, query_all, query_one
from routes.admin import admin_bp
from routes.admin.common import (
    get_media_choices,
    log_activity,
    match_spreadsheet_col,
    parse_spreadsheet_rows,
    unique_event_slug,
)
from routes.helpers import clean_form_text, is_valid_email, is_valid_url, normalize_email, normalize_student_id
from security import permission_required


def _fetch_all_events() -> list:
    return query_all(
        """
        SELECT e.*,
               (SELECT COUNT(*) FROM event_registrations r WHERE r.event_id = e.id AND r.status != 'cancelled') AS reg_count,
               (SELECT COUNT(*) FROM event_registrations r WHERE r.event_id = e.id AND r.status = 'attended') AS attended_count
        FROM events e
        ORDER BY e.event_date DESC, e.id DESC
        """
    )


@admin_bp.route("/events")
@permission_required("manage_events")
def events_list():
    return render_template(
        "admin/events.html",
        events=_fetch_all_events(),
        media_items=get_media_choices(),
        edit_event=None,
    )


@admin_bp.route("/events/sample-csv")
@permission_required("manage_events")
def events_sample_csv():
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["Full Name", "Email Address", "Phone Number", "Student ID", "Branch", "Academic Year"])
    writer.writerow(["Student Full Name", "student@college.edu", "9876543210", "313302224001", "CSE", "3rd Year"])
    return Response(
        buf.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment; filename=event_attendees_template.csv"},
    )


@admin_bp.route("/events/save", methods=("POST",))
@admin_bp.route("/events/<int:event_id>/save", methods=("POST",))
@permission_required("manage_events")
def events_save(event_id: int | None = None):
    title = clean_form_text(request.form, "title", 180)
    category = clean_form_text(request.form, "category", 60) or "Workshop"
    event_date = clean_form_text(request.form, "event_date", 20)
    start_time = clean_form_text(request.form, "start_time", 20)
    end_time = clean_form_text(request.form, "end_time", 20)
    venue = clean_form_text(request.form, "venue", 200)
    short_desc = clean_form_text(request.form, "short_description", 400)
    full_desc = clean_form_text(request.form, "full_description", 4000)
    agenda = clean_form_text(request.form, "agenda", 2000)
    speaker_name = clean_form_text(request.form, "speaker_name", 140)
    image_path = clean_form_text(request.form, "image_path", 300)
    registration_url = clean_form_text(request.form, "registration_url", 300)
    deadline = clean_form_text(request.form, "registration_deadline", 20) or None
    max_raw = clean_form_text(request.form, "max_participants", 10)
    max_participants = int(max_raw) if max_raw.isdigit() and int(max_raw) > 0 else None
    status = clean_form_text(request.form, "status", 20)
    if status not in ("upcoming", "ongoing", "completed", "cancelled"):
        status = "upcoming"
    reg_enabled = 1 if request.form.get("registration_enabled") == "1" else 0
    is_featured = 1 if request.form.get("is_featured") == "1" else 0
    is_published = 1 if request.form.get("is_published") == "1" else 0

    errors = []
    if len(title) < 3:
        errors.append("Event title must be at least 3 characters.")
    if not event_date:
        errors.append("Event date is required.")
    if len(venue) < 2:
        errors.append("Venue is required.")
    if len(short_desc) < 8:
        errors.append("Please provide a short description.")
    if registration_url and not is_valid_url(registration_url):
        errors.append("Google Form / registration link must start with https:// or http://.")

    if errors:
        for err in errors:
            flash(err, "error")
        return redirect(url_for("admin.events_edit", event_id=event_id) if event_id else url_for("admin.events_list"))

    slug = unique_event_slug(title, exclude_id=event_id)
    if event_id:
        execute_db(
            """
            UPDATE events
            SET slug=?, title=?, category=?, event_date=?, start_time=?, end_time=?, venue=?,
                short_description=?, full_description=?, agenda=?, speaker_name=?, image_path=?,
                registration_enabled=?, registration_deadline=?, registration_url=?, max_participants=?,
                status=?, is_featured=?, is_published=?, updated_at=datetime('now')
            WHERE id=?
            """,
            (
                slug, title, category, event_date, start_time, end_time, venue,
                short_desc, full_desc, agenda, speaker_name, image_path,
                reg_enabled, deadline, registration_url, max_participants,
                status, is_featured, is_published, event_id,
            ),
        )
        log_activity("event_updated", "events", f"Updated event '{title}' (#{event_id}).")
        flash(f"Event '{title}' updated.", "success")
    else:
        new_id = execute_db(
            """
            INSERT INTO events
                (slug, title, category, event_date, start_time, end_time, venue,
                 short_description, full_description, agenda, speaker_name, image_path,
                 registration_enabled, registration_deadline, registration_url, max_participants,
                 status, is_featured, is_published)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                slug, title, category, event_date, start_time, end_time, venue,
                short_desc, full_desc, agenda, speaker_name, image_path,
                reg_enabled, deadline, registration_url, max_participants,
                status, is_featured, is_published,
            ),
        )
        log_activity("event_created", "events", f"Created event '{title}' (#{new_id}).")
        flash(f"Event '{title}' created.", "success")

    return redirect(url_for("admin.events_list"))


@admin_bp.route("/events/<int:event_id>/edit")
@permission_required("manage_events")
def events_edit(event_id: int):
    edit_event = query_one("SELECT * FROM events WHERE id = ?", (event_id,))
    if not edit_event:
        flash("Event not found.", "error")
        return redirect(url_for("admin.events_list"))

    registrations = query_all(
        """
        SELECT * FROM event_registrations
        WHERE event_id = ?
        ORDER BY CASE status WHEN 'attended' THEN 0 WHEN 'registered' THEN 1 ELSE 2 END,
                 registered_at DESC, id DESC
        """,
        (event_id,),
    )
    attended_total = sum(1 for r in registrations if r["status"] == "attended")
    return render_template(
        "admin/events.html",
        events=_fetch_all_events(),
        media_items=get_media_choices(),
        edit_event=edit_event,
        registrations=registrations,
        attended_total=attended_total,
    )


@admin_bp.route("/events/<int:event_id>/import-attendees", methods=("POST",))
@admin_bp.route("/events/import-attendees", methods=("POST",))
@permission_required("manage_events")
def events_import_attendees(event_id: int | None = None):
    """Import event participants/attendees from a Google Form CSV or Excel (.xlsx) file."""
    target_id = event_id
    if target_id is None:
        raw_ev = clean_form_text(request.form, "event_id", 20)
        if not raw_ev.isdigit():
            flash("Please select the event you want to upload attendees for.", "error")
            return redirect(url_for("admin.events_list"))
        target_id = int(raw_ev)

    event = query_one("SELECT id, title FROM events WHERE id = ?", (target_id,))
    if not event:
        flash("Selected event not found.", "error")
        return redirect(url_for("admin.events_list"))

    import_status = clean_form_text(request.form, "import_status", 20).lower()
    if import_status not in ("attended", "registered"):
        import_status = "attended"

    headers, rows, parse_err = parse_spreadsheet_rows(request.files.get("attendee_file"))
    if parse_err:
        flash(parse_err, "error")
        return redirect(url_for("admin.events_edit", event_id=target_id))

    col_name = match_spreadsheet_col(headers, ("full name", "student name", "participant name", "name"))
    col_email = match_spreadsheet_col(
        headers,
        ("college email address", "college email", "email address", "email", "personal email", "gmail"),
    )
    col_phone = match_spreadsheet_col(
        headers, ("contact number", "phone number", "mobile number", "whatsapp", "phone", "contact", "mobile")
    )
    col_sid = match_spreadsheet_col(
        headers, ("student id", "enrollment number", "enrollment no", "enrollment", "roll number", "roll no", "roll")
    )
    col_branch = match_spreadsheet_col(headers, ("branch", "department", "stream"))
    col_year = match_spreadsheet_col(headers, ("current academic year", "academic year", "year of study", "year", "semester"))

    if not col_name or not col_email:
        flash(
            "File must contain at least a Name column and an Email column. "
            f"Detected headers: {', '.join(headers[:8])}",
            "error",
        )
        return redirect(url_for("admin.events_edit", event_id=target_id))

    added = 0
    updated = 0
    skipped = 0
    invalid = 0
    conn = get_db()

    for row in rows:
        full_name = " ".join((row.get(col_name) or "").strip().split())[:120]
        email = normalize_email(row.get(col_email) or "")[:180]
        phone = (row.get(col_phone) or "").strip()[:25] if col_phone else ""
        student_id = normalize_student_id(row.get(col_sid) or "")[:40] if col_sid else ""
        branch = (row.get(col_branch) or "").strip()[:100] if col_branch else "Other"
        if not branch:
            branch = "Other"
        year_of_study = (row.get(col_year) or "").strip()[:20] if col_year else "Other"
        if not year_of_study:
            year_of_study = "Other"

        if not full_name and not email:
            continue
        if len(full_name) < 2 or not is_valid_email(email):
            invalid += 1
            continue

        existing = conn.execute(
            "SELECT id, status FROM event_registrations WHERE event_id = ? AND LOWER(TRIM(email)) = ?",
            (target_id, email),
        ).fetchone()
        if existing:
            # Never silently downgrade an already-attended participant to 'registered' during import.
            if import_status == "attended" and existing["status"] != "attended":
                conn.execute(
                    "UPDATE event_registrations SET status = ?, full_name = ?, phone = CASE WHEN ? != '' THEN ? ELSE phone END, student_id = CASE WHEN ? != '' THEN ? ELSE student_id END WHERE id = ?",
                    (import_status, full_name, phone, phone, student_id, student_id, existing["id"]),
                )
                updated += 1
            else:
                skipped += 1
            continue

        conn.execute("SAVEPOINT sp_evt_import")
        try:
            conn.execute(
                """
                INSERT INTO event_registrations
                    (event_id, full_name, email, phone, student_id, branch, year_of_study, status)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (target_id, full_name, email, phone, student_id, branch, year_of_study, import_status),
            )
            conn.execute("RELEASE SAVEPOINT sp_evt_import")
            added += 1
        except DB_INTEGRITY_ERRORS:
            conn.execute("ROLLBACK TO SAVEPOINT sp_evt_import")
            conn.execute("RELEASE SAVEPOINT sp_evt_import")
            skipped += 1

    conn.commit()
    log_activity(
        "event_attendees_imported",
        "events",
        f"Imported attendees for '{event['title']}' (#{target_id}): {added} added, {updated} marked {import_status}, {skipped} skipped, {invalid} invalid.",
    )
    msg = f"Imported for '{event['title']}': {added} added, {updated} updated to {import_status}, {skipped} duplicate(s) skipped."
    if invalid:
        msg += f" {invalid} row(s) skipped due to invalid name/email."
    flash(msg, "success" if (added + updated) > 0 else "info")
    return redirect(url_for("admin.events_edit", event_id=target_id))


@admin_bp.route("/events/<int:event_id>/registrations/<int:reg_id>/status", methods=("POST",))
@permission_required("manage_events")
def events_registration_status(event_id: int, reg_id: int):
    new_status = clean_form_text(request.form, "status", 20).lower()
    if new_status not in ("registered", "attended", "cancelled"):
        flash("Invalid registration status.", "error")
        return redirect(url_for("admin.events_edit", event_id=event_id))

    reg = query_one(
        "SELECT id, full_name FROM event_registrations WHERE id = ? AND event_id = ?",
        (reg_id, event_id),
    )
    if reg:
        execute_db("UPDATE event_registrations SET status = ? WHERE id = ?", (new_status, reg_id))
        log_activity(
            "event_attendance_updated",
            "events",
            f"Marked '{reg['full_name']}' as {new_status} for event #{event_id}.",
        )
        flash(f"Marked {reg['full_name']} as {new_status.title()}.", "success")
    return redirect(url_for("admin.events_edit", event_id=event_id))


@admin_bp.route("/events/<int:event_id>/registrations/<int:reg_id>/edit", methods=("POST",))
@permission_required("manage_events")
def events_registration_edit(event_id: int, reg_id: int):
    reg = query_one("SELECT * FROM event_registrations WHERE id = ? AND event_id = ?", (reg_id, event_id))
    return_to = clean_form_text(request.form, "return_to", 20)
    dest = (
        url_for("admin.certificate_bulk", event_id=event_id, category=clean_form_text(request.form, "category", 40) or "participation")
        if return_to == "bulk"
        else url_for("admin.events_edit", event_id=event_id)
    )
    if not reg:
        flash("Participant record not found.", "error")
        return redirect(dest)

    full_name = " ".join(clean_form_text(request.form, "full_name", 120).split())
    email = normalize_email(clean_form_text(request.form, "email", 180))
    student_id = normalize_student_id(clean_form_text(request.form, "student_id", 40))
    branch = clean_form_text(request.form, "branch", 100) or reg["branch"]
    year_of_study = clean_form_text(request.form, "year_of_study", 20) or reg["year_of_study"]

    if len(full_name) < 2 or not is_valid_email(email):
        flash("Please provide a valid participant name and email address.", "error")
        return redirect(dest)

    try:
        execute_db(
            """
            UPDATE event_registrations
            SET full_name = ?, email = ?, student_id = ?, branch = ?, year_of_study = ?
            WHERE id = ? AND event_id = ?
            """,
            (full_name, email, student_id, branch, year_of_study, reg_id, event_id),
        )
        log_activity("event_registration_updated", "events", f"Updated participant '{full_name}' (#{reg_id}) in event #{event_id}.")
        flash(f"Updated participant '{full_name}'.", "success")
    except DB_INTEGRITY_ERRORS:
        flash("Another participant in this event already uses that email address.", "error")
    return redirect(dest)


@admin_bp.route("/events/<int:event_id>/registrations/<int:reg_id>/delete", methods=("POST",))
@permission_required("manage_events")
def events_registration_delete(event_id: int, reg_id: int):
    return_to = clean_form_text(request.form, "return_to", 20)
    dest = (
        url_for("admin.certificate_bulk", event_id=event_id, category=clean_form_text(request.form, "category", 40) or "participation")
        if return_to == "bulk"
        else url_for("admin.events_edit", event_id=event_id)
    )
    reg = query_one(
        "SELECT id, full_name FROM event_registrations WHERE id = ? AND event_id = ?",
        (reg_id, event_id),
    )
    if reg:
        execute_db("DELETE FROM event_registrations WHERE id = ?", (reg_id,))
        log_activity("event_registration_deleted", "events", f"Removed '{reg['full_name']}' from event #{event_id}.")
        flash(f"Removed {reg['full_name']}.", "info")
    return redirect(dest)


@admin_bp.route("/events/<int:event_id>/registrations/bulk-delete", methods=("POST",))
@permission_required("manage_events")
def events_registrations_bulk_delete(event_id: int):
    return_to = clean_form_text(request.form, "return_to", 20)
    category = clean_form_text(request.form, "category", 40) or "participation"
    dest = (
        url_for("admin.certificate_bulk", event_id=event_id, category=category)
        if return_to == "bulk"
        else url_for("admin.events_edit", event_id=event_id)
    )
    ids = [int(x) for x in request.form.getlist("registration_ids") if x.isdigit()]
    if not ids:
        flash("Select at least one participant to delete.", "info")
        return redirect(dest)

    placeholders = ",".join("?" for _ in ids)
    conn = get_db()
    cur = conn.execute(
        f"DELETE FROM event_registrations WHERE event_id = ? AND id IN ({placeholders})",
        (event_id, *ids),
    )
    deleted_count = cur.rowcount
    conn.commit()
    log_activity("event_registrations_deleted", "events", f"Bulk removed {deleted_count} participant(s) from event #{event_id}.")
    flash(f"Removed {deleted_count} selected participant(s).", "info")
    return redirect(dest)


@admin_bp.route("/events/<int:event_id>/delete", methods=("POST",))
@permission_required("manage_events")
def events_delete(event_id: int):
    ev = query_one("SELECT id, title FROM events WHERE id = ?", (event_id,))
    if ev:
        execute_db("DELETE FROM events WHERE id = ?", (event_id,))
        log_activity("event_deleted", "events", f"Deleted event '{ev['title']}' (#{event_id}).")
        flash(f"Deleted event '{ev['title']}'.", "info")
    return redirect(url_for("admin.events_list"))
