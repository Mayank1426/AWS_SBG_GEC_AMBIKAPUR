"""Admin Members & Founding Member Applications management routes (Phase 4 workflow)."""

import csv
import io
import math

from flask import Response, flash, g, redirect, render_template, request, url_for

from db import DB_INTEGRITY_ERRORS, execute_db, get_db, query_all, query_one
from routes.admin import admin_bp
from routes.admin.common import log_activity, match_spreadsheet_col, parse_spreadsheet_rows, upsert_settings
from routes.helpers import (
    BRANCH_CHOICES,
    YEAR_CHOICES,
    clean_form_text,
    generate_member_code,
    get_site_settings,
    is_valid_email,
    is_valid_phone,
    is_valid_url,
    normalize_email,
    normalize_student_id,
)
from security import permission_required

APPS_PER_PAGE = 15


# ---------- Members Management ----------
@admin_bp.route("/members")
@admin_bp.route("/members/<int:member_id>/edit")
@permission_required("manage_members")
def members_list(member_id: int | None = None):
    q = clean_form_text(request.args, "q", 120)
    branch = clean_form_text(request.args, "branch", 100)
    year = clean_form_text(request.args, "year", 20)
    status = clean_form_text(request.args, "status", 20)
    member_type = clean_form_text(request.args, "type", 20)

    sql = """
        SELECT m.*, a.application_code,
               (SELECT c.id FROM certificates c
                WHERE c.member_id = m.id AND c.certificate_type = 'founding_member' AND c.status = 'issued'
                ORDER BY c.id DESC LIMIT 1) AS fm_cert_id,
               (SELECT c.certificate_id FROM certificates c
                WHERE c.member_id = m.id AND c.certificate_type = 'founding_member' AND c.status = 'issued'
                ORDER BY c.id DESC LIMIT 1) AS fm_cert_code
        FROM members m
        LEFT JOIN founding_member_applications a ON a.id = m.application_id
        WHERE m.is_deleted = 0
    """
    params: list = []
    if q:
        like = f"%{q}%"
        sql += """ AND (
            m.full_name LIKE ? OR m.email LIKE ? OR m.personal_email LIKE ?
            OR m.student_id LIKE ? OR m.member_code LIKE ?
        )"""
        params.extend([like, like, like, like, like])
    if branch:
        sql += " AND m.branch = ?"
        params.append(branch)
    if year:
        sql += " AND m.year_of_study = ?"
        params.append(year)
    if status in ("active", "inactive", "alumni"):
        sql += " AND m.status = ?"
        params.append(status)
    if member_type in ("founding", "community"):
        sql += " AND m.member_type = ?"
        params.append(member_type)
    sql += " ORDER BY CASE m.member_type WHEN 'founding' THEN 0 ELSE 1 END, m.joined_at DESC, m.id DESC"

    members = query_all(sql, tuple(params))
    edit_member = query_one(
        """
        SELECT m.*, a.application_code
        FROM members m
        LEFT JOIN founding_member_applications a ON a.id = m.application_id
        WHERE m.id = ?
        """,
        (member_id,),
    ) if member_id else None
    trashed_members = query_all(
        """
        SELECT m.*, a.application_code
        FROM members m
        LEFT JOIN founding_member_applications a ON a.id = m.application_id
        WHERE m.is_deleted = 1
        ORDER BY m.deleted_at DESC, m.id DESC
        """
    )
    counts = {
        "all": query_one("SELECT COUNT(*) AS c FROM members WHERE is_deleted = 0")["c"],
        "founding": query_one("SELECT COUNT(*) AS c FROM members WHERE member_type = 'founding' AND is_deleted = 0")["c"],
        "community": query_one("SELECT COUNT(*) AS c FROM members WHERE member_type = 'community' AND is_deleted = 0")["c"],
        "trash": len(trashed_members),
    }
    return render_template(
        "admin/members.html",
        members=members,
        trashed_members=trashed_members,
        counts=counts,
        branches=BRANCH_CHOICES,
        years=YEAR_CHOICES,
        edit_member=edit_member,
        q=q,
        branch=branch,
        year=year,
        status=status,
        member_type=member_type,
    )


