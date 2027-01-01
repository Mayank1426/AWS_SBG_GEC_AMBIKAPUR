"""Admin Certificates routes: template management, coordinate configurator, preview, single & bulk PDF generation."""

import json
from datetime import date
from pathlib import Path

from flask import Response, current_app, flash, g, redirect, render_template, request, send_from_directory, url_for
from werkzeug.utils import secure_filename

from db import DB_INTEGRITY_ERRORS, execute_db, get_db, query_all, query_one
from services.storage import delete_object, fetch_bytes, is_supabase_path
from routes.admin import admin_bp
from routes.admin.common import (
    log_activity,
    match_spreadsheet_col,
    parse_spreadsheet_rows,
    safe_delete_upload,
    save_uploaded_file,
    slugify,
)
from routes.helpers import (
    clean_form_text,
    format_display_date,
    is_valid_email,
    normalize_email,
    normalize_static_path,
    normalize_student_id,
    static_asset_exists,
)
from security import permission_required
from services.certificate_generator import (
    CATEGORY_LABELS,
    FIELD_DEFINITIONS,
    SUPPORTED_CATEGORIES,
    SUPPORTED_FONTS,
    create_batch_zip,
    default_field_config,
    generate_certificate_id,
    get_image_dimensions,
    parse_field_config,
    render_certificate_pdf,
    save_generated_pdf,
)

VALID_CATEGORIES = {k for k, _ in SUPPORTED_CATEGORIES}
CHUNK_SIZE = 25


def _template_source(rel_path: str | None) -> Path | bytes | None:
    """Load a certificate template either from Supabase Storage (bytes) or local static/ (Path)."""
    if not rel_path or not static_asset_exists(rel_path):
        return None
    if is_supabase_path(rel_path):
        return fetch_bytes(rel_path)
    static_root = Path(current_app.config["STATIC_DIR"]).resolve()
    candidate = (static_root / normalize_static_path(rel_path)).resolve()
    try:
        candidate.relative_to(static_root)
    except ValueError:
        return None
    return candidate if candidate.is_file() else None


def _template_abs_path(rel_path: str | None) -> Path | bytes | None:
    return _template_source(rel_path)


def _get_template_config(tpl_row) -> tuple[int, int, dict]:
    abs_path = _template_abs_path(tpl_row["file_path"])
    w, h = tpl_row["width_px"] or 0, tpl_row["height_px"] or 0
    if (not w or not h) and abs_path:
        w, h = get_image_dimensions(abs_path)
    cfg = parse_field_config(tpl_row["field_config"], w or 2000, h or 1414, tpl_row["category"])
    return w or 2000, h or 1414, cfg


def _get_eligible_founding_members() -> list:
    return query_all(
        """
        SELECT id, member_code, full_name, email, branch, year_of_study, approved_at
        FROM members
        WHERE member_type = 'founding' AND status = 'active' AND is_deleted = 0
        ORDER BY full_name ASC
        """
    )


def _issue_single_certificate(
    tpl_row,
    recipient_name: str,
    recipient_email: str,
    category: str,
    issue_date_str: str,
    title: str = "",
    description: str = "",
    signature_text: str = "",
    member_row=None,
    event_id: int | None = None,
    allow_reissue: bool = False,
) -> tuple[dict | None, str | None]:
    """Generate and persist a single PDF certificate safely, enforcing uniqueness & eligibility."""
    if category == "founding_member":
        if not member_row or member_row["member_type"] != "founding" or member_row["status"] != "active":
            return None, "Only approved active Founding Members are eligible for Founding Member certificates."

    if not tpl_row["is_active"]:
        return None, f"Template '{tpl_row['name']}' is currently inactive."

    abs_tpl = _template_abs_path(tpl_row["file_path"])
    if not abs_tpl:
        return None, "Original template image file is missing on disk."

    conn = get_db()
    # Duplicate check is strictly scoped to the EXACT SAME category (and event_id when not founding_member).
    # Example: a student with a 'participation' cert for Event 1 can still receive:
    #   - a 'founding_member' cert,
    #   - a 'participation' cert for Event 2,
    #   - a 'volunteer' / 'speaker' / 'appreciation' cert, etc.
    existing_active = None
    if category == "founding_member":
        if member_row:
            existing_active = conn.execute(
                """
                SELECT id, certificate_id, pdf_path FROM certificates
                WHERE certificate_type = 'founding_member'
                  AND status = 'issued'
                  AND member_id = ?
                LIMIT 1
                """,
                (member_row["id"],),
            ).fetchone()
    elif recipient_email:
        existing_active = conn.execute(
            """
            SELECT id, certificate_id, pdf_path FROM certificates
            WHERE certificate_type = ?
              AND event_id IS ?
              AND status = 'issued'
              AND LOWER(TRIM(recipient_email)) = LOWER(TRIM(?))
            LIMIT 1
            """,
            (category, event_id, recipient_email),
        ).fetchone()
    elif member_row:
        existing_active = conn.execute(
            """
            SELECT id, certificate_id, pdf_path FROM certificates
            WHERE certificate_type = ?
              AND event_id IS ?
              AND status = 'issued'
              AND member_id = ?
            LIMIT 1
            """,
            (category, event_id, member_row["id"]),
        ).fetchone()
    elif recipient_name:
        existing_active = conn.execute(
            """
            SELECT id, certificate_id, pdf_path FROM certificates
            WHERE certificate_type = ?
              AND event_id IS ?
              AND status = 'issued'
              AND LOWER(TRIM(recipient_name)) = LOWER(TRIM(?))
            LIMIT 1
            """,
            (category, event_id, recipient_name),
        ).fetchone()

    if existing_active and not allow_reissue:
        scope_label = CATEGORY_LABELS.get(category, category)
        return None, f"Already issued in {scope_label} ({existing_active['certificate_id']}). Enable 'Reissue' to regenerate."

    w_px, h_px, cfg = _get_template_config(tpl_row)
    display_date = format_display_date(issue_date_str, "%d %b %Y")
    cert_title = title or CATEGORY_LABELS.get(category, "Certificate")
    member_code = member_row["member_code"] if member_row else ""

    if existing_active and allow_reissue:
        cert_code = existing_active["certificate_id"]
        is_reissue = True
    else:
        cert_code = generate_certificate_id(conn, issue_date_str[:4])
        is_reissue = False

    values = {
        "recipient_name": recipient_name,
        "certificate_id": cert_code,
        "member_code": member_code,
        "issue_date": display_date,
        "certificate_title": cert_title,
        "description": description,
        "signature_text": signature_text,
    }

    pdf_bytes = render_certificate_pdf(abs_tpl, cfg, values)
    rel_pdf = save_generated_pdf(pdf_bytes, cert_code, Path(current_app.config["GENERATED_CERT_DIR"]))
    actor = g.current_admin["username"] if g.get("current_admin") else "system"

    try:
        if is_reissue:
            execute_db(
                """
                UPDATE certificates
                SET recipient_name=?, recipient_email=?, title=?, issue_date=?,
                    template_id=?, template_key=?, pdf_path=?, member_code_ref=?,
                    created_by=?, updated_at=datetime('now')
                WHERE id=?
                """,
                (
                    recipient_name, recipient_email, cert_title, issue_date_str,
                    tpl_row["id"], tpl_row["template_key"], rel_pdf, member_code,
                    actor, existing_active["id"],
                ),
            )
            cert_db_id = existing_active["id"]
        else:
            cert_db_id = execute_db(
                """
                INSERT INTO certificates
                    (certificate_id, member_id, event_id, recipient_name, recipient_email,
                     certificate_type, title, issue_date, template_key, template_id,
                     member_code_ref, pdf_path, status, otp_required, created_by)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'issued', 1, ?)
                """,
                (
                    cert_code,
                    member_row["id"] if member_row else None,
                    event_id,
                    recipient_name,
                    recipient_email,
                    category,
                    cert_title,
                    issue_date_str,
                    tpl_row["template_key"],
                    tpl_row["id"],
                    member_code,
                    rel_pdf,
                    actor,
                ),
            )
    except DB_INTEGRITY_ERRORS:
        _safe_delete_generated_pdf(rel_pdf)
        return None, "Duplicate certificate constraint prevented issuance."

    return {
        "id": cert_db_id,
        "certificate_id": cert_code,
        "recipient_name": recipient_name,
        "pdf_path": rel_pdf,
        "reissued": is_reissue,
    }, None


