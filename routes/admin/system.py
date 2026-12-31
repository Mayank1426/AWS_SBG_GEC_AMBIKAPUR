"""Super Admin system routes: Admin Management and SQLite Backup & Restore."""

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from flask import Response, current_app, flash, g, redirect, render_template, request, send_from_directory, url_for
from werkzeug.utils import secure_filename

from db import DB_INTEGRITY_ERRORS, execute_db, is_postgres, query_all, query_one
from routes.admin import admin_bp
from routes.admin.common import log_activity
from routes.helpers import clean_form_text, is_valid_email
from security import USERNAME_RE, hash_password, permission_required, validate_password_strength

VALID_ROLES = ("super_admin", "admin", "editor")


def _active_super_admin_count() -> int:
    return query_one("SELECT COUNT(*) AS c FROM admins WHERE role = 'super_admin' AND is_active = 1")["c"]


# ---------- Admin Management (Super Admin Only) ----------
@admin_bp.route("/admins")
@permission_required("manage_admins")
def admins_list():
    admins = query_all(
        "SELECT id, username, email, full_name, role, is_active, created_at, updated_at, last_login FROM admins ORDER BY id ASC"
    )
    return render_template("admin/admins.html", admins=admins)


@admin_bp.route("/admins/create", methods=("POST",))
@permission_required("manage_admins")
def admins_create():
    username = clean_form_text(request.form, "username", 40)
    email = clean_form_text(request.form, "email", 180).lower()
    full_name = clean_form_text(request.form, "full_name", 120)
    role = clean_form_text(request.form, "role", 20)
    password = request.form.get("password") or ""

    if not USERNAME_RE.match(username):
        flash("Username must be 3-40 characters (letters, numbers, ., _, -).", "error")
        return redirect(url_for("admin.admins_list"))
    if not is_valid_email(email) or len(full_name) < 2 or role not in VALID_ROLES:
        flash("Please provide a valid full name, email, and role.", "error")
        return redirect(url_for("admin.admins_list"))
    pw_err = validate_password_strength(password)
    if pw_err:
        flash(pw_err, "error")
        return redirect(url_for("admin.admins_list"))

    if query_one("SELECT id FROM admins WHERE LOWER(username)=LOWER(?) OR LOWER(email)=LOWER(?)", (username, email)):
        flash("An admin with that username or email already exists.", "error")
        return redirect(url_for("admin.admins_list"))

    new_id = execute_db(
        "INSERT INTO admins (username, email, password_hash, full_name, role, is_active) VALUES (?, ?, ?, ?, ?, 1)",
        (username, email, hash_password(password), full_name, role),
    )
    log_activity("admin_created", "admins", f"Created admin account '{username}' (#{new_id}, role={role}).")
    flash(f"Admin account '{username}' created.", "success")
    return redirect(url_for("admin.admins_list"))


@admin_bp.route("/admins/<int:admin_id>/update", methods=("POST",))
@permission_required("manage_admins")
def admins_update(admin_id: int):
    target = query_one("SELECT id, username, role, is_active FROM admins WHERE id = ?", (admin_id,))
    if not target:
        flash("Admin account not found.", "error")
        return redirect(url_for("admin.admins_list"))

    full_name = clean_form_text(request.form, "full_name", 120)
    email = clean_form_text(request.form, "email", 180).lower()
    role = clean_form_text(request.form, "role", 20)
    is_active = 1 if request.form.get("is_active") == "1" else 0

    if len(full_name) < 2 or not is_valid_email(email) or role not in VALID_ROLES:
        flash("Invalid admin details supplied.", "error")
        return redirect(url_for("admin.admins_list"))

    # Guard: never allow removing or deactivating the last active Super Admin.
    removing_last_super = (
        target["role"] == "super_admin"
        and target["is_active"] == 1
        and (role != "super_admin" or is_active == 0)
        and _active_super_admin_count() <= 1
    )
    if removing_last_super:
        flash("Cannot deactivate or demote the last active Super Admin.", "error")
        return redirect(url_for("admin.admins_list"))

    try:
        execute_db(
            "UPDATE admins SET full_name=?, email=?, role=?, is_active=?, updated_at=datetime('now') WHERE id=?",
            (full_name, email, role, is_active, admin_id),
        )
        log_activity("admin_updated", "admins", f"Updated admin '{target['username']}' (role={role}, active={is_active}).")
        flash(f"Updated admin '{target['username']}'.", "success")
    except DB_INTEGRITY_ERRORS:
        flash("Email is already assigned to another admin account.", "error")
    return redirect(url_for("admin.admins_list"))