@admin_bp.route("/members/<int:member_id>/save", methods=("POST",))
@permission_required("manage_members")
def members_save(member_id: int):
    existing = query_one("SELECT * FROM members WHERE id = ?", (member_id,))
    if not existing:
        flash("Member not found.", "error")
        return redirect(url_for("admin.members_list"))

    full_name = " ".join(clean_form_text(request.form, "full_name", 120).split())
    email = normalize_email(clean_form_text(request.form, "email", 180))
    personal_email = normalize_email(clean_form_text(request.form, "personal_email", 180))
    phone = clean_form_text(request.form, "phone", 25)
    student_id = normalize_student_id(clean_form_text(request.form, "student_id", 40)) or None
    branch = clean_form_text(request.form, "branch", 100)
    year_of_study = clean_form_text(request.form, "year_of_study", 20)
    member_type = clean_form_text(request.form, "member_type", 20)
    if member_type not in ("founding", "community"):
        member_type = existing["member_type"]
    status = clean_form_text(request.form, "status", 20)
    if status not in ("active", "inactive", "alumni"):
        status = existing["status"]

    if len(full_name) < 2 or not is_valid_email(email):
        flash("Please provide a valid member name and college email.", "error")
        return redirect(url_for("admin.members_list", member_id=member_id))
    if personal_email and not is_valid_email(personal_email):
        flash("Please provide a valid personal email address.", "error")
        return redirect(url_for("admin.members_list", member_id=member_id))
    if phone and not is_valid_phone(phone):
        flash("Please provide a valid contact number.", "error")
        return redirect(url_for("admin.members_list", member_id=member_id))

    try:
        # member_code is intentionally immutable and never overwritten during ordinary edits.
        execute_db(
            """
            UPDATE members
            SET full_name=?, email=?, personal_email=?, phone=?, student_id=?, branch=?,
                year_of_study=?, member_type=?, status=?, updated_at=datetime('now')
            WHERE id=?
            """,
            (full_name, email, personal_email, phone, student_id, branch, year_of_study, member_type, status, member_id),
        )
        code_label = existing["member_code"] or f"#{member_id}"
        if status != existing["status"]:
            action = "member_status_changed"
            desc = f"Changed status of member {code_label} ({full_name}) from '{existing['status']}' to '{status}'."
        else:
            action = "member_updated"
            desc = f"Updated details for member {code_label} ({full_name})."
        log_activity(action, "members", desc)
        flash(f"Updated member {code_label} ({full_name}).", "success")
    except DB_INTEGRITY_ERRORS:
        flash("That college email or enrollment number is already used by another member.", "error")
    return redirect(url_for("admin.members_list"))


@admin_bp.route("/members/export")
@permission_required("manage_members")
def members_export():
    rows = query_all(
        """
        SELECT m.member_code, m.full_name, m.email, m.personal_email, m.phone, m.student_id,
               m.branch, m.year_of_study, m.member_type, m.status, a.application_code,
               m.approved_at, m.joined_at
        FROM members m
        LEFT JOIN founding_member_applications a ON a.id = m.application_id
        WHERE m.is_deleted = 0
        ORDER BY m.id ASC
        """
    )
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([
        "Member ID", "Full Name", "College Email", "Personal Email", "Contact",
        "Enrollment No.", "Branch", "Academic Year", "Category", "Status",
        "Application ID", "Approved At", "Joined At",
    ])
    for r in rows:
        writer.writerow([
            r["member_code"], r["full_name"], r["email"], r["personal_email"], r["phone"],
            r["student_id"], r["branch"], r["year_of_study"], r["member_type"], r["status"],
            r["application_code"] or "", r["approved_at"] or "", r["joined_at"],
        ])

    log_activity("members_exported", "members", f"Exported {len(rows)} member record(s) to CSV.")
    return Response(
        buf.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment; filename=aws_sbg_members.csv"},
    )


def _match_csv_col(headers: list[str], aliases: tuple[str, ...]) -> str | None:
    """Find the first CSV header matching any normalized alias (exact then substring)."""
    normalized = {h: h.strip().lower() for h in headers}
    for alias in aliases:
        for orig, low in normalized.items():
            if low == alias:
                return orig
    for alias in aliases:
        for orig, low in normalized.items():
            if alias in low:
                return orig
    return None