# ---------- Overview & Record Management ----------
@admin_bp.route("/certificates")
@permission_required("manage_certificates")
def certificates_list():
    q = clean_form_text(request.args, "q", 120)
    category = clean_form_text(request.args, "category", 40)
    status = clean_form_text(request.args, "status", 30)
    sort = clean_form_text(request.args, "sort", 20) or "newest"

    sql = """
        SELECT c.*, e.title AS event_title, t.name AS template_name,
               t.field_config AS template_field_config, t.width_px AS tpl_w, t.height_px AS tpl_h,
               COALESCE(NULLIF(c.member_code_ref, ''), m.member_code, '') AS display_member_code
        FROM certificates c
        LEFT JOIN events e ON e.id = c.event_id
        LEFT JOIN certificate_templates t ON t.id = c.template_id
        LEFT JOIN members m ON m.id = c.member_id
        WHERE 1=1
    """
    params: list = []
    if q:
        like = f"%{q}%"
        sql += " AND (c.certificate_id LIKE ? OR c.recipient_name LIKE ? OR c.recipient_email LIKE ? OR c.member_code_ref LIKE ?)"
        params.extend([like, like, like, like])
    if category:
        sql += " AND c.certificate_type = ?"
        params.append(category)
    if status in ("pending_generation", "issued", "revoked"):
        sql += " AND c.status = ?"
        params.append(status)

    order_sql = "c.issue_date ASC, c.id ASC" if sort == "oldest" else "c.issue_date DESC, c.id DESC"
    sql += f" ORDER BY {order_sql}"

    raw_certs = query_all(sql, tuple(params))
    certificates = []
    for row in raw_certs:
        item = dict(row)
        w = row["tpl_w"] or 2000
        h = row["tpl_h"] or 1414
        parsed_cfg = parse_field_config(row["template_field_config"], w, h, row["certificate_type"])
        nc = parsed_cfg["recipient_name"]
        item["adj_x"] = nc["x"]
        item["adj_y"] = nc["y"]
        item["adj_size"] = nc["font_size"]
        item["adj_font"] = nc["font_family"]
        item["adj_color"] = nc["color"]
        item["adj_align"] = nc["align"]
        item["adj_max_width"] = nc["max_width"]
        certificates.append(item)

    raw_templates = query_all(
        """
        SELECT t.*,
               (SELECT COUNT(*) FROM certificates c WHERE c.template_id = t.id) AS usage_count
        FROM certificate_templates t
        ORDER BY t.is_active DESC, t.uploaded_at DESC, t.id DESC
        """
    )
    stats = {
        "total": query_one("SELECT COUNT(*) AS c FROM certificates")["c"],
        "issued": query_one("SELECT COUNT(*) AS c FROM certificates WHERE status = 'issued'")["c"],
        "templates": query_one("SELECT COUNT(*) AS c FROM certificate_templates WHERE is_active = 1")["c"],
        "revoked": query_one("SELECT COUNT(*) AS c FROM certificates WHERE status = 'revoked'")["c"],
        "downloads": query_one("SELECT COALESCE(SUM(download_count), 0) AS c FROM certificates")["c"],
    }
    download_logs = query_all(
        """
        SELECT certificate_id, recipient_name, certificate_type, downloaded_at
        FROM certificate_downloads
        ORDER BY id DESC
        LIMIT 200
        """
    )
    return render_template(
        "admin/certificates.html",
        certificates=certificates,
        templates=raw_templates,
        categories=SUPPORTED_CATEGORIES,
        category_labels=CATEGORY_LABELS,
        fonts=SUPPORTED_FONTS,
        stats=stats,
        download_logs=download_logs,
        q=q,
        category=category,
        status=status,
        sort=sort,
    )


def _safe_delete_generated_pdf(relative_path: str | None) -> bool:
    """Delete a generated PDF from Supabase Storage or local static/generated_certificates/."""
    if not relative_path:
        return False
    if is_supabase_path(relative_path):
        return delete_object(relative_path)
    cleaned = relative_path.strip().lstrip("/").replace("\\", "/")
    if cleaned.startswith("static/"):
        cleaned = cleaned[len("static/") :]
    if not cleaned.startswith("generated_certificates/"):
        return False
    static_root = Path(current_app.config["STATIC_DIR"]).resolve()
    gen_root = Path(current_app.config["GENERATED_CERT_DIR"]).resolve()
    try:
        target = (static_root / cleaned).resolve()
        target.relative_to(gen_root)
    except (OSError, ValueError):
        return False
    if target.is_file():
        target.unlink()
        return True
    return False


def _normalize_hex_color(raw: str | None, fallback: str = "#FFFFFF") -> str:
    """Accept '#RRGGBB' or 'RRGGBB' cleanly and return normalized '#rrggbb'."""
    val = (raw or "").strip()
    if val and not val.startswith("#") and len(val) == 6:
        val = "#" + val
    if len(val) == 7 and val[0] == "#" and all(ch in "0123456789abcdefABCDEF" for ch in val[1:]):
        return val.lower()
    return fallback


def _regenerate_matching_certificates(
    tpl_row,
    cfg: dict,
    scope: str = "category",
    exclude_cert_id: int | None = None,
) -> tuple[int, int]:
    """Regenerate issued PDF certificates using the updated template & field config.

    scope:
      - 'category': all issued certificates sharing tpl_row['category']
      - 'template': only issued certificates linked to tpl_row['id']
      - 'none': skip regeneration
    Returns (updated_count, failed_count).
    """
    if scope not in ("category", "template"):
        return 0, 0

    abs_tpl = _template_abs_path(tpl_row["file_path"])
    if not abs_tpl:
        return 0, 0

    sql = "SELECT * FROM certificates WHERE status = 'issued'"
    params: list = []
    if scope == "category":
        sql += " AND certificate_type = ?"
        params.append(tpl_row["category"])
    else:
        sql += " AND template_id = ?"
        params.append(tpl_row["id"])

    if exclude_cert_id is not None:
        sql += " AND id != ?"
        params.append(exclude_cert_id)

    rows = query_all(sql, tuple(params))
    if not rows:
        return 0, 0

    gen_dir = Path(current_app.config["GENERATED_CERT_DIR"])
    updated = 0
    failed = 0

    for cert in rows:
        try:
            values = {
                "recipient_name": cert["recipient_name"],
                "certificate_id": cert["certificate_id"],
                "member_code": cert["member_code_ref"] or "",
                "issue_date": format_display_date(cert["issue_date"], "%d %b %Y"),
                "certificate_title": cert["title"] or CATEGORY_LABELS.get(cert["certificate_type"], "Certificate"),
                "description": "",
                "signature_text": "",
            }
            pdf_bytes = render_certificate_pdf(abs_tpl, cfg, values)
            old_pdf = cert["pdf_path"]
            new_pdf = save_generated_pdf(pdf_bytes, cert["certificate_id"], gen_dir)
            execute_db(
                """
                UPDATE certificates
                SET pdf_path = ?, template_id = ?, template_key = ?, updated_at = datetime('now')
                WHERE id = ?
                """,
                (new_pdf, tpl_row["id"], tpl_row["template_key"], cert["id"]),
            )
            if old_pdf and old_pdf != new_pdf:
                _safe_delete_generated_pdf(old_pdf)
            updated += 1
        except Exception:
            failed += 1

    return updated, failed


