"""Certificates blueprint: public search by Category, Event Topic, Name / Email / Member ID / Certificate ID."""

from pathlib import Path

from flask import Blueprint, Response, current_app, flash, redirect, render_template, request, send_from_directory, url_for

from db import execute_db, query_all, query_one
from routes.helpers import clean_form_text, get_site_settings, normalize_static_path, static_asset_exists
from services.certificate_generator import CATEGORY_LABELS, SUPPORTED_CATEGORIES
from services.storage import fetch_bytes, is_supabase_path

certificates_bp = Blueprint("certificates", __name__, url_prefix="/certificates")


def _lookup_certificate(certificate_id: str):
    return query_one(
        """
        SELECT c.*, e.title AS event_title, e.event_date,
               COALESCE(NULLIF(c.member_code_ref, ''), m.member_code, '') AS display_member_code
        FROM certificates c
        LEFT JOIN events e ON e.id = c.event_id
        LEFT JOIN members m ON m.id = c.member_id
        WHERE UPPER(c.certificate_id) = UPPER(?)
        """,
        (certificate_id.strip(),),
    )


def _search_issued_certificates(query: str, category: str = "", event_id: int | None = None) -> list:
    """Match issued certificates by optional category/event and Certificate ID, Member ID, Name, or Email."""
    q = query.strip()
    if not q:
        return []
    like = f"%{q}%"
    lower_q = q.lower()
    upper_q = q.upper()

    sql = """
        SELECT c.certificate_id, c.recipient_name, c.certificate_type, c.title,
               c.issue_date, c.status, c.pdf_path, c.download_count,
               e.title AS event_title,
               COALESCE(NULLIF(c.member_code_ref, ''), m.member_code, '') AS display_member_code
        FROM certificates c
        LEFT JOIN events e ON e.id = c.event_id
        LEFT JOIN members m ON m.id = c.member_id
        WHERE c.status = 'issued'
          AND (
              UPPER(c.certificate_id) = ?
              OR UPPER(COALESCE(NULLIF(c.member_code_ref, ''), m.member_code, '')) = ?
              OR LOWER(c.recipient_name) LIKE ?
              OR LOWER(c.recipient_email) = ?
              OR LOWER(COALESCE(m.email, '')) = ?
              OR LOWER(COALESCE(m.personal_email, '')) = ?
          )
    """
    params: list = [upper_q, upper_q, like.lower(), lower_q, lower_q, lower_q]

    if category and category in CATEGORY_LABELS:
        sql += " AND c.certificate_type = ?"
        params.append(category)
    if event_id is not None:
        sql += " AND c.event_id = ?"
        params.append(event_id)

    sql += " ORDER BY c.issue_date DESC, c.id DESC LIMIT 25"
    return query_all(sql, tuple(params))


def _mark_download_ready(rows: list) -> list[dict]:
    enriched = []
    for r in rows:
        item = dict(r)
        item["download_ready"] = bool(r["pdf_path"]) and static_asset_exists(r["pdf_path"])
        enriched.append(item)
    return enriched


@certificates_bp.route("/")
def portal():
    # Support legacy ?id= verification redirect cleanly
    legacy_id = clean_form_text(request.args, "id", 80)
    if legacy_id:
        return redirect(url_for("certificates.verify", certificate_id=legacy_id))

    search_q = clean_form_text(request.args, "q", 120)
    selected_category = clean_form_text(request.args, "category", 40)
    if selected_category not in CATEGORY_LABELS:
        selected_category = ""
    event_raw = clean_form_text(request.args, "event_id", 20)
    selected_event_id = int(event_raw) if event_raw.isdigit() else None

    search_results = (
        _mark_download_ready(_search_issued_certificates(search_q, selected_category, selected_event_id))
        if search_q
        else []
    )

    events = query_all(
        "SELECT id, title, event_date FROM events WHERE status != 'cancelled' ORDER BY event_date DESC, id DESC"
    )
    stats = {
        "issued": query_one(
            "SELECT COUNT(*) AS total FROM certificates WHERE status = 'issued'"
        )["total"],
        "founding": query_one(
            "SELECT COUNT(*) AS total FROM certificates WHERE status = 'issued' AND certificate_type = 'founding_member'"
        )["total"],
        "events": query_one(
            "SELECT COUNT(*) AS total FROM certificates WHERE status = 'issued' AND certificate_type != 'founding_member'"
        )["total"],
        "downloads": query_one(
            "SELECT COALESCE(SUM(download_count), 0) AS total FROM certificates WHERE status = 'issued'"
        )["total"],
    }
    site_cfg = get_site_settings()
    show_recent = site_cfg.get("show_recent_certificates", "0") == "1"
    recent_rows = (
        query_all(
            """
            SELECT c.certificate_id, c.recipient_name, c.certificate_type, c.title,
                   c.issue_date, c.status, c.pdf_path, e.title AS event_title,
                   COALESCE(NULLIF(c.member_code_ref, ''), m.member_code, '') AS display_member_code
            FROM certificates c
            LEFT JOIN events e ON e.id = c.event_id
            LEFT JOIN members m ON m.id = c.member_id
            WHERE c.status = 'issued'
            ORDER BY c.issue_date DESC, c.id DESC
            LIMIT 8
            """
        )
        if show_recent
        else []
    )
    return render_template(
        "pages/certificates.html",
        stats=stats,
        recent_certificates=_mark_download_ready(recent_rows),
        show_recent_certificates=show_recent,
        search_q=search_q,
        search_results=search_results,
        categories=SUPPORTED_CATEGORIES,
        category_labels=CATEGORY_LABELS,
        events=events,
        selected_category=selected_category,
        selected_event_id=selected_event_id,
    )