@admin_bp.route("/members/sample-csv")
@permission_required("manage_members")
def members_sample_csv():
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["Full Name", "College Email", "Personal Email", "Branch", "Academic Year", "Student ID", "Contact Number"])
    writer.writerow(["Student Full Name", "student@college.edu", "student@gmail.com", "Computer Science & Engineering (CSE)", "3rd Year", "313302224001", "9876543210"])
    return Response(
        buf.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment; filename=aws_sbg_members_template.csv"},
    )


@admin_bp.route("/members/add", methods=("POST",))
@permission_required("manage_members")
def members_add():
    full_name = " ".join(clean_form_text(request.form, "full_name", 120).split())
    email = normalize_email(clean_form_text(request.form, "email", 180))
    personal_email = normalize_email(clean_form_text(request.form, "personal_email", 180))
    phone = clean_form_text(request.form, "phone", 25)
    student_id = normalize_student_id(clean_form_text(request.form, "student_id", 40)) or None
    branch = clean_form_text(request.form, "branch", 100) or "Other"
    year_of_study = clean_form_text(request.form, "year_of_study", 20) or "1st Year"
    member_type = clean_form_text(request.form, "member_type", 20)
    if member_type not in ("founding", "community"):
        member_type = "founding"

    if len(full_name) < 2 or not is_valid_email(email):
        flash("Please provide a valid full name and email address.", "error")
        return redirect(url_for("admin.members_list"))
    if personal_email and not is_valid_email(personal_email):
        flash("Please provide a valid personal email address.", "error")
        return redirect(url_for("admin.members_list"))
    if phone and not is_valid_phone(phone):
        flash("Please provide a valid contact number (10–15 digits).", "error")
        return redirect(url_for("admin.members_list"))

    conn = get_db()
    try:
        conn.execute("BEGIN IMMEDIATE")
        if student_id:
            existing = conn.execute(
                """
                SELECT id, member_code, is_deleted FROM members
                WHERE LOWER(TRIM(email)) = ?
                   OR (student_id IS NOT NULL AND UPPER(REPLACE(TRIM(student_id), ' ', '')) = ?)
                LIMIT 1
                """,
                (email, student_id),
            ).fetchone()
        else:
            existing = conn.execute(
                "SELECT id, member_code, is_deleted FROM members WHERE LOWER(TRIM(email)) = ? LIMIT 1",
                (email,),
            ).fetchone()
        if existing:
            conn.rollback()
            if existing["is_deleted"]:
                flash(
                    f"Member {existing['member_code'] or existing['id']} already exists in Trash. Restore them from the Trash container below.",
                    "info",
                )
            else:
                flash(f"Member already exists ({existing['member_code'] or existing['id']}). Duplicate blocked.", "info")
            return redirect(url_for("admin.members_list"))

        code = generate_member_code(conn, member_type)
        conn.execute(
            """
            INSERT INTO members
                (member_code, full_name, email, personal_email, phone, student_id,
                 branch, year_of_study, member_type, status, approved_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', datetime('now'))
            """,
            (code, full_name, email, personal_email, phone, student_id, branch, year_of_study, member_type),
        )
        conn.commit()
    except DB_INTEGRITY_ERRORS:
        conn.rollback()
        flash("A member with that email or enrollment number already exists.", "error")
        return redirect(url_for("admin.members_list"))

    log_activity("member_created", "members", f"Manually added {member_type} member {code} ({full_name}).")
    flash(f"Added {full_name} with Member ID {code}.", "success")
    return redirect(url_for("admin.members_list"))