@admin_bp.route("/certificates/<int:cert_id>/edit", methods=("POST",))
@permission_required("manage_certificates")
def certificates_edit(cert_id: int):
    cert = query_one("SELECT * FROM certificates WHERE id = ?", (cert_id,))
    if not cert:
        flash("Certificate record not found.", "error")
        return redirect(url_for("admin.certificates_list"))

    recipient_name = " ".join(clean_form_text(request.form, "recipient_name", 120).split())
    recipient_email = normalize_email(clean_form_text(request.form, "recipient_email", 180))
    title = clean_form_text(request.form, "title", 140)
    issue_date_str = clean_form_text(request.form, "issue_date", 20) or cert["issue_date"]
    regenerate = request.form.get("regenerate_pdf") == "1"

    if len(recipient_name) < 2:
        flash("Recipient name must be at least 2 characters.", "error")
        return redirect(url_for("admin.certificates_list"))

    new_pdf_path = cert["pdf_path"]
    if regenerate and cert["template_id"]:
        tpl = query_one("SELECT * FROM certificate_templates WHERE id = ?", (cert["template_id"],))
        abs_tpl = _template_abs_path(tpl["file_path"]) if tpl else None
        if tpl and abs_tpl:
            w_px, h_px, cfg = _get_template_config(tpl)
            # Apply optional per-certificate text adjustment overrides cleanly
            nc = dict(cfg["recipient_name"])
            for form_key, cfg_key in (("adj_x", "x"), ("adj_y", "y"), ("adj_max_width", "max_width")):
                raw = clean_form_text(request.form, form_key, 10)
                if raw:
                    try:
                        nc[cfg_key] = max(0, int(round(float(raw))))
                    except ValueError:
                        pass
            raw_size = clean_form_text(request.form, "adj_size", 10)
            if raw_size:
                try:
                    nc["font_size"] = max(6.0, min(96.0, float(raw_size)))
                except ValueError:
                    pass
            adj_font = clean_form_text(request.form, "adj_font", 40)
            if adj_font in SUPPORTED_FONTS:
                nc["font_family"] = adj_font
            raw_hex = clean_form_text(request.form, "adj_color_hex", 12)
            raw_picker = clean_form_text(request.form, "adj_color", 12)
            nc["color"] = _normalize_hex_color(raw_hex or raw_picker, nc["color"])
            adj_align = clean_form_text(request.form, "adj_align", 12).lower()
            if adj_align in ("left", "center", "right"):
                nc["align"] = adj_align

            cfg["recipient_name"] = parse_field_config(
                json.dumps({"recipient_name": nc}), w_px, h_px, tpl["category"]
            )["recipient_name"]

            bulk_updated = 0
            bulk_failed = 0
            save_to_tpl = request.form.get("save_to_template") == "1"
            if save_to_tpl:
                execute_db(
                    "UPDATE certificate_templates SET field_config = ?, updated_at = datetime('now') WHERE id = ?",
                    (json.dumps(cfg), tpl["id"]),
                )

            pdf_bytes = render_certificate_pdf(abs_tpl, cfg, {
                "recipient_name": recipient_name,
                "certificate_id": cert["certificate_id"],
                "member_code": cert["member_code_ref"] or "",
                "issue_date": format_display_date(issue_date_str, "%d %b %Y"),
                "certificate_title": title or CATEGORY_LABELS.get(cert["certificate_type"], "Certificate"),
                "description": "",
                "signature_text": "",
            })
            old_pdf = cert["pdf_path"]
            new_pdf_path = save_generated_pdf(pdf_bytes, cert["certificate_id"], Path(current_app.config["GENERATED_CERT_DIR"]))
            if old_pdf and old_pdf != new_pdf_path:
                _safe_delete_generated_pdf(old_pdf)

            if save_to_tpl:
                bulk_updated, bulk_failed = _regenerate_matching_certificates(
                    tpl, cfg, scope="category", exclude_cert_id=cert_id
                )

    execute_db(
        """
        UPDATE certificates
        SET recipient_name = ?, recipient_email = ?, title = ?, issue_date = ?, pdf_path = ?, updated_at = datetime('now')
        WHERE id = ?
        """,
        (recipient_name, recipient_email, title, issue_date_str, new_pdf_path, cert_id),
    )
    if regenerate and cert["template_id"] and request.form.get("save_to_template") == "1" and bulk_updated:
        log_activity(
            "certificates_bulk_regenerated",
            "certificates",
            f"Updated {bulk_updated} other issued '{cert['certificate_type']}' certificate(s) to match adjusted format.",
        )
        flash(
            f"Updated {cert['certificate_id']} AND regenerated {bulk_updated} other issued certificate(s) in this category!"
            + (f" ({bulk_failed} failed)" if bulk_failed else ""),
            "success",
        )
    else:
        log_activity("certificate_updated", "certificates", f"Updated certificate {cert['certificate_id']} ({recipient_name}, regenerated={regenerate}).")
        flash(f"Updated certificate {cert['certificate_id']} ({recipient_name}).", "success")
    return redirect(url_for("admin.certificates_list"))


@admin_bp.route("/certificates/<int:cert_id>/delete", methods=("POST",))
@permission_required("manage_certificates")
def certificates_delete(cert_id: int):
    cert = query_one("SELECT id, certificate_id, recipient_name, pdf_path FROM certificates WHERE id = ?", (cert_id,))
    if not cert:
        flash("Certificate record not found.", "error")
        return redirect(url_for("admin.certificates_list"))
    execute_db("DELETE FROM certificates WHERE id = ?", (cert_id,))
    _safe_delete_generated_pdf(cert["pdf_path"])
    log_activity("certificate_deleted", "certificates", f"Deleted certificate {cert['certificate_id']} ({cert['recipient_name']}).")
    flash(f"Deleted certificate {cert['certificate_id']}.", "info")
    return redirect(url_for("admin.certificates_list"))


@admin_bp.route("/certificates/bulk-delete", methods=("POST",))
@permission_required("manage_certificates")
def certificates_bulk_delete():
    ids = [int(x) for x in request.form.getlist("cert_ids") if x.isdigit()]
    if not ids:
        flash("Select at least one certificate to delete.", "info")
        return redirect(url_for("admin.certificates_list"))

    placeholders = ",".join("?" for _ in ids)
    rows = query_all(f"SELECT id, pdf_path FROM certificates WHERE id IN ({placeholders})", tuple(ids))
    conn = get_db()
    conn.execute(f"DELETE FROM certificates WHERE id IN ({placeholders})", tuple(ids))
    conn.commit()
    for r in rows:
        _safe_delete_generated_pdf(r["pdf_path"])
    log_activity("certificates_bulk_deleted", "certificates", f"Bulk deleted {len(rows)} certificate record(s).")
    flash(f"Deleted {len(rows)} selected certificate(s).", "info")
    return redirect(url_for("admin.certificates_list"))


