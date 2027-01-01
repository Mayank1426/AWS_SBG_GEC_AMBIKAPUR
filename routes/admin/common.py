"""Shared admin helpers: activity logging, safe image/template uploads, slugs, media lookups."""

import csv
import io
import re
import uuid
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

from flask import current_app, g
from werkzeug.utils import secure_filename

from db import execute_db, query_all, query_one
from security import get_client_ip
from services.storage import delete_object, is_supabase_path, is_supabase_storage_enabled, upload_bytes

_SLUG_RE = re.compile(r"[^a-z0-9]+")


def log_activity(action: str, module: str, description: str, admin=None) -> None:
    """Persist an audit log entry without ever storing passwords, hashes, or tokens."""
    actor = admin if admin is not None else g.get("current_admin")
    admin_id = actor["id"] if actor else None
    username = actor["username"] if actor else "system"
    execute_db(
        """
        INSERT INTO activity_logs (admin_id, admin_username, action, module, description, ip_address)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (admin_id, username[:80], action[:80], module[:60], description[:500], get_client_ip()),
    )


def slugify(text: str) -> str:
    cleaned = _SLUG_RE.sub("-", (text or "").strip().lower()).strip("-")
    return cleaned[:90] or f"item-{uuid.uuid4().hex[:6]}"


def unique_event_slug(title: str, exclude_id: int | None = None) -> str:
    base = slugify(title)
    candidate = base
    counter = 2
    while True:
        if exclude_id is not None:
            exists = query_one(
                "SELECT id FROM events WHERE slug = ? AND id != ?",
                (candidate, exclude_id),
            )
        else:
            exists = query_one("SELECT id FROM events WHERE slug = ?", (candidate,))
        if not exists:
            return candidate
        candidate = f"{base}-{counter}"
        counter += 1


def _verify_image_magic(stream) -> bool:
    """Check leading magic bytes to ensure uploaded file is genuinely a supported image."""
    pos = stream.tell()
    header = stream.read(16)
    stream.seek(pos)
    if header.startswith(b"\x89PNG\r\n\x1a\n"):
        return True
    if header.startswith(b"\xff\xd8\xff"):
        return True
    if header.startswith((b"GIF87a", b"GIF89a")):
        return True
    if len(header) >= 12 and header[:4] == b"RIFF" and header[8:12] == b"WEBP":
        return True
    return False


def _verify_template_magic(stream, ext: str) -> bool:
    if ext == "pdf":
        pos = stream.tell()
        header = stream.read(5)
        stream.seek(pos)
        return header == b"%PDF-"
    return _verify_image_magic(stream)


def save_uploaded_file(file_storage, subdir: str, allowed_exts: frozenset[str], is_template: bool = False) -> tuple[str | None, str | None]:
    """Validate and securely save an uploaded file under static/uploads/<subdir>/ with a UUID name."""
    if not file_storage or not file_storage.filename:
        return None, "No file selected."

    if subdir not in current_app.config.get("UPLOAD_SUBDIRS", ()):
        return None, "Invalid upload destination."

    safe_orig = secure_filename(file_storage.filename)
    if "." not in safe_orig:
        return None, "File must have a valid extension."

    ext = safe_orig.rsplit(".", 1)[1].lower()
    if ext not in allowed_exts:
        return None, f"Unsupported file type (.{ext}). Allowed: {', '.join(sorted(allowed_exts))}."

    mimetype = (file_storage.mimetype or "").lower()
    if is_template:
        ok_mime = mimetype in ("image/png", "image/jpeg", "application/pdf")
        ok_magic = _verify_template_magic(file_storage.stream, ext)
    else:
        ok_mime = mimetype.startswith("image/")
        ok_magic = _verify_image_magic(file_storage.stream)

    if not ok_mime or not ok_magic:
        return None, "Uploaded file content does not match a valid supported format."

    unique_name = f"{uuid.uuid4().hex}.{ext}"
    object_rel = f"uploads/{subdir}/{unique_name}"

    if is_supabase_storage_enabled():
        file_storage.stream.seek(0)
        raw_bytes = file_storage.stream.read()
        content_type = mimetype or ("image/png" if ext == "png" else "image/jpeg")
        sb_ref, sb_err = upload_bytes(object_rel, raw_bytes, content_type=content_type)
        if sb_err:
            return None, sb_err
        return sb_ref, None

    upload_root = Path(current_app.config["UPLOAD_ROOT"]).resolve()
    dest_dir = (upload_root / subdir).resolve()
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest_path = (dest_dir / unique_name).resolve()

    # Strict path confinement check
    try:
        dest_path.relative_to(upload_root)
    except ValueError:
        return None, "Unsafe upload path rejected."

    file_storage.save(dest_path)
    return object_rel, None


def safe_delete_upload(relative_path: str | None) -> bool:
    """Safely delete an uploaded asset from Supabase Storage or local static/uploads/."""
    if not relative_path:
        return False
    if is_supabase_path(relative_path):
        return delete_object(relative_path)
    cleaned = relative_path.strip().lstrip("/").replace("\\", "/")
    if cleaned.startswith("static/"):
        cleaned = cleaned[len("static/") :]
    if not cleaned.startswith("uploads/"):
        return False

    static_root = Path(current_app.config["STATIC_DIR"]).resolve()
    upload_root = Path(current_app.config["UPLOAD_ROOT"]).resolve()
    try:
        target = (static_root / cleaned).resolve()
        target.relative_to(upload_root)
    except (OSError, ValueError):
        return False

    if target.is_file():
        target.unlink()
        return True
    return False


def get_media_choices() -> list:
    """Return all uploaded media items for reusable admin image pickers."""
    return query_all(
        "SELECT id, title, category, image_path FROM media ORDER BY uploaded_at DESC, id DESC"
    )


def upsert_settings(pairs: dict[str, str]) -> None:
    """Update multiple website_settings keys in a single transaction and invalidate cache."""
    if not pairs:
        return
    from db import get_db
    from routes.helpers import invalidate_settings_cache

    conn = get_db()
    for key, value in pairs.items():
        conn.execute(
            """
            INSERT INTO website_settings (setting_key, setting_value, updated_at)
            VALUES (?, ?, datetime('now'))
            ON CONFLICT(setting_key) DO UPDATE SET
                setting_value = excluded.setting_value,
                updated_at = datetime('now')
            """,
            (key, value),
        )
    conn.commit()
    invalidate_settings_cache()


def match_spreadsheet_col(headers: list[str], aliases: tuple[str, ...]) -> str | None:
    """Find the first spreadsheet header matching any alias (exact match first, then substring)."""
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


def _col_ref_to_index(cell_ref: str) -> int:
    """Convert an Excel cell reference like 'AB12' to a 0-based column index."""
    letters = "".join(ch for ch in cell_ref if ch.isalpha()).upper()
    idx = 0
    for ch in letters:
        idx = idx * 26 + (ord(ch) - ord("A") + 1)
    return max(0, idx - 1)


def _read_xlsx_rows(raw_bytes: bytes) -> tuple[list[str], list[dict[str, str]], str | None]:
    """Parse the first worksheet of an .xlsx file using Python's built-in zipfile + ElementTree."""
    ns_main = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    ns_rel = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
    try:
        zf = zipfile.ZipFile(io.BytesIO(raw_bytes))
    except (zipfile.BadZipFile, OSError, ValueError):
        return [], [], "Invalid Excel (.xlsx) file. Please upload a valid .xlsx or .csv file."

    try:
        with zf:
            names = set(zf.namelist())
            shared_strings: list[str] = []
            if "xl/sharedStrings.xml" in names:
                ss_root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
                for si in ss_root.findall(f"{ns_main}si"):
                    parts = [t.text or "" for t in si.iter(f"{ns_main}t")]
                    shared_strings.append("".join(parts))

            # Locate the first worksheet reliably via workbook.xml + rels, falling back to sheet1.xml.
            sheet_path = "xl/worksheets/sheet1.xml"
            if "xl/workbook.xml" in names and "xl/_rels/workbook.xml.rels" in names:
                try:
                    wb_root = ET.fromstring(zf.read("xl/workbook.xml"))
                    first_sheet = wb_root.find(f".//{ns_main}sheet")
                    if first_sheet is not None:
                        rid = first_sheet.get(f"{ns_rel}id", "")
                        rels_root = ET.fromstring(zf.read("xl/_rels/workbook.xml.rels"))
                        for rel in rels_root:
                            if rel.get("Id") == rid:
                                target = (rel.get("Target") or "").lstrip("/")
                                if target.startswith("xl/"):
                                    candidate = target
                                else:
                                    candidate = f"xl/{target}"
                                if candidate in names:
                                    sheet_path = candidate
                                break
                except ET.ParseError:
                    pass

            if sheet_path not in names:
                sheet_candidates = sorted(n for n in names if n.startswith("xl/worksheets/") and n.endswith(".xml"))
                if not sheet_candidates:
                    return [], [], "No worksheet found inside the Excel file."
                sheet_path = sheet_candidates[0]

            ws_root = ET.fromstring(zf.read(sheet_path))
            matrix: list[list[str]] = []
            for row_el in ws_root.findall(f".//{ns_main}sheetData/{ns_main}row"):
                cells: dict[int, str] = {}
                max_col = -1
                for c_el in row_el.findall(f"{ns_main}c"):
                    ref = c_el.get("r", "")
                    col_idx = _col_ref_to_index(ref) if ref else (max_col + 1)
                    c_type = c_el.get("t", "")
                    val = ""
                    if c_type == "s":
                        v_el = c_el.find(f"{ns_main}v")
                        if v_el is not None and v_el.text and v_el.text.isdigit():
                            s_idx = int(v_el.text)
                            if 0 <= s_idx < len(shared_strings):
                                val = shared_strings[s_idx]
                    elif c_type == "inlineStr":
                        val = "".join(t.text or "" for t in c_el.iter(f"{ns_main}t"))
                    elif c_type == "b":
                        v_el = c_el.find(f"{ns_main}v")
                        val = "TRUE" if (v_el is not None and v_el.text == "1") else "FALSE"
                    else:
                        v_el = c_el.find(f"{ns_main}v")
                        val = (v_el.text or "") if v_el is not None else ""
                    cells[col_idx] = val.strip()
                    if col_idx > max_col:
                        max_col = col_idx
                if max_col >= 0:
                    row_vals = [cells.get(i, "") for i in range(max_col + 1)]
                    if any(row_vals):
                        matrix.append(row_vals)
    except (ET.ParseError, KeyError, ValueError, zipfile.BadZipFile, OSError):
        return [], [], "Could not read this Excel (.xlsx) file. Please re-save it as .xlsx or export as .csv."

    if not matrix:
        return [], [], "Excel worksheet is empty."

    headers = [h.strip() for h in matrix[0]]
    non_empty_headers = [h for h in headers if h]
    if not non_empty_headers:
        return [], [], "Excel file is missing a header row."

    dict_rows: list[dict[str, str]] = []
    for raw_row in matrix[1:]:
        row_dict: dict[str, str] = {}
        for i, h in enumerate(headers):
            if not h:
                continue
            row_dict[h] = raw_row[i] if i < len(raw_row) else ""
        if any(row_dict.values()):
            dict_rows.append(row_dict)
    return non_empty_headers, dict_rows, None


def parse_spreadsheet_rows(file_storage) -> tuple[list[str], list[dict[str, str]], str | None]:
    """Parse an uploaded .csv or .xlsx file into (headers, list_of_row_dicts, error_message)."""
    if not file_storage or not file_storage.filename:
        return [], [], "Please select a CSV (.csv) or Excel (.xlsx) file."

    ext = Path(file_storage.filename).suffix.lower()
    raw_bytes = file_storage.read()
    if not raw_bytes:
        return [], [], "The uploaded file is empty."

    if ext == ".xlsx":
        return _read_xlsx_rows(raw_bytes)
    if ext == ".csv":
        try:
            text = raw_bytes.decode("utf-8-sig")
        except UnicodeDecodeError:
            try:
                text = raw_bytes.decode("latin-1")
            except Exception:
                return [], [], "Could not decode CSV file. Export as UTF-8 CSV from Google Sheets or Excel."
        reader = csv.DictReader(io.StringIO(text))
        headers = [h.strip() for h in (reader.fieldnames or []) if h and h.strip()]
        if not headers:
            return [], [], "CSV file appears empty or missing a header row."
        rows: list[dict[str, str]] = []
        for row in reader:
            cleaned = {k.strip(): (v or "").strip() for k, v in row.items() if k and k.strip()}
            if any(cleaned.values()):
                rows.append(cleaned)
        return headers, rows, None

    if ext == ".xls":
        return [], [], "Legacy .xls files are not supported. Please save/export as .xlsx or .csv from Excel or Google Sheets."
    return [], [], "Unsupported file format. Please upload a .csv or .xlsx (Excel) file."