@admin_bp.route("/members/import-csv", methods=("POST",))
@permission_required("manage_members")
def members_import_csv():
    member_type = clean_form_text(request.form, "member_type", 20)
    if member_type not in ("founding", "community"):
        member_type = "founding"

    headers, rows, parse_err = parse_spreadsheet_rows(request.files.get("csv_file"))
    if parse_err:
        flash(parse_err, "error")
        return redirect(url_for("admin.members_list"))

    # Auto-detect common Google Form / Excel column names cleanly
    col_name = match_spreadsheet_col(headers, ("full name", "student name", "name"))
    col_college_email = match_spreadsheet_col(headers, ("college email address", "college email", "institutional email", "official email", "email address", "email"))
    col_personal_email = match_spreadsheet_col(headers, ("personal email address", "personal email", "gmail", "alternate email"))
    col_branch = match_spreadsheet_col(headers, ("branch", "department", "stream"))
    col_year = match_spreadsheet_col(headers, ("current academic year", "academic year", "year of study", "year", "semester"))
    col_sid = match_spreadsheet_col(headers, ("student id", "enrollment number", "enrollment no", "enrollment", "roll number", "roll no", "roll"))
    col_phone = match_spreadsheet_col(headers, ("contact number", "phone number", "mobile number", "whatsapp", "phone", "contact", "mobile"))

    if not col_name or not col_college_email:
        flash(
            "File must contain at least a Name column and an Email column. "
            f"Detected headers: {', '.join(headers[:8])}",
            "error",
        )
        return redirect(url_for("admin.members_list"))

    added = 0
    skipped = 0
    errors: list[str] = []
    conn = get_db()

    # Maintain an outer transaction on both SQLite & PostgreSQL; use per-row SAVEPOINT
    # so a duplicate/constraint error never leaves PostgreSQL in an aborted transaction state.
    try:
        for idx, row in enumerate(rows, start=2):
            full_name = " ".join((row.get(col_name) or "").strip().split())[:120]
            email = normalize_email(row.get(col_college_email) or "")[:180]
            personal_email = normalize_email(row.get(col_personal_email) or "")[:180] if col_personal_email else ""
            if personal_email == email:
                personal_email = ""
            branch = (row.get(col_branch) or "").strip()[:100] if col_branch else "Other"
            if not branch:
                branch = "Other"
            year_of_study = (row.get(col_year) or "").strip()[:20] if col_year else "1st Year"
            if not year_of_study:
                year_of_study = "1st Year"
            raw_sid = (row.get(col_sid) or "").strip()[:40] if col_sid else ""
            student_id = normalize_student_id(raw_sid) or None
            phone = (row.get(col_phone) or "").strip()[:25] if col_phone else ""

            if not full_name and not email:
                continue  # skip blank trailing rows
            if len(full_name) < 2 or not is_valid_email(email):
                if personal_email and is_valid_email(personal_email):
                    email = personal_email
                    personal_email = ""
                else:
                    errors.append(f"Row {idx}: invalid name or email")
                    continue

            if student_id:
                existing = conn.execute(
                    """
                    SELECT id FROM members
                    WHERE LOWER(TRIM(email)) = ?
                       OR (student_id IS NOT NULL AND UPPER(REPLACE(TRIM(student_id), ' ', '')) = ?)
                    LIMIT 1
                    """,
                    (email, student_id),
                ).fetchone()
            else:
                existing = conn.execute(
                    "SELECT id FROM members WHERE LOWER(TRIM(email)) = ? LIMIT 1",
                    (email,),
                ).fetchone()
            if existing:
                skipped += 1
                continue

            conn.execute("SAVEPOINT sp_member_import")
            try:
                code = generate_member_code(conn, member_type)
                conn.execute(
                    """
                    INSERT INTO members
                        (member_code, full_name, email, personal_email, phone, student_id,
                         branch, year_of_study, member_type, status, approved_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', datetime('now'))
                    """,
                    (code, full_name, email, personal_email, phone, student_id, branch, year_of_study, member_type),
                )
                conn.execute("RELEASE SAVEPOINT sp_member_import")
                added += 1
            except DB_INTEGRITY_ERRORS:
                conn.execute("ROLLBACK TO SAVEPOINT sp_member_import")
                conn.execute("RELEASE SAVEPOINT sp_member_import")
                skipped += 1

        conn.commit()
    except Exception:
        conn.rollback()
        from flask import current_app
        current_app.logger.exception("Members CSV/Excel import failed")
        flash("Import failed due to a database or file error. No partial records were saved — please check the file and try again.", "error")
        return redirect(url_for("admin.members_list"))
    log_activity("members_imported", "members", f"Imported {added} {member_type} member(s) from spreadsheet ({skipped} duplicates skipped, {len(errors)} invalid).")
    msg = f"Import complete: {added} added, {skipped} duplicate(s) skipped."
    if errors:
        msg += f" {len(errors)} row(s) skipped due to missing/invalid email."
    flash(msg, "success" if added > 0 else "info")
    return redirect(url_for("admin.members_list"))