@admin_bp.route("/certificates/<int:cert_id>/revoke", methods=("POST",))
@permission_required("manage_certificates")
def certificates_revoke(cert_id: int):
    cert = query_one("SELECT id, certificate_id, recipient_name, status FROM certificates WHERE id = ?", (cert_id,))
    if not cert:
        flash("Certificate record not found.", "error")
        return redirect(url_for("admin.certificates_list"))
    if cert["status"] == "revoked":
        flash(f"Certificate {cert['certificate_id']} is already revoked.", "info")
        return redirect(url_for("admin.certificates_list"))

    execute_db(
        "UPDATE certificates SET status = 'revoked', revoked_at = datetime('now'), updated_at = datetime('now') WHERE id = ?",
        (cert_id,),
    )
    log_activity("certificate_revoked", "certificates", f"Revoked certificate {cert['certificate_id']} ({cert['recipient_name']}).")
    flash(f"Certificate {cert['certificate_id']} has been revoked (record & PDF preserved).", "info")
    return redirect(url_for("admin.certificates_list"))


@admin_bp.route("/certificates/<int:cert_id>/view")
@permission_required("manage_certificates")
def certificates_view(cert_id: int):
    """View generated PDF inline in browser without forcing a download."""
    cert = query_one("SELECT * FROM certificates WHERE id = ?", (cert_id,))
    if not cert or not static_asset_exists(cert["pdf_path"]):
        flash("No generated PDF file exists yet for this certificate.", "info")
        return redirect(url_for("admin.certificates_list"))
    if is_supabase_path(cert["pdf_path"]):
        pdf_bytes = fetch_bytes(cert["pdf_path"])
        if not pdf_bytes:
            flash("Certificate PDF could not be retrieved from cloud storage.", "info")
            return redirect(url_for("admin.certificates_list"))
        return Response(
            pdf_bytes,
            mimetype="application/pdf",
            headers={"Content-Disposition": f'inline; filename="{cert["certificate_id"]}.pdf"'},
        )
    normalized = normalize_static_path(cert["pdf_path"])
    static_root = Path(current_app.config["STATIC_DIR"]).resolve()
    file_path = (static_root / normalized).resolve()
    try:
        file_path.relative_to(static_root)
    except ValueError:
        flash("Unsafe file path blocked.", "error")
        return redirect(url_for("admin.certificates_list"))
    return send_from_directory(
        file_path.parent,
        file_path.name,
        mimetype="application/pdf",
        as_attachment=False,
        download_name=f"{cert['certificate_id']}.pdf",
    )


@admin_bp.route("/certificates/<int:cert_id>/download")
@permission_required("manage_certificates")
def certificates_download(cert_id: int):
    cert = query_one("SELECT * FROM certificates WHERE id = ?", (cert_id,))
    if not cert or not static_asset_exists(cert["pdf_path"]):
        flash("No generated PDF file exists yet for this certificate.", "info")
        return redirect(url_for("admin.certificates_list"))
    safe_dl = f"{cert['certificate_id']}.pdf"
    if is_supabase_path(cert["pdf_path"]):
        pdf_bytes = fetch_bytes(cert["pdf_path"])
        if not pdf_bytes:
            flash("Certificate PDF could not be retrieved from cloud storage.", "info")
            return redirect(url_for("admin.certificates_list"))
        log_activity("certificate_downloaded", "certificates", f"Admin downloaded certificate {cert['certificate_id']}.")
        return Response(
            pdf_bytes,
            mimetype="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="{safe_dl}"'},
        )
    normalized = normalize_static_path(cert["pdf_path"])
    static_root = Path(current_app.config["STATIC_DIR"]).resolve()
    file_path = (static_root / normalized).resolve()
    try:
        file_path.relative_to(static_root)
    except ValueError:
        flash("Unsafe file path blocked.", "error")
        return redirect(url_for("admin.certificates_list"))

    log_activity("certificate_downloaded", "certificates", f"Admin downloaded certificate {cert['certificate_id']}.")
    return send_from_directory(file_path.parent, file_path.name, as_attachment=True, download_name=safe_dl)


# ---------- Template Management ----------
@admin_bp.route("/certificates/templates/upload", methods=("POST",))
@permission_required("manage_certificates")
def certificate_template_upload():
    name = clean_form_text(request.form, "name", 140)
    category = clean_form_text(request.form, "category", 40) or "founding_member"
    if category not in VALID_CATEGORIES:
        category = "other"
    description = clean_form_text(request.form, "description", 400)
    raw_key = clean_form_text(request.form, "template_key", 60) or name
    template_key = slugify(raw_key)

    if len(name) < 2:
        flash("Please enter a template name.", "error")
        return redirect(url_for("admin.certificates_list"))
    if query_one("SELECT id FROM certificate_templates WHERE template_key = ?", (template_key,)):
        flash(f"A template with key '{template_key}' already exists. Choose a unique key.", "error")
        return redirect(url_for("admin.certificates_list"))

    rel_path, err = save_uploaded_file(
        request.files.get("template_file"),
        "templates",
        current_app.config["ALLOWED_TEMPLATE_EXTENSIONS"],
        is_template=True,
    )
    if err:
        flash(err, "error")
        return redirect(url_for("admin.certificates_list"))

    abs_tpl = _template_abs_path(rel_path)
    if not abs_tpl:
        safe_delete_upload(rel_path)
        flash("Template uploaded, but image bytes could not be read back to detect dimensions. Check Supabase Storage bucket access.", "error")
        return redirect(url_for("admin.certificates_list"))
    w_px, h_px = get_image_dimensions(abs_tpl)
    init_cfg = default_field_config(w_px, h_px, category)

    tpl_id = execute_db(
        """
        INSERT INTO certificate_templates
            (template_key, name, category, file_path, description, is_active, width_px, height_px, field_config)
        VALUES (?, ?, ?, ?, ?, 1, ?, ?, ?)
        """,
        (template_key, name, category, rel_path, description, w_px, h_px, json.dumps(init_cfg)),
    )
    if category == "founding_member":
        current = query_one("SELECT setting_value FROM website_settings WHERE setting_key = 'certificate_template_path'")
        if not current or not current["setting_value"]:
            execute_db(
                "UPDATE website_settings SET setting_value = ?, updated_at = datetime('now') WHERE setting_key = 'certificate_template_path'",
                (rel_path,),
            )

    log_activity("template_uploaded", "certificates", f"Uploaded certificate template '{name}' ({w_px}x{h_px}px, {category}).")
    flash(f"Template '{name}' uploaded ({w_px}x{h_px}px). Configure field positions before issuing certificates.", "success")
    return redirect(url_for("admin.certificate_template_configure", tpl_id=tpl_id))


@admin_bp.route("/certificates/templates/<int:tpl_id>/edit", methods=("POST",))
@permission_required("manage_certificates")
def certificate_template_edit(tpl_id: int):
    tpl = query_one("SELECT * FROM certificate_templates WHERE id = ?", (tpl_id,))
    if not tpl:
        flash("Template not found.", "error")
        return redirect(url_for("admin.certificates_list"))
    name = clean_form_text(request.form, "name", 140)
    description = clean_form_text(request.form, "description", 400)
    category = clean_form_text(request.form, "category", 40) or tpl["category"]
    if category not in VALID_CATEGORIES:
        category = tpl["category"]
    if len(name) < 2:
        flash("Template name cannot be empty.", "error")
        return redirect(url_for("admin.certificates_list"))
    execute_db(
        "UPDATE certificate_templates SET name=?, description=?, category=?, updated_at=datetime('now') WHERE id=?",
        (name, description, category, tpl_id),
    )
    log_activity("template_updated", "certificates", f"Updated template metadata for '{name}' (#{tpl_id}).")
    flash(f"Updated template '{name}'.", "success")
    return redirect(url_for("admin.certificates_list"))