@admin_bp.route("/admins/<int:admin_id>/reset-password", methods=("POST",))
@permission_required("manage_admins")
def admins_reset_password(admin_id: int):
    target = query_one("SELECT id, username FROM admins WHERE id = ?", (admin_id,))
    if not target:
        flash("Admin account not found.", "error")
        return redirect(url_for("admin.admins_list"))

    new_password = request.form.get("new_password") or ""
    pw_err = validate_password_strength(new_password)
    if pw_err:
        flash(pw_err, "error")
        return redirect(url_for("admin.admins_list"))

    execute_db(
        "UPDATE admins SET password_hash=?, updated_at=datetime('now') WHERE id=?",
        (hash_password(new_password), admin_id),
    )
    log_activity("admin_password_reset", "admins", f"Reset password for admin '{target['username']}'.")
    flash(f"Password reset securely for '{target['username']}'.", "success")
    return redirect(url_for("admin.admins_list"))


# ---------- Backup & Restore (Super Admin Only) ----------
def _validate_sqlite_backup(path: Path) -> tuple[bool, str]:
    """Verify file header, SQLite integrity_check, and core required tables."""
    if not path.is_file() or path.stat().st_size < 4096:
        return False, "File is missing or too small to be a valid SQLite backup."
    with path.open("rb") as fh:
        if fh.read(16) != b"SQLite format 3\x00":
            return False, "Invalid SQLite file signature."
    try:
        conn = sqlite3.connect(path)
        integrity = conn.execute("PRAGMA integrity_check;").fetchone()[0]
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        conn.close()
    except sqlite3.Error as exc:
        return False, f"SQLite validation failed: {exc}"

    if integrity != "ok":
        return False, f"SQLite integrity check failed ({integrity})."
    required = {"admins", "website_settings", "events", "members"}
    missing = required - tables
    if missing:
        return False, f"Backup is missing required tables: {', '.join(sorted(missing))}."
    return True, "ok"


def _create_backup_file(notes: str = "") -> str:
    backup_dir = Path(current_app.config["BACKUP_DIR"]).resolve()
    backup_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
    filename = f"sbg_backup_{ts}.db"
    dest_path = backup_dir / filename

    src_path = Path(current_app.config["DATABASE_PATH"]).resolve()
    src = sqlite3.connect(src_path, timeout=15.0)
    dst = sqlite3.connect(dest_path, timeout=15.0)
    try:
        try:
            src.execute("PRAGMA wal_checkpoint(TRUNCATE);")
        except sqlite3.Error:
            pass
        src.backup(dst)
    finally:
        dst.close()
        src.close()

    size_bytes = dest_path.stat().st_size
    actor_id = g.current_admin["id"] if g.get("current_admin") else None
    execute_db(
        "INSERT OR IGNORE INTO backup_history (filename, size_bytes, created_by, notes) VALUES (?, ?, ?, ?)",
        (filename, size_bytes, actor_id, notes[:240]),
    )
    return filename