@admin_bp.route("/members/<int:member_id>/delete", methods=("POST",))
@permission_required("manage_members")
def members_delete(member_id: int):
    row = query_one("SELECT full_name, member_code FROM members WHERE id = ? AND is_deleted = 0", (member_id,))
    if not row:
        flash("Member not found or already in Trash.", "info")
        return redirect(url_for("admin.members_list"))
    execute_db(
        "UPDATE members SET is_deleted = 1, deleted_at = datetime('now'), updated_at = datetime('now') WHERE id = ?",
        (member_id,),
    )
    label = row["member_code"] or f"#{member_id}"
    log_activity("member_trashed", "members", f"Moved member {label} ({row['full_name']}) to Trash.")
    flash(f"Moved {row['full_name']} ({label}) to Trash. You can restore anytime from Trash.", "info")
    return redirect(url_for("admin.members_list"))


@admin_bp.route("/members/bulk-delete", methods=("POST",))
@permission_required("manage_members")
def members_bulk_delete():
    return_to = clean_form_text(request.form, "return_to", 20)
    dest = url_for("admin.certificate_bulk", category="founding_member") if return_to == "bulk" else url_for("admin.members_list")
    ids = [int(x) for x in request.form.getlist("member_ids") if x.isdigit()]
    if not ids:
        flash("Select at least one member to move to Trash.", "info")
        return redirect(dest)

    placeholders = ",".join("?" for _ in ids)
    conn = get_db()
    cur = conn.execute(
        f"UPDATE members SET is_deleted = 1, deleted_at = datetime('now'), updated_at = datetime('now') WHERE is_deleted = 0 AND id IN ({placeholders})",
        tuple(ids),
    )
    trashed_count = cur.rowcount
    conn.commit()
    log_activity("members_bulk_trashed", "members", f"Moved {trashed_count} selected member record(s) to Trash.")
    flash(f"Moved {trashed_count} selected member(s) to Trash.", "info")
    return redirect(dest)


@admin_bp.route("/members/delete-all", methods=("POST",))
@permission_required("manage_members")
def members_delete_all():
    member_type = clean_form_text(request.form, "member_type", 20)
    conn = get_db()
    if member_type in ("founding", "community"):
        cur = conn.execute(
            "UPDATE members SET is_deleted = 1, deleted_at = datetime('now'), updated_at = datetime('now') WHERE is_deleted = 0 AND member_type = ?",
            (member_type,),
        )
        scope = f"{member_type} member(s)"
    else:
        cur = conn.execute(
            "UPDATE members SET is_deleted = 1, deleted_at = datetime('now'), updated_at = datetime('now') WHERE is_deleted = 0"
        )
        scope = "member(s)"
    trashed_count = cur.rowcount
    conn.commit()
    log_activity("members_all_trashed", "members", f"Moved all {trashed_count} {scope} to Trash.")
    flash(f"Moved {trashed_count} {scope} to Trash. You can restore them anytime from the Trash container.", "info")
    return redirect(url_for("admin.members_list"))


@admin_bp.route("/members/<int:member_id>/restore", methods=("POST",))
@permission_required("manage_members")
def members_restore(member_id: int):
    row = query_one("SELECT full_name, member_code FROM members WHERE id = ? AND is_deleted = 1", (member_id,))
    if not row:
        flash("Member not found in Trash.", "info")
        return redirect(url_for("admin.members_list") + "#trashContainer")
    execute_db(
        "UPDATE members SET is_deleted = 0, deleted_at = NULL, updated_at = datetime('now') WHERE id = ?",
        (member_id,),
    )
    label = row["member_code"] or f"#{member_id}"
    log_activity("member_restored", "members", f"Restored member {label} ({row['full_name']}) from Trash.")
    flash(f"Restored {row['full_name']} ({label}) from Trash.", "success")
    return redirect(url_for("admin.members_list"))