@admin_bp.route("/certificates/templates/<int:tpl_id>/toggle", methods=("POST",))
@permission_required("manage_certificates")
def certificate_template_toggle(tpl_id: int):
    tpl = query_one("SELECT id, name, is_active FROM certificate_templates WHERE id = ?", (tpl_id,))
    if not tpl:
        flash("Template not found.", "error")
        return redirect(url_for("admin.certificates_list"))
    new_state = 0 if tpl["is_active"] else 1
    execute_db("UPDATE certificate_templates SET is_active=?, updated_at=datetime('now') WHERE id=?", (new_state, tpl_id))
    verb = "activated" if new_state else "deactivated"
    log_activity(f"template_{verb}", "certificates", f"{verb.title()} template '{tpl['name']}' (#{tpl_id}).")
    flash(f"Template '{tpl['name']}' {verb}.", "success")
    return redirect(url_for("admin.certificates_list"))


@admin_bp.route("/certificates/templates/<int:tpl_id>/delete", methods=("POST",))
@permission_required("manage_certificates")
def certificate_template_delete(tpl_id: int):
    tpl = query_one("SELECT * FROM certificate_templates WHERE id = ?", (tpl_id,))
    if not tpl:
        flash("Template not found.", "error")
        return redirect(url_for("admin.certificates_list"))
    used_count = query_one("SELECT COUNT(*) AS c FROM certificates WHERE template_id = ?", (tpl_id,))["c"]
    if used_count > 0:
        flash(f"Cannot delete '{tpl['name']}' because {used_count} certificate(s) reference it. Deactivate it instead.", "error")
        return redirect(url_for("admin.certificates_list"))

    execute_db("DELETE FROM certificate_templates WHERE id = ?", (tpl_id,))
    execute_db(
        "UPDATE website_settings SET setting_value = '' WHERE setting_key = 'certificate_template_path' AND setting_value = ?",
        (tpl["file_path"],),
    )
    safe_delete_upload(tpl["file_path"])
    log_activity("template_deleted", "certificates", f"Deleted unused certificate template '{tpl['name']}'.")
    flash(f"Deleted template '{tpl['name']}'.", "info")
    return redirect(url_for("admin.certificates_list"))


# ---------- Interactive Field Position Configurator ----------
@admin_bp.route("/certificates/templates/<int:tpl_id>/configure", methods=("GET", "POST"))
@permission_required("manage_certificates")
def certificate_template_configure(tpl_id: int):
    tpl = query_one("SELECT * FROM certificate_templates WHERE id = ?", (tpl_id,))
    if not tpl:
        flash("Template not found.", "error")
        return redirect(url_for("admin.certificates_list"))

    w_px, h_px, cfg = _get_template_config(tpl)

    if request.method == "POST":
        updated: dict = {}
        for key, _label in FIELD_DEFINITIONS:
            raw_hex = clean_form_text(request.form, f"{key}_color_hex", 12)
            raw_picker = clean_form_text(request.form, f"{key}_color", 12)
            resolved_color = _normalize_hex_color(raw_hex or raw_picker, cfg[key]["color"])
            updated[key] = {
                "enabled": request.form.get(f"{key}_enabled") == "1",
                "x": request.form.get(f"{key}_x", cfg[key]["x"]),
                "y": request.form.get(f"{key}_y", cfg[key]["y"]),
                "max_width": request.form.get(f"{key}_max_width", cfg[key]["max_width"]),
                "font_family": request.form.get(f"{key}_font_family", cfg[key]["font_family"]),
                "font_size": request.form.get(f"{key}_font_size", cfg[key]["font_size"]),
                "color": resolved_color,
                "align": request.form.get(f"{key}_align", cfg[key]["align"]),
                "multiline": request.form.get(f"{key}_multiline") == "1",
                "mask_bg": _normalize_hex_color(request.form.get(f"{key}_mask_bg", ""), ""),
            }
        cleaned = parse_field_config(json.dumps(updated), w_px, h_px, tpl["category"])
        execute_db(
            "UPDATE certificate_templates SET width_px=?, height_px=?, field_config=?, updated_at=datetime('now') WHERE id=?",
            (w_px, h_px, json.dumps(cleaned), tpl_id),
        )

        apply_scope = clean_form_text(request.form, "apply_scope", 20).lower()
        if apply_scope not in ("category", "template", "none"):
            apply_scope = "category"

        regen_ok, regen_fail = _regenerate_matching_certificates(tpl, cleaned, scope=apply_scope)
        if regen_ok or regen_fail:
            log_activity(
                "certificates_bulk_regenerated",
                "certificates",
                f"Updated template '{tpl['name']}' and regenerated {regen_ok} issued certificate(s) (scope={apply_scope}, failed={regen_fail}).",
            )
            flash(
                f"Saved '{tpl['name']}' and updated {regen_ok} existing issued certificate(s) automatically!"
                + (f" ({regen_fail} failed)" if regen_fail else ""),
                "success",
            )
        else:
            log_activity("template_updated", "certificates", f"Saved field configuration for template '{tpl['name']}'.")
            flash(f"Field positions & colors saved for '{tpl['name']}'.", "success")
        return redirect(url_for("admin.certificate_template_configure", tpl_id=tpl_id))

    cat_issued_count = query_one(
        "SELECT COUNT(*) AS c FROM certificates WHERE certificate_type = ? AND status = 'issued'",
        (tpl["category"],),
    )["c"]
    tpl_issued_count = query_one(
        "SELECT COUNT(*) AS c FROM certificates WHERE template_id = ? AND status = 'issued'",
        (tpl_id,),
    )["c"]
    sample_values = {
        "recipient_name": "Sample Student Name",
        "certificate_id": f"AWS-SBG-GECA-{date.today().year}-000001",
        "member_code": f"SBG-FM-{date.today().year}-0001",
        "issue_date": format_display_date(date.today().isoformat(), "%d %b %Y"),
        "certificate_title": CATEGORY_LABELS.get(tpl["category"], "Certificate"),
        "description": "For active participation in AWS Student Builder Group – GEC Ambikapur.",
        "signature_text": "Authorized Signatory",
    }
    return render_template(
        "admin/certificate_configure.html",
        tpl=tpl,
        width_px=w_px,
        height_px=h_px,
        field_config=cfg,
        field_defs=FIELD_DEFINITIONS,
        fonts=SUPPORTED_FONTS,
        category_label=CATEGORY_LABELS.get(tpl["category"], tpl["category"]),
        cat_issued_count=cat_issued_count,
        tpl_issued_count=tpl_issued_count,
        sample_values=sample_values,
    )