@certificates_bp.route("/verify")
@certificates_bp.route("/verify/<path:certificate_id>")
def verify(certificate_id: str | None = None):
    searched_id = clean_form_text(request.args, "id", 80) or (certificate_id or "").strip()
    certificate = _lookup_certificate(searched_id) if searched_id else None
    download_ready = bool(
        certificate and certificate["status"] == "issued" and static_asset_exists(certificate["pdf_path"])
    )
    return render_template(
        "pages/certificate_verify.html",
        searched_id=searched_id,
        certificate=certificate,
        download_ready=download_ready,
    )


@certificates_bp.route("/view/<path:certificate_id>")
def view_inline(certificate_id: str):
    """View an issued certificate PDF directly in the browser without downloading."""
    certificate = _lookup_certificate(certificate_id)
    if not certificate or certificate["status"] != "issued" or not static_asset_exists(certificate["pdf_path"]):
        flash("Certificate PDF is not available to view.", "info")
        return redirect(url_for("certificates.portal"))
    if is_supabase_path(certificate["pdf_path"]):
        pdf_bytes = fetch_bytes(certificate["pdf_path"])
        if not pdf_bytes:
            flash("Certificate PDF could not be retrieved from cloud storage.", "info")
            return redirect(url_for("certificates.portal"))
        return Response(
            pdf_bytes,
            mimetype="application/pdf",
            headers={"Content-Disposition": f'inline; filename="{certificate["certificate_id"]}.pdf"'},
        )
    normalized = normalize_static_path(certificate["pdf_path"])
    static_root = Path(current_app.config["STATIC_DIR"]).resolve()
    file_path = (static_root / normalized).resolve()
    try:
        file_path.relative_to(static_root)
    except ValueError:
        flash("Unsafe file path blocked.", "error")
        return redirect(url_for("certificates.portal"))
    return send_from_directory(
        file_path.parent,
        file_path.name,
        mimetype="application/pdf",
        as_attachment=False,
        download_name=f"{certificate['certificate_id']}.pdf",
    )


@certificates_bp.route("/download/<path:certificate_id>")
def download(certificate_id: str):
    """Direct public PDF download for issued certificates (no password or OTP required)."""
    certificate = _lookup_certificate(certificate_id)
    if not certificate:
        flash("Certificate not found. Please check your details and try again.", "error")
        return redirect(url_for("certificates.portal"))

    if certificate["status"] == "revoked":
        flash("This certificate has been revoked and cannot be downloaded.", "error")
        return redirect(url_for("certificates.verify", certificate_id=certificate["certificate_id"]))

    if certificate["status"] != "issued":
        flash("This certificate has not been issued yet.", "info")
        return redirect(url_for("certificates.verify", certificate_id=certificate["certificate_id"]))

    if not static_asset_exists(certificate["pdf_path"]):
        flash("The PDF file for this certificate is not available yet.", "info")
        return redirect(url_for("certificates.verify", certificate_id=certificate["certificate_id"]))

    safe_name = f"{certificate['certificate_id']}.pdf"

    def _record_download() -> None:
        execute_db(
            "UPDATE certificates SET download_count = download_count + 1, updated_at = datetime('now') WHERE id = ?",
            (certificate["id"],),
        )
        execute_db(
            """
            INSERT INTO certificate_downloads
                (certificate_db_id, certificate_id, recipient_name, certificate_type, downloaded_at)
            VALUES (?, ?, ?, ?, datetime('now'))
            """,
            (
                certificate["id"],
                certificate["certificate_id"],
                certificate["recipient_name"],
                certificate["certificate_type"],
            ),
        )

    if is_supabase_path(certificate["pdf_path"]):
        pdf_bytes = fetch_bytes(certificate["pdf_path"])
        if not pdf_bytes:
            flash("The PDF file for this certificate could not be retrieved from cloud storage.", "info")
            return redirect(url_for("certificates.verify", certificate_id=certificate["certificate_id"]))
        _record_download()
        return Response(
            pdf_bytes,
            mimetype="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="{safe_name}"'},
        )

    normalized = normalize_static_path(certificate["pdf_path"])
    static_root = Path(current_app.config["STATIC_DIR"]).resolve()
    file_path = (static_root / normalized).resolve()
    try:
        file_path.relative_to(static_root)
    except ValueError:
        flash("Unsafe file path blocked.", "error")
        return redirect(url_for("certificates.portal"))

    _record_download()
    return send_from_directory(file_path.parent, file_path.name, as_attachment=True, download_name=safe_name)