@admin_bp.route("/members/trash/restore-all", methods=("POST",))
@permission_required("manage_members")
def members_restore_all():
    conn = get_db()
    cur = conn.execute(
        "UPDATE members SET is_deleted = 0, deleted_at = NULL, updated_at = datetime('now') WHERE is_deleted = 1"
    )
    restored = cur.rowcount
    conn.commit()
    log_activity("members_trash_restored_all", "members", f"Restored all {restored} member(s) from Trash.")
    flash(f"Restored {restored} member(s) from Trash.", "success")
    return redirect(url_for("admin.members_list"))


@admin_bp.route("/members/<int:member_id>/permanent-delete", methods=("POST",))
@permission_required("manage_members")
def members_permanent_delete(member_id: int):
    row = query_one("SELECT full_name, member_code FROM members WHERE id = ? AND is_deleted = 1", (member_id,))
    if not row:
        flash("Only members in Trash can be permanently deleted.", "error")
        return redirect(url_for("admin.members_list") + "#trashContainer")
    execute_db("DELETE FROM members WHERE id = ? AND is_deleted = 1", (member_id,))
    label = row["member_code"] or f"#{member_id}"
    log_activity("member_permanently_deleted", "members", f"Permanently deleted member {label} ({row['full_name']}) from Trash.")
    flash(f"Permanently deleted {row['full_name']} ({label}).", "info")
    return redirect(url_for("admin.members_list") + "#trashContainer")


@admin_bp.route("/members/trash/empty", methods=("POST",))
@permission_required("manage_members")
def members_empty_trash():
    conn = get_db()
    cur = conn.execute("DELETE FROM members WHERE is_deleted = 1")
    removed = cur.rowcount
    conn.commit()
    log_activity("members_trash_emptied", "members", f"Permanently emptied Trash ({removed} member(s) removed).")
    flash(f"Trash emptied permanently ({removed} member(s) removed).", "info")
    return redirect(url_for("admin.members_list"))


# ---------- Founding Member Applications ----------
def _find_duplicate_hints(app_row) -> list[str]:
    """Identify potentially matching existing member or application records for reviewers."""
    hints: list[str] = []
    email = normalize_email(app_row["email"])
    pemail = normalize_email(app_row["personal_email"])
    sid = normalize_student_id(app_row["student_id"])

    if app_row["member_id"]:
        return hints

    matches = query_all(
        """
        SELECT id, member_code, full_name, member_type, email, student_id
        FROM members
        WHERE LOWER(TRIM(email)) = ?
           OR (? != '' AND LOWER(TRIM(personal_email)) = ?)
           OR (? != '' AND student_id IS NOT NULL AND UPPER(REPLACE(TRIM(student_id), ' ', '')) = ?)
        """,
        (email, pemail, pemail, sid, sid),
    )
    for m in matches:
        hints.append(f"Matches member {m['member_code'] or m['id']} ({m['full_name']}, {m['member_type']})")

    other_apps = query_all(
        """
        SELECT id, application_code, full_name, status
        FROM founding_member_applications
        WHERE id != ?
          AND (
              LOWER(TRIM(email)) = ?
              OR (? != '' AND LOWER(TRIM(personal_email)) = ?)
              OR (? != '' AND UPPER(REPLACE(TRIM(student_id), ' ', '')) = ?)
          )
        """,
        (app_row["id"], email, pemail, pemail, sid, sid),
    )
    for oa in other_apps:
        ref = oa["application_code"] or f"#{oa['id']}"
        hints.append(f"Similar application {ref} ({oa['status']})")
    return hints