@admin_bp.route("/certificates/templates/<int:tpl_id>/preview.pdf")
@permission_required("manage_certificates")
def certificate_template_preview_pdf(tpl_id: int):
    tpl = query_one("SELECT * FROM certificate_templates WHERE id = ?", (tpl_id,))
    if not tpl:
        flash("Template not found.", "error")
        return redirect(url_for("admin.certificates_list"))
    abs_tpl = _template_abs_path(tpl["file_path"])
    if not abs_tpl:
        flash("Template image file is missing on disk.", "error")
        return redirect(url_for("admin.certificate_template_configure", tpl_id=tpl_id))

    _w, _h, cfg = _get_template_config(tpl)
    sample_name = clean_form_text(request.args, "name", 120) or "Sample Student Name"
    values = {
        "recipient_name": sample_name,
        "certificate_id": clean_form_text(request.args, "cert_id", 60) or f"AWS-SBG-GECA-{date.today().year}-000001",
        "member_code": clean_form_text(request.args, "member_code", 40) or f"SBG-FM-{date.today().year}-0001",
        "issue_date": format_display_date(clean_form_text(request.args, "issue_date", 20) or date.today().isoformat(), "%d %b %Y"),
        "certificate_title": CATEGORY_LABELS.get(tpl["category"], "Certificate"),
        "description": clean_form_text(request.args, "description", 300) or "For active participation in AWS Student Builder Group – GEC Ambikapur.",
        "signature_text": clean_form_text(request.args, "signature_text", 120) or "Authorized Signatory",
    }
    pdf_bytes = render_certificate_pdf(abs_tpl, cfg, values)
    return Response(
        pdf_bytes,
        mimetype="application/pdf",
        headers={"Content-Disposition": "inline; filename=certificate_preview.pdf"},
    )


# ---------- Individual Certificate Generation ----------
@admin_bp.route("/certificates/generate", methods=("GET", "POST"))
@permission_required("manage_certificates")
def certificate_generate():
    templates = query_all("SELECT * FROM certificate_templates WHERE is_active = 1 ORDER BY id DESC")
    members = _get_eligible_founding_members()
    events = query_all("SELECT id, title, event_date FROM events ORDER BY event_date DESC")

    if request.method == "POST":
        tpl_raw = clean_form_text(request.form, "template_id", 20)
        category = clean_form_text(request.form, "category", 40) or "founding_member"
        if category not in VALID_CATEGORIES:
            category = "other"
        member_raw = clean_form_text(request.form, "member_id", 20)
        event_raw = clean_form_text(request.form, "event_id", 20)
        event_id = int(event_raw) if event_raw.isdigit() else None
        issue_date_str = clean_form_text(request.form, "issue_date", 20) or date.today().isoformat()
        title = clean_form_text(request.form, "title", 140)
        description = clean_form_text(request.form, "description", 400)
        signature_text = clean_form_text(request.form, "signature_text", 120)
        allow_reissue = request.form.get("allow_reissue") == "1"

        if not tpl_raw.isdigit():
            flash("Please select an active certificate template.", "error")
            return redirect(url_for("admin.certificate_generate"))
        tpl = query_one("SELECT * FROM certificate_templates WHERE id = ?", (int(tpl_raw),))
        if not tpl:
            flash("Selected template not found.", "error")
            return redirect(url_for("admin.certificate_generate"))

        member_row = None
        if member_raw.isdigit():
            member_row = query_one("SELECT * FROM members WHERE id = ?", (int(member_raw),))

        if category == "founding_member":
            if not member_row:
                flash("Please select an approved Founding Member.", "error")
                return redirect(url_for("admin.certificate_generate"))
            recipient_name = member_row["full_name"]
            recipient_email = member_row["email"]
        else:
            recipient_name = (
                member_row["full_name"]
                if member_row and not clean_form_text(request.form, "recipient_name", 120)
                else clean_form_text(request.form, "recipient_name", 120)
            )
            recipient_email = (
                member_row["email"]
                if member_row and not clean_form_text(request.form, "recipient_email", 180)
                else clean_form_text(request.form, "recipient_email", 180).lower()
            )
            if len(recipient_name) < 2:
                flash("Please enter or select a recipient name.", "error")
                return redirect(url_for("admin.certificate_generate"))

        result, err = _issue_single_certificate(
            tpl_row=tpl,
            recipient_name=recipient_name,
            recipient_email=recipient_email,
            category=category,
            issue_date_str=issue_date_str,
            title=title,
            description=description,
            signature_text=signature_text,
            member_row=member_row,
            event_id=event_id,
            allow_reissue=allow_reissue,
        )
        if err:
            flash(err, "error")
            return redirect(url_for("admin.certificate_generate"))

        action = "certificate_reissued" if result["reissued"] else "certificate_generated"
        log_activity(action, "certificates", f"{action.replace('_', ' ').title()} {result['certificate_id']} for {result['recipient_name']}.")
        flash(
            f"Certificate {result['certificate_id']} {'reissued' if result['reissued'] else 'generated'} for {result['recipient_name']}!",
            "success",
        )
        return redirect(url_for("admin.certificates_list"))

    selected_category = clean_form_text(request.args, "category", 40)
    if selected_category not in VALID_CATEGORIES:
        selected_category = "founding_member"
    member_raw = clean_form_text(request.args, "member_id", 20)
    selected_member_id = int(member_raw) if member_raw.isdigit() else None
    event_raw = clean_form_text(request.args, "event_id", 20)
    selected_event_id = int(event_raw) if event_raw.isdigit() else None

    return render_template(
        "admin/certificate_generate.html",
        templates=templates,
        members=members,
        events=events,
        categories=SUPPORTED_CATEGORIES,
        selected_category=selected_category,
        selected_member_id=selected_member_id,
        selected_event_id=selected_event_id,
        today=date.today().isoformat(),
    )