@admin_bp.route("/backup")
@permission_required("manage_backups")
def backup_page():
    if is_postgres():
        return render_template("admin/backup.html", backups=[], is_pg=True)
    backup_dir = Path(current_app.config["BACKUP_DIR"]).resolve()
    rows = query_all(
        """
        SELECT b.*, a.username AS created_by_name
        FROM backup_history b
        LEFT JOIN admins a ON a.id = b.created_by
        ORDER BY b.id DESC
        """
    )
    backups = []
    for r in rows:
        item = dict(r)
        item["exists"] = (backup_dir / r["filename"]).is_file()
        backups.append(item)
    return render_template("admin/backup.html", backups=backups, is_pg=False)


@admin_bp.route("/backup/export-json")
@permission_required("manage_backups")
def backup_export_json():
    """Export all non-secret application tables as a downloadable JSON snapshot (works on PostgreSQL & SQLite)."""
    tables = (
        "website_settings", "members", "founding_member_applications", "events",
        "event_registrations", "announcements", "media", "resources", "team_members",
        "leaderboard", "certificate_templates", "certificates", "certificate_downloads",
        "contact_messages", "daily_visits", "activity_logs",
    )
    snapshot = {
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "database_backend": "postgresql" if is_postgres() else "sqlite",
        "tables": {},
    }
    for tbl in tables:
        rows = query_all(f"SELECT * FROM {tbl}")
        snapshot["tables"][tbl] = [dict(r) for r in rows]
    log_activity("backup_exported_json", "backup", "Exported full JSON snapshot of application data.")
    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    return Response(
        json.dumps(snapshot, indent=2, default=str),
        mimetype="application/json",
        headers={"Content-Disposition": f'attachment; filename="aws_sbg_export_{ts}.json"'},
    )


@admin_bp.route("/backup/create", methods=("POST",))
@permission_required("manage_backups")
def backup_create():
    if is_postgres():
        flash("Your database is managed permanently by Supabase PostgreSQL. Use 'Export JSON Snapshot' below for portable backups.", "info")
        return redirect(url_for("admin.backup_page"))
    notes = clean_form_text(request.form, "notes", 200) or "Manual backup"
    filename = _create_backup_file(notes)
    log_activity("backup_created", "backup", f"Created SQLite backup '{filename}'.")
    flash(f"Backup '{filename}' created successfully.", "success")
    return redirect(url_for("admin.backup_page"))


@admin_bp.route("/backup/download/<filename>")
@permission_required("manage_backups")
def backup_download(filename: str):
    safe_name = secure_filename(filename)
    backup_dir = Path(current_app.config["BACKUP_DIR"]).resolve()
    target = (backup_dir / safe_name).resolve()
    try:
        target.relative_to(backup_dir)
    except ValueError:
        flash("Invalid backup filename.", "error")
        return redirect(url_for("admin.backup_page"))
    if not target.is_file():
        flash("Backup file not found on disk.", "error")
        return redirect(url_for("admin.backup_page"))
    log_activity("backup_downloaded", "backup", f"Downloaded backup '{safe_name}'.")
    return send_from_directory(backup_dir, safe_name, as_attachment=True)