@admin_bp.route("/applications")
@permission_required("manage_applications")
def applications_list():
    q = clean_form_text(request.args, "q", 120)
    status = clean_form_text(request.args, "status", 20).lower()
    branch = clean_form_text(request.args, "branch", 100)
    sort = clean_form_text(request.args, "sort", 20).lower() or "newest"
    page_raw = clean_form_text(request.args, "page", 10)
    page = max(1, int(page_raw)) if page_raw.isdigit() else 1

    where_sql = " WHERE 1=1"
    params: list = []
    if status in ("pending", "approved", "rejected"):
        where_sql += " AND a.status = ?"
        params.append(status)
    if branch:
        where_sql += " AND a.branch = ?"
        params.append(branch)
    if q:
        like = f"%{q}%"
        where_sql += """ AND (
            a.full_name LIKE ? OR a.email LIKE ? OR a.personal_email LIKE ?
            OR a.student_id LIKE ? OR a.application_code LIKE ? OR a.college_name LIKE ?
        )"""
        params.extend([like, like, like, like, like, like])

    total_filtered = query_one(
        f"SELECT COUNT(*) AS c FROM founding_member_applications a{where_sql}",
        tuple(params),
    )["c"]
    total_pages = max(1, math.ceil(total_filtered / APPS_PER_PAGE))
    page = min(page, total_pages)
    offset = (page - 1) * APPS_PER_PAGE

    order_sql = {
        "oldest": "a.created_at ASC, a.id ASC",
        "pending_first": "CASE a.status WHEN 'pending' THEN 0 WHEN 'approved' THEN 1 ELSE 2 END, a.created_at DESC",
    }.get(sort, "a.created_at DESC, a.id DESC")

    raw_apps = query_all(
        f"""
        SELECT a.*, m.member_code, m.member_type, m.status AS member_status,
               (SELECT c.id FROM certificates c
                WHERE c.member_id = a.member_id AND c.certificate_type = 'founding_member' AND c.status = 'issued'
                ORDER BY c.id DESC LIMIT 1) AS fm_cert_id,
               (SELECT c.certificate_id FROM certificates c
                WHERE c.member_id = a.member_id AND c.certificate_type = 'founding_member' AND c.status = 'issued'
                ORDER BY c.id DESC LIMIT 1) AS fm_cert_code
        FROM founding_member_applications a
        LEFT JOIN members m ON m.id = a.member_id
        {where_sql}
        ORDER BY {order_sql}
        LIMIT ? OFFSET ?
        """,
        tuple(params + [APPS_PER_PAGE, offset]),
    )

    applications = []
    for row in raw_apps:
        item = dict(row)
        item["duplicate_hints"] = _find_duplicate_hints(row)
        applications.append(item)

    counts = {
        "all": query_one("SELECT COUNT(*) AS c FROM founding_member_applications")["c"],
        "pending": query_one("SELECT COUNT(*) AS c FROM founding_member_applications WHERE status = 'pending'")["c"],
        "approved": query_one("SELECT COUNT(*) AS c FROM founding_member_applications WHERE status = 'approved'")["c"],
        "rejected": query_one("SELECT COUNT(*) AS c FROM founding_member_applications WHERE status = 'rejected'")["c"],
    }
    site_cfg = get_site_settings()
    return render_template(
        "admin/applications.html",
        applications=applications,
        counts=counts,
        branches=BRANCH_CHOICES,
        q=q,
        status=status,
        branch=branch,
        sort=sort,
        page=page,
        total_pages=total_pages,
        total_filtered=total_filtered,
        founding_member_form_url=site_cfg.get("founding_member_form_url", ""),
        applications_open=site_cfg.get("applications_open", "1") == "1",
    )


@admin_bp.route("/applications/form-url", methods=("POST",))
@permission_required("manage_applications")
def applications_save_form_url():
    """Toggle the public Founding Member application form open/closed."""
    apps_open = "1" if request.form.get("applications_open") == "1" else "0"
    upsert_settings({"applications_open": apps_open})
    state = "OPEN" if apps_open == "1" else "CLOSED"
    log_activity(
        "founding_form_updated",
        "applications",
        f"Founding Member application form set to {state}.",
    )
    flash(f"Founding Member applications are now {state}.", "success")
    return redirect(url_for("admin.applications_list"))