# ---------- Bulk Certificate Generation & ZIP Download ----------
@admin_bp.route("/certificates/bulk", methods=("GET", "POST"))
@permission_required("manage_certificates")
def certificate_bulk():
    templates = query_all("SELECT * FROM certificate_templates WHERE is_active = 1 ORDER BY id DESC")
    members = _get_eligible_founding_members()
    events = query_all(
        """
        SELECT e.id, e.title, e.event_date,
               (SELECT COUNT(*) FROM event_registrations r WHERE r.event_id = e.id AND r.status = 'attended') AS attended_count
        FROM events e
        ORDER BY e.event_date DESC
        """
    )

    selected_event_raw = clean_form_text(request.values, "event_id", 20)
    selected_event_id = int(selected_event_raw) if selected_event_raw.isdigit() else None
    selected_category = clean_form_text(request.values, "category", 40)
    if selected_category not in VALID_CATEGORIES:
        selected_category = "participation" if selected_event_id else "founding_member"

    event_attendees = []
    selected_event = None
    if selected_event_id:
        selected_event = query_one("SELECT id, title, event_date FROM events WHERE id = ?", (selected_event_id,))
        if selected_event:
            event_attendees = query_all(
                """
                SELECT id, full_name, email, student_id, branch, year_of_study
                FROM event_registrations
                WHERE event_id = ? AND status = 'attended'
                ORDER BY full_name ASC
                """,
                (selected_event_id,),
            )

    summary = None

    if request.method == "POST":
        tpl_raw = clean_form_text(request.form, "template_id", 20)
        category = selected_category
        issue_date_str = clean_form_text(request.form, "issue_date", 20) or date.today().isoformat()
        event_id = selected_event_id
        allow_reissue = request.form.get("allow_reissue") == "1"
        source_mode = clean_form_text(request.form, "source_mode", 20) or ("attendees" if (event_id and category != "founding_member") else "members")

        selected_member_ids = [int(x) for x in request.form.getlist("member_ids") if x.isdigit()]
        selected_reg_ids = [int(x) for x in request.form.getlist("registration_ids") if x.isdigit()]

        if not tpl_raw.isdigit():
            flash("Please select an active certificate template.", "error")
            return redirect(url_for("admin.certificate_bulk", event_id=event_id, category=category))

        target_ids = selected_reg_ids if source_mode == "attendees" else selected_member_ids
        if not target_ids:
            flash("Please select at least one eligible recipient.", "error")
            return redirect(url_for("admin.certificate_bulk", event_id=event_id, category=category))

        tpl = query_one("SELECT * FROM certificate_templates WHERE id = ?", (int(tpl_raw),))
        if not tpl:
            flash("Selected template not found.", "error")
            return redirect(url_for("admin.certificate_bulk", event_id=event_id, category=category))

        log_activity(
            "bulk_generation_started",
            "certificates",
            f"Started bulk generation for {len(target_ids)} {source_mode} using template '{tpl['name']}'.",
        )

        generated: list[dict] = []
        skipped: list[dict] = []
        failed: list[dict] = []
        zip_entries: list[tuple[str, Path | bytes]] = []
        static_root = Path(current_app.config["STATIC_DIR"]).resolve()
        ev_title_default = f"{selected_event['title']} — {CATEGORY_LABELS.get(category, 'Certificate')}" if selected_event else ""

        # Process in safe chunks without external job brokers.
        for start in range(0, len(target_ids), CHUNK_SIZE):
            chunk = target_ids[start : start + CHUNK_SIZE]
            for tid in chunk:
                if source_mode == "attendees":
                    reg_row = query_one(
                        "SELECT * FROM event_registrations WHERE id = ? AND event_id = ? AND status = 'attended'",
                        (tid, event_id),
                    )
                    if not reg_row:
                        failed.append({"name": f"Participant #{tid}", "reason": "Not marked as attended"})
                        continue
                    rec_name = reg_row["full_name"]
                    rec_email = reg_row["email"]
                    member_row = query_one(
                        "SELECT * FROM members WHERE LOWER(TRIM(email)) = LOWER(TRIM(?)) LIMIT 1",
                        (rec_email,),
                    )
                    res, err = _issue_single_certificate(
                        tpl_row=tpl,
                        recipient_name=rec_name,
                        recipient_email=rec_email,
                        category=category,
                        issue_date_str=issue_date_str,
                        title=ev_title_default,
                        member_row=member_row,
                        event_id=event_id,
                        allow_reissue=allow_reissue,
                    )
                else:
                    member_row = query_one("SELECT * FROM members WHERE id = ?", (tid,))
                    if not member_row:
                        failed.append({"name": f"Member #{tid}", "reason": "Record not found"})
                        continue
                    rec_name = member_row["full_name"]
                    res, err = _issue_single_certificate(
                        tpl_row=tpl,
                        recipient_name=rec_name,
                        recipient_email=member_row["email"],
                        category=category,
                        issue_date_str=issue_date_str,
                        member_row=member_row,
                        event_id=event_id,
                        allow_reissue=allow_reissue,
                    )

                if err:
                    if "Already issued" in err:
                        skipped.append({"name": rec_name, "reason": err})
                    else:
                        failed.append({"name": rec_name, "reason": err})
                else:
                    generated.append(res)
                    safe_name = secure_filename(f"{res['certificate_id']}_{rec_name}.pdf") or f"{res['certificate_id']}.pdf"
                    if is_supabase_path(res["pdf_path"]):
                        pdf_data = fetch_bytes(res["pdf_path"])
                        if pdf_data:
                            zip_entries.append((safe_name, pdf_data))
                    else:
                        abs_pdf = (static_root / res["pdf_path"]).resolve()
                        zip_entries.append((safe_name, abs_pdf))

        zip_filename = None
        if zip_entries:
            zip_filename = create_batch_zip(zip_entries, Path(current_app.config["CERT_TEMP_DIR"]))

        log_activity(
            "bulk_generation_completed",
            "certificates",
            f"Bulk batch completed: {len(generated)} generated, {len(skipped)} skipped, {len(failed)} failed.",
        )
        summary = {
            "generated": generated,
            "skipped": skipped,
            "failed": failed,
            "zip_filename": zip_filename,
        }
        flash(f"Batch finished: {len(generated)} generated, {len(skipped)} skipped, {len(failed)} failed.", "success" if generated else "info")

    return render_template(
        "admin/certificate_bulk.html",
        templates=templates,
        members=members,
        events=events,
        event_attendees=event_attendees,
        selected_event=selected_event,
        selected_event_id=selected_event_id,
        selected_category=selected_category,
        categories=SUPPORTED_CATEGORIES,
        today=date.today().isoformat(),
        summary=summary,
    )


@admin_bp.route("/certificates/batch/<filename>")
@permission_required("manage_certificates")
def certificate_batch_download(filename: str):
    safe_name = secure_filename(filename)
    temp_dir = Path(current_app.config["CERT_TEMP_DIR"]).resolve()
    target = (temp_dir / safe_name).resolve()
    try:
        target.relative_to(temp_dir)
    except ValueError:
        flash("Invalid batch file request.", "error")
        return redirect(url_for("admin.certificate_bulk"))
    if not target.is_file() or not safe_name.endswith(".zip"):
        flash("Batch ZIP file not found.", "error")
        return redirect(url_for("admin.certificate_bulk"))

    log_activity("bulk_zip_downloaded", "certificates", f"Downloaded certificate batch ZIP '{safe_name}'.")
    return send_from_directory(temp_dir, safe_name, as_attachment=True)