@admin_bp.route("/backup/restore", methods=("POST",))
@permission_required("manage_backups")
def backup_restore():
    if is_postgres():
        flash("SQLite .db restore is disabled while connected to Supabase PostgreSQL.", "info")
        return redirect(url_for("admin.backup_page"))
    filename = secure_filename(clean_form_text(request.form, "filename", 140))
    backup_dir = Path(current_app.config["BACKUP_DIR"]).resolve()
    source_path = (backup_dir / filename).resolve()
    try:
        source_path.relative_to(backup_dir)
    except ValueError:
        flash("Invalid backup path.", "error")
        return redirect(url_for("admin.backup_page"))

    valid, msg = _validate_sqlite_backup(source_path)
    if not valid:
        flash(f"Restore aborted: {msg}", "error")
        return redirect(url_for("admin.backup_page"))

    # Always create a safety backup BEFORE restoring!
    safety_name = _create_backup_file(f"Pre-restore safety backup before {filename}")

    # Close request connection, restore cleanly via SQLite backup API, reopen lazily.
    db_conn = g.pop("db", None)
    if db_conn is not None:
        db_conn.close()

    live_path = Path(current_app.config["DATABASE_PATH"]).resolve()
    src = sqlite3.connect(source_path)
    dst = sqlite3.connect(live_path)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()

    # Re-register disk backups (including the pre-restore safety copy) in backup_history.
    actor_id = g.current_admin["id"] if g.get("current_admin") else None
    for db_file in sorted(backup_dir.glob("*.db")):
        note = "Pre-restore safety copy" if db_file.name == safety_name else "Detected on disk"
        execute_db(
            "INSERT OR IGNORE INTO backup_history (filename, size_bytes, created_by, notes) VALUES (?, ?, ?, ?)",
            (db_file.name, db_file.stat().st_size, actor_id, note),
        )

    log_activity("backup_restored", "backup", f"Restored database from '{filename}' (safety copy: {safety_name}).")
    flash(f"Database restored from '{filename}'. Safety backup saved as '{safety_name}'.", "success")
    return redirect(url_for("admin.backup_page"))


@admin_bp.route("/backup/upload-restore", methods=("POST",))
@permission_required("manage_backups")
def backup_upload_restore():
    """Upload a local SQLite .db backup file, validate integrity, safety-backup current DB, and restore."""
    if is_postgres():
        flash("SQLite .db upload restore is disabled while connected to Supabase PostgreSQL.", "info")
        return redirect(url_for("admin.backup_page"))
    upload = request.files.get("backup_file")
    if not upload or not upload.filename:
        flash("Please select a .db SQLite backup file to upload.", "error")
        return redirect(url_for("admin.backup_page"))

    orig_name = secure_filename(upload.filename)
    if not orig_name.lower().endswith(".db"):
        flash("Only SQLite .db backup files are allowed.", "error")
        return redirect(url_for("admin.backup_page"))

    backup_dir = Path(current_app.config["BACKUP_DIR"]).resolve()
    backup_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
    saved_name = f"uploaded_{ts}_{orig_name}"
    if len(saved_name) > 120:
        saved_name = f"uploaded_{ts}.db"
    target = (backup_dir / saved_name).resolve()
    try:
        target.relative_to(backup_dir)
    except ValueError:
        flash("Invalid upload filename.", "error")
        return redirect(url_for("admin.backup_page"))

    upload.save(target)
    valid, msg = _validate_sqlite_backup(target)
    if not valid:
        target.unlink(missing_ok=True)
        flash(f"Upload rejected: {msg}", "error")
        return redirect(url_for("admin.backup_page"))

    safety_name = _create_backup_file(f"Pre-restore safety backup before upload {saved_name}")

    db_conn = g.pop("db", None)
    if db_conn is not None:
        db_conn.close()

    live_path = Path(current_app.config["DATABASE_PATH"]).resolve()
    src = sqlite3.connect(target, timeout=15.0)
    dst = sqlite3.connect(live_path, timeout=15.0)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()

    actor_id = g.current_admin["id"] if g.get("current_admin") else None
    for db_file in sorted(backup_dir.glob("*.db")):
        note = "Pre-restore safety copy" if db_file.name == safety_name else (
            "Uploaded backup" if db_file.name == saved_name else "Detected on disk"
        )
        execute_db(
            "INSERT OR IGNORE INTO backup_history (filename, size_bytes, created_by, notes) VALUES (?, ?, ?, ?)",
            (db_file.name, db_file.stat().st_size, actor_id, note),
        )

    log_activity("backup_restored", "backup", f"Uploaded and restored database from '{saved_name}' (safety copy: {safety_name}).")
    flash(f"Uploaded backup restored successfully! Safety backup saved as '{safety_name}'.", "success")
    return redirect(url_for("admin.backup_page"))