@admin_bp.route("/applications/<int:app_id>/decide", methods=("POST",))
@permission_required("manage_applications")
def applications_decide(app_id: int):
    decision = clean_form_text(request.form, "decision", 20).lower()
    notes = clean_form_text(request.form, "review_notes", 500)
    if decision not in ("approved", "rejected"):
        flash("Invalid decision requested.", "error")
        return redirect(url_for("admin.applications_list"))

    app_row = query_one("SELECT * FROM founding_member_applications WHERE id = ?", (app_id,))
    if not app_row:
        flash("Application not found.", "error")
        return redirect(url_for("admin.applications_list"))

    app_ref = app_row["application_code"] or f"#{app_id}"
    if app_row["status"] == decision:
        flash(f"Application {app_ref} is already {decision.title()} (no duplicate action taken).", "info")
        return redirect(url_for("admin.applications_list"))

    reviewer = g.current_admin["username"]
    conn = get_db()
    created_member_code = None
    member_id = app_row["member_id"]

    try:
        conn.execute("BEGIN IMMEDIATE")

        if decision == "approved":
            norm_email = normalize_email(app_row["email"])
            norm_pemail = normalize_email(app_row["personal_email"])
            norm_sid = normalize_student_id(app_row["student_id"])

            existing_member = conn.execute(
                """
                SELECT id, member_code, member_type FROM members
                WHERE LOWER(TRIM(email)) = ?
                   OR (? != '' AND LOWER(TRIM(personal_email)) = ?)
                   OR (? != '' AND student_id IS NOT NULL AND UPPER(REPLACE(TRIM(student_id), ' ', '')) = ?)
                LIMIT 1
                """,
                (norm_email, norm_pemail, norm_pemail, norm_sid, norm_sid),
            ).fetchone()

            if existing_member:
                member_id = existing_member["id"]
                member_code = existing_member["member_code"]
                if not member_code:
                    member_code = generate_member_code(conn, "founding")
                conn.execute(
                    """
                    UPDATE members
                    SET member_type = 'founding',
                        status = 'active',
                        member_code = ?,
                        personal_email = CASE WHEN personal_email = '' THEN ? ELSE personal_email END,
                        application_id = COALESCE(application_id, ?),
                        approved_at = COALESCE(approved_at, datetime('now')),
                        updated_at = datetime('now')
                    WHERE id = ?
                    """,
                    (member_code, norm_pemail, app_id, member_id),
                )
            else:
                member_code = generate_member_code(conn, "founding")
                cur = conn.execute(
                    """
                    INSERT INTO members
                        (member_code, full_name, email, personal_email, phone, student_id, college_name, branch,
                         year_of_study, member_type, status, linkedin_url, github_url,
                         application_id, approved_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'founding', 'active', ?, ?, ?, datetime('now'))
                    """,
                    (
                        member_code,
                        app_row["full_name"],
                        norm_email,
                        norm_pemail,
                        app_row["phone"],
                        norm_sid or None,
                        app_row["college_name"] or "",
                        app_row["branch"],
                        app_row["year_of_study"],
                        app_row["linkedin_url"],
                        app_row["github_url"],
                        app_id,
                    ),
                )
                member_id = cur.lastrowid
                created_member_code = member_code

        conn.execute(
            """
            UPDATE founding_member_applications
            SET status = ?, review_notes = ?, reviewed_by = ?, reviewed_at = datetime('now'),
                member_id = ?, updated_at = datetime('now')
            WHERE id = ?
            """,
            (decision, notes, reviewer, member_id, app_id),
        )
        conn.commit()
    except DB_INTEGRITY_ERRORS:
        conn.rollback()
        flash("Database constraint conflict detected while saving this decision. Transaction rolled back.", "error")
        return redirect(url_for("admin.applications_list"))

    if created_member_code:
        log_activity(
            "member_created",
            "members",
            f"Created Founding Member {created_member_code} ({app_row['full_name']}) from application {app_ref}.",
        )
    log_activity(
        f"application_{decision}",
        "applications",
        f"{decision.title()} application {app_ref} ({app_row['full_name']}).",
    )

    msg = f"Application {app_ref} ({app_row['full_name']}) marked as {decision.title()}."
    if created_member_code:
        msg += f" Assigned Member ID: {created_member_code}."
    flash(msg, "success")
    return redirect(url_for("admin.applications_list"))