@admin_bp.route("/certificates/bulk-from-file", methods=("POST",))
@permission_required("manage_certificates")
def certificate_bulk_from_file():
    """One-step upload/paste: accept CSV, Excel (.xlsx), or pasted names (names only OK) and generate PDFs + ZIP."""
    tpl_raw = clean_form_text(request.form, "template_id", 20)
    category = clean_form_text(request.form, "category", 40) or "participation"
    if category not in VALID_CATEGORIES:
        category = "participation"
    issue_date_str = clean_form_text(request.form, "issue_date", 20) or date.today().isoformat()
    event_raw = clean_form_text(request.form, "event_id", 20)
    event_id = int(event_raw) if event_raw.isdigit() else None
    custom_title = clean_form_text(request.form, "title", 140)
    allow_reissue = request.form.get("allow_reissue") == "1"

    if not tpl_raw.isdigit():
        flash("Please select an active certificate template.", "error")
        return redirect(url_for("admin.certificate_bulk"))

    tpl = query_one("SELECT * FROM certificate_templates WHERE id = ?", (int(tpl_raw),))
    if not tpl or not tpl["is_active"]:
        flash("Selected template was not found or is inactive.", "error")
        return redirect(url_for("admin.certificate_bulk"))

    upload_file = request.files.get("attendee_file")
    names_text = (request.form.get("names_text") or "").strip()

    # Build a unified list of candidate dicts from either uploaded file or pasted names.
    candidates: list[dict[str, str]] = []
    if upload_file and upload_file.filename:
        headers, rows, parse_err = parse_spreadsheet_rows(upload_file)
        if parse_err:
            flash(parse_err, "error")
            return redirect(url_for("admin.certificate_bulk", event_id=event_id, category=category))

        col_name = match_spreadsheet_col(headers, ("full name", "student name", "participant name", "name"))
        col_email = match_spreadsheet_col(
            headers,
            ("college email address", "college email", "email address", "email", "personal email", "gmail"),
        )
        col_phone = match_spreadsheet_col(headers, ("contact number", "phone number", "mobile number", "whatsapp", "phone", "contact", "mobile"))
        col_sid = match_spreadsheet_col(headers, ("student id", "enrollment number", "enrollment no", "enrollment", "roll number", "roll no", "roll"))
        col_branch = match_spreadsheet_col(headers, ("branch", "department", "stream"))
        col_year = match_spreadsheet_col(headers, ("current academic year", "academic year", "year of study", "year", "semester"))

        # Smart fallback for headerless single-column lists of names (e.g. Excel/CSV with just names).
        if not col_name and len(headers) == 1:
            col_name = headers[0]
            first_val = " ".join(headers[0].split())[:120]
            if len(first_val) >= 2:
                candidates.append({
                    "name": first_val, "email": "", "phone": "", "sid": "", "branch": "Other", "year": "Other",
                })

        if not col_name:
            flash(
                "File must contain a Name column (or a single column of names). "
                f"Detected headers: {', '.join(headers[:8])}",
                "error",
            )
            return redirect(url_for("admin.certificate_bulk", event_id=event_id, category=category))

        for row in rows:
            candidates.append({
                "name": " ".join((row.get(col_name) or "").strip().split())[:120],
                "email": normalize_email(row.get(col_email) or "")[:180] if col_email else "",
                "phone": (row.get(col_phone) or "").strip()[:25] if col_phone else "",
                "sid": normalize_student_id(row.get(col_sid) or "")[:40] if col_sid else "",
                "branch": ((row.get(col_branch) or "").strip()[:100] if col_branch else "") or "Other",
                "year": ((row.get(col_year) or "").strip()[:20] if col_year else "") or "Other",
            })
    elif names_text:
        for line in names_text.splitlines():
            clean_name = " ".join(line.strip().split())[:120]
            if clean_name:
                candidates.append({
                    "name": clean_name, "email": "", "phone": "", "sid": "", "branch": "Other", "year": "Other",
                })
    else:
        flash("Please upload a CSV/Excel file OR paste at least one candidate name.", "error")
        return redirect(url_for("admin.certificate_bulk", event_id=event_id, category=category))

    selected_event = query_one("SELECT id, title, event_date FROM events WHERE id = ?", (event_id,)) if event_id else None
    ev_title_default = custom_title or (
        f"{selected_event['title']} — {CATEGORY_LABELS.get(category, 'Certificate')}"
        if selected_event
        else CATEGORY_LABELS.get(category, "Certificate")
    )

    log_activity(
        "bulk_generation_started",
        "certificates",
        f"Started name-list/spreadsheet certificate generation ({len(candidates)} row(s), template '{tpl['name']}').",
    )

    conn = get_db()
    generated: list[dict] = []
    skipped: list[dict] = []
    failed: list[dict] = []
    zip_entries: list[tuple[str, Path | bytes]] = []
    static_root = Path(current_app.config["STATIC_DIR"]).resolve()

    for idx, cand in enumerate(candidates, start=1):
        rec_name = cand["name"]
        rec_email = cand["email"]
        phone = cand["phone"]
        student_id = cand["sid"]
        branch = cand["branch"]
        year_of_study = cand["year"]

        if not rec_name and not rec_email:
            continue
        if len(rec_name) < 2:
            failed.append({"name": f"Row {idx}", "reason": "Missing or invalid student name"})
            continue

        # Save/mark attendee in event_registrations when an event is selected & email is valid.
        if selected_event and rec_email and is_valid_email(rec_email):
            existing_reg = conn.execute(
                "SELECT id, status FROM event_registrations WHERE event_id = ? AND LOWER(TRIM(email)) = ?",
                (selected_event["id"], rec_email),
            ).fetchone()
            if existing_reg:
                if existing_reg["status"] != "attended":
                    conn.execute(
                        "UPDATE event_registrations SET status = 'attended', full_name = ? WHERE id = ?",
                        (rec_name, existing_reg["id"]),
                    )
            else:
                conn.execute(
                    """
                    INSERT INTO event_registrations
                        (event_id, full_name, email, phone, student_id, branch, year_of_study, status)
                    VALUES (?, ?, ?, ?, ?, ?, ?, 'attended')
                    """,
                    (selected_event["id"], rec_name, rec_email, phone, student_id, branch, year_of_study),
                )
            conn.commit()

        # Look up matching member when email/name/student_id is present (keeps founding eligibility strict!)
        member_row = None
        if rec_email:
            member_row = query_one(
                """
                SELECT * FROM members
                WHERE LOWER(TRIM(email)) = LOWER(TRIM(?))
                   OR (personal_email != '' AND LOWER(TRIM(personal_email)) = LOWER(TRIM(?)))
                LIMIT 1
                """,
                (rec_email, rec_email),
            )
        elif category == "founding_member":
            if student_id:
                member_row = query_one(
                    "SELECT * FROM members WHERE student_id IS NOT NULL AND UPPER(REPLACE(TRIM(student_id), ' ', '')) = ? LIMIT 1",
                    (student_id,),
                )
            if not member_row:
                member_row = query_one(
                    "SELECT * FROM members WHERE member_type = 'founding' AND status = 'active' AND LOWER(TRIM(full_name)) = LOWER(TRIM(?)) LIMIT 1",
                    (rec_name,),
                )

        res, err = _issue_single_certificate(
            tpl_row=tpl,
            recipient_name=rec_name,
            recipient_email=rec_email or (member_row["email"] if member_row else ""),
            category=category,
            issue_date_str=issue_date_str,
            title=ev_title_default,
            member_row=member_row,
            event_id=selected_event["id"] if selected_event else None,
            allow_reissue=allow_reissue,
        )
        if err:
            if "Already issued" in err:
                skipped.append({"name": rec_name, "reason": err})
            else:
                failed.append({"name": rec_name, "reason": err})
        else:
            generated.append(res)
            safe_name = secure_filename(f"{res['certificate_id']}_{rec_name}.pdf") or f"{res['certificate_id']}.pdf"
            if is_supabase_path(res["pdf_path"]):
                pdf_data = fetch_bytes(res["pdf_path"])
                if pdf_data:
                    zip_entries.append((safe_name, pdf_data))
            else:
                abs_pdf = (static_root / res["pdf_path"]).resolve()
                zip_entries.append((safe_name, abs_pdf))

    zip_filename = None
    if zip_entries:
        zip_filename = create_batch_zip(zip_entries, Path(current_app.config["CERT_TEMP_DIR"]))

    log_activity(
        "bulk_generation_completed",
        "certificates",
        f"One-step batch finished: {len(generated)} generated, {len(skipped)} skipped, {len(failed)} failed.",
    )
    flash(
        f"Batch complete: {len(generated)} generated, {len(skipped)} skipped, {len(failed)} failed.",
        "success" if generated else "info",
    )

    templates = query_all("SELECT * FROM certificate_templates WHERE is_active = 1 ORDER BY id DESC")
    members = _get_eligible_founding_members()
    events = query_all(
        """
        SELECT e.id, e.title, e.event_date,
               (SELECT COUNT(*) FROM event_registrations r WHERE r.event_id = e.id AND r.status = 'attended') AS attended_count
        FROM events e
        ORDER BY e.event_date DESC
        """
    )
    event_attendees = []
    if selected_event:
        event_attendees = query_all(
            """
            SELECT id, full_name, email, student_id, branch, year_of_study
            FROM event_registrations
            WHERE event_id = ? AND status = 'attended'
            ORDER BY full_name ASC
            """,
            (selected_event["id"],),
        )
    summary = {
        "generated": generated,
        "skipped": skipped,
        "failed": failed,
        "zip_filename": zip_filename,
    }
    return render_template(
        "admin/certificate_bulk.html",
        templates=templates,
        members=members,
        events=events,
        event_attendees=event_attendees,
        selected_event=selected_event,
        selected_event_id=selected_event["id"] if selected_event else None,
        selected_category=category,
        categories=SUPPORTED_CATEGORIES,
        today=date.today().isoformat(),
        summary=summary,
    )
