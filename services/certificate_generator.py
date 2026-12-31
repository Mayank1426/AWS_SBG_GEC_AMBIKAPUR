"""ReportLab coordinate-based PDF certificate generation engine (Phase 5).

Preserves the original Canva-exported PNG/JPG image unchanged as the full-page
background and overlays only configured dynamic fields with automatic fitting.
"""

import io
import json
import re
import uuid
import zipfile
from datetime import datetime
from pathlib import Path

from PIL import Image
from reportlab.lib.colors import HexColor
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen import canvas

SUPPORTED_CATEGORIES = (
    ("founding_member", "Founding Member Certificate"),
    ("participation", "Event Participation Certificate"),
    ("volunteer", "Volunteer Certificate"),
    ("speaker", "Speaker Certificate"),
    ("organizer", "Organizer Certificate"),
    ("core_team", "Core Team Certificate"),
    ("appreciation", "Appreciation Certificate"),
    ("winner", "Winner Certificate"),
    ("other", "Other Certificate"),
)

CATEGORY_LABELS = dict(SUPPORTED_CATEGORIES)

SUPPORTED_FONTS = (
    "Helvetica-Bold",
    "Helvetica",
    "Times-Bold",
    "Times-Roman",
    "Courier-Bold",
    "Courier",
)

FIELD_DEFINITIONS = (
    ("recipient_name", "Student Full Name"),
    ("certificate_id", "Unique Certificate ID"),
    ("member_code", "Member ID"),
    ("issue_date", "Issue Date"),
    ("certificate_title", "Certificate Title"),
    ("description", "Certificate Description"),
    ("signature_text", "Authorized Signature Text"),
)

HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")


def get_image_dimensions(source: Path | bytes) -> tuple[int, int]:
    """Read pixel width & height from a real PNG/JPG template path or raw bytes."""
    if isinstance(source, (bytes, bytearray)):
        with Image.open(io.BytesIO(source)) as img:
            return int(img.width), int(img.height)
    with Image.open(source) as img:
        return int(img.width), int(img.height)


def default_field_config(width_px: int, height_px: int, category: str = "founding_member") -> dict:
    """Return sensible default field coordinates in top-left image pixels."""
    w = max(width_px, 1000)
    h = max(height_px, 700)
    if category == "founding_member":
        return {
            "recipient_name": {
                "enabled": True,
                "x": round(w * 0.7175),
                "y": round(h * 0.5885),
                "max_width": round(w * 0.34),
                "font_family": "Helvetica-Bold",
                "font_size": 26,
                "color": "#FFFFFF",
                "align": "center",
                "multiline": False,
                "mask_bg": "",
            },
            "certificate_id": {
                "enabled": True,
                "x": round(w * 0.115),
                "y": round(h * 0.968),
                "max_width": round(w * 0.35),
                "font_family": "Helvetica",
                "font_size": 9,
                "color": "#CBD5E1",
                "align": "left",
                "multiline": False,
                "mask_bg": "",
            },
            "member_code": {
                "enabled": False,
                "x": round(w * 0.7175),
                "y": round(h * 0.635),
                "max_width": round(w * 0.28),
                "font_family": "Helvetica",
                "font_size": 10,
                "color": "#CBD5E1",
                "align": "center",
                "multiline": False,
                "mask_bg": "",
            },
            "issue_date": {
                "enabled": True,
                "x": round(w * 0.48),
                "y": round(h * 0.968),
                "max_width": round(w * 0.22),
                "font_family": "Helvetica",
                "font_size": 9,
                "color": "#CBD5E1",
                "align": "center",
                "multiline": False,
                "mask_bg": "",
            },
            "certificate_title": {
                "enabled": False,
                "x": round(w * 0.5),
                "y": round(h * 0.30),
                "max_width": round(w * 0.6),
                "font_family": "Helvetica-Bold",
                "font_size": 24,
                "color": "#111827",
                "align": "center",
                "multiline": False,
                "mask_bg": "",
            },
            "description": {
                "enabled": False,
                "x": round(w * 0.5),
                "y": round(h * 0.66),
                "max_width": round(w * 0.58),
                "font_family": "Helvetica",
                "font_size": 12,
                "color": "#374151",
                "align": "center",
                "multiline": True,
                "mask_bg": "",
            },
            "signature_text": {
                "enabled": False,
                "x": round(w * 0.72),
                "y": round(h * 0.86),
                "max_width": round(w * 0.28),
                "font_family": "Helvetica",
                "font_size": 10,
                "color": "#E2E8F0",
                "align": "center",
                "multiline": False,
                "mask_bg": "",
            },
        }

    # Generic centered defaults for event/other templates
    return {
        "recipient_name": {
            "enabled": True,
            "x": round(w * 0.5),
            "y": round(h * 0.52),
            "max_width": round(w * 0.65),
            "font_family": "Helvetica-Bold",
            "font_size": 30,
            "color": "#14193C",
            "align": "center",
            "multiline": False,
            "mask_bg": "",
        },
        "certificate_id": {
            "enabled": True,
            "x": round(w * 0.08),
            "y": round(h * 0.94),
            "max_width": round(w * 0.35),
            "font_family": "Helvetica",
            "font_size": 9,
            "color": "#475569",
            "align": "left",
            "multiline": False,
            "mask_bg": "",
        },
        "member_code": {
            "enabled": False,
            "x": round(w * 0.5),
            "y": round(h * 0.58),
            "max_width": round(w * 0.35),
            "font_family": "Helvetica",
            "font_size": 11,
            "color": "#475569",
            "align": "center",
            "multiline": False,
            "mask_bg": "",
        },
        "issue_date": {
            "enabled": True,
            "x": round(w * 0.92),
            "y": round(h * 0.94),
            "max_width": round(w * 0.25),
            "font_family": "Helvetica",
            "font_size": 9,
            "color": "#475569",
            "align": "right",
            "multiline": False,
            "mask_bg": "",
        },
        "certificate_title": {
            "enabled": False,
            "x": round(w * 0.5),
            "y": round(h * 0.32),
            "max_width": round(w * 0.65),
            "font_family": "Helvetica-Bold",
            "font_size": 22,
            "color": "#14193C",
            "align": "center",
            "multiline": False,
            "mask_bg": "",
        },
        "description": {
            "enabled": False,
            "x": round(w * 0.5),
            "y": round(h * 0.63),
            "max_width": round(w * 0.62),
            "font_family": "Helvetica",
            "font_size": 12,
            "color": "#334155",
            "align": "center",
            "multiline": True,
            "mask_bg": "",
        },
        "signature_text": {
            "enabled": False,
            "x": round(w * 0.78),
            "y": round(h * 0.85),
            "max_width": round(w * 0.28),
            "font_family": "Helvetica",
            "font_size": 10,
            "color": "#1E293B",
            "align": "center",
            "multiline": False,
            "mask_bg": "",
        },
    }


def parse_field_config(raw_json: str | None, width_px: int, height_px: int, category: str = "founding_member") -> dict:
    """Safely merge saved JSON field config with defaults so all keys are guaranteed present."""
    defaults = default_field_config(width_px, height_px, category)
    if not raw_json:
        return defaults
    try:
        loaded = json.loads(raw_json)
    except (ValueError, TypeError):
        return defaults
    if not isinstance(loaded, dict):
        return defaults

    merged: dict = {}
    for key, base in defaults.items():
        override = loaded.get(key)
        if not isinstance(override, dict):
            merged[key] = base
            continue
        item = dict(base)
        item["enabled"] = bool(override.get("enabled", base["enabled"]))
        for num_key in ("x", "y", "max_width"):
            try:
                item[num_key] = max(0, int(round(float(override.get(num_key, base[num_key])))))
            except (ValueError, TypeError):
                pass
        try:
            item["font_size"] = max(6.0, min(96.0, float(override.get("font_size", base["font_size"]))))
        except (ValueError, TypeError):
            pass
        font = str(override.get("font_family", base["font_family"]))
        item["font_family"] = font if font in SUPPORTED_FONTS else base["font_family"]
        color = str(override.get("color", base["color"])).strip()
        item["color"] = color if HEX_COLOR_RE.match(color) else base["color"]
        align = str(override.get("align", base["align"])).lower()
        item["align"] = align if align in ("left", "center", "right") else base["align"]
        item["multiline"] = bool(override.get("multiline", base["multiline"]))
        mask_bg = str(override.get("mask_bg", "")).strip()
        item["mask_bg"] = mask_bg if HEX_COLOR_RE.match(mask_bg) else ""
        merged[key] = item
    return merged


def generate_certificate_id(conn, year: str | None = None) -> str:
    """Generate the next unique readable certificate ID: AWS-SBG-GECA-YYYY-NNNNNN."""
    yr = (year or str(datetime.now().year))[:4]
    prefix = f"AWS-SBG-GECA-{yr}-"
    rows = conn.execute(
        "SELECT certificate_id FROM certificates WHERE certificate_id LIKE ?",
        (f"{prefix}%",),
    ).fetchall()
    max_seq = 0
    for row in rows:
        tail = (row[0] or "").replace(prefix, "")
        if tail.isdigit():
            max_seq = max(max_seq, int(tail))
    return f"{prefix}{max_seq + 1:06d}"


def _wrap_text(text: str, font_name: str, font_size: float, max_width_pt: float) -> list[str]:
    """Simple word-wrapping helper respecting explicit newlines."""
    lines: list[str] = []
    for paragraph in text.splitlines() or [text]:
        words = paragraph.split()
        if not words:
            lines.append("")
            continue
        current = words[0]
        for word in words[1:]:
            candidate = f"{current} {word}"
            if stringWidth(candidate, font_name, font_size) <= max_width_pt:
                current = candidate
            else:
                lines.append(current)
                current = word
        lines.append(current)
    return lines


def _fit_font_size(text: str, font_name: str, desired_pt: float, max_width_pt: float, min_pt: float = 8.0) -> float:
    """Shrink single-line text gracefully until it fits inside max_width_pt."""
    size = desired_pt
    while size > min_pt and stringWidth(text, font_name, size) > max_width_pt:
        size -= 0.5
    return size


def render_certificate_pdf(template_source: Path | bytes, field_config: dict, values: dict[str, str]) -> bytes:
    """Render a PDF certificate onto the exact original template image without altering it.

    Accepts either a local filesystem Path or raw template image bytes (e.g. from Supabase Storage).
    Page dimensions match A4 landscape width (841.89 pt) while preserving the original aspect ratio.
    """
    if isinstance(template_source, (bytes, bytearray)):
        img_reader_src = io.BytesIO(template_source)
        img_w, img_h = get_image_dimensions(bytes(template_source))
    else:
        if not template_source.is_file():
            raise FileNotFoundError(f"Template file not found: {template_source}")
        img_reader_src = str(template_source)
        img_w, img_h = get_image_dimensions(template_source)

    page_w = 841.89  # A4 landscape width in points
    page_h = page_w * (img_h / img_w)
    scale_x = page_w / img_w
    scale_y = page_h / img_h

    buf = io.BytesIO()
    pdf = canvas.Canvas(buf, pagesize=(page_w, page_h))
    pdf.setTitle(values.get("certificate_id") or "AWS SBG Certificate")

    # Draw original template full-bleed without modification.
    pdf.drawImage(
        ImageReader(img_reader_src),
        0,
        0,
        width=page_w,
        height=page_h,
        preserveAspectRatio=True,
        mask="auto",
    )

    for key, _label in FIELD_DEFINITIONS:
        cfg = field_config.get(key)
        if not cfg or not cfg.get("enabled"):
            continue
        raw_val = (values.get(key) or "").strip()
        if not raw_val:
            continue

        font_name = cfg.get("font_family", "Helvetica-Bold")
        if font_name not in SUPPORTED_FONTS:
            font_name = "Helvetica-Bold"
        desired_size = float(cfg.get("font_size", 18))
        max_width_pt = max(20.0, float(cfg.get("max_width", 400)) * scale_x)
        align = cfg.get("align", "center")
        color_hex = cfg.get("color", "#FFFFFF")
        mask_bg = (cfg.get("mask_bg") or "").strip()

        # Convert top-left px coordinate -> bottom-left PDF point coordinate
        x_pt = float(cfg.get("x", img_w / 2)) * scale_x
        y_center_pt = page_h - (float(cfg.get("y", img_h / 2)) * scale_y)

        if cfg.get("multiline"):
            lines = _wrap_text(raw_val, font_name, desired_size, max_width_pt)
            font_size = desired_size
        else:
            font_size = _fit_font_size(raw_val, font_name, desired_size, max_width_pt)
            lines = [raw_val]

        line_height = font_size * 1.28
        total_h = line_height * len(lines)

        # Optional solid fill ONLY when explicitly configured (e.g., to cover a Canva placeholder).
        if mask_bg and HEX_COLOR_RE.match(mask_bg):
            pad_x = 12.0
            pad_y = font_size * 0.42
            rect_w = max_width_pt + pad_x * 2
            rect_h = total_h + pad_y * 2
            if align == "center":
                rx = x_pt - rect_w / 2
            elif align == "right":
                rx = x_pt - rect_w + pad_x
            else:
                rx = x_pt - pad_x
            ry = y_center_pt - rect_h / 2
            pdf.saveState()
            pdf.setFillColor(HexColor(mask_bg))
            pdf.rect(rx, ry, rect_w, rect_h, stroke=0, fill=1)
            pdf.restoreState()

        pdf.saveState()
        pdf.setFillColor(HexColor(color_hex if HEX_COLOR_RE.match(color_hex) else "#FFFFFF"))
        pdf.setFont(font_name, font_size)

        first_baseline = y_center_pt + (total_h / 2) - (font_size * 0.82)
        for idx, line in enumerate(lines):
            ly = first_baseline - idx * line_height
            if align == "center":
                pdf.drawCentredString(x_pt, ly, line)
            elif align == "right":
                pdf.drawRightString(x_pt, ly, line)
            else:
                pdf.drawString(x_pt, ly, line)
        pdf.restoreState()

    pdf.showPage()
    pdf.save()
    return buf.getvalue()


def save_generated_pdf(pdf_bytes: bytes, cert_id: str, output_dir: Path) -> str:
    """Persist generated PDF to Supabase Storage (when enabled) or local static/generated_certificates/."""
    from services.storage import is_supabase_storage_enabled, upload_bytes

    safe_code = re.sub(r"[^A-Za-z0-9_\-]", "", cert_id)
    filename = f"{safe_code}_{uuid.uuid4().hex[:8]}.pdf"
    rel_key = f"generated_certificates/{filename}"

    if is_supabase_storage_enabled():
        sb_ref, sb_err = upload_bytes(rel_key, pdf_bytes, content_type="application/pdf")
        if sb_err:
            raise RuntimeError(sb_err)
        return sb_ref

    output_dir.mkdir(parents=True, exist_ok=True)
    dest = (output_dir / filename).resolve()
    dest.relative_to(output_dir.resolve())
    dest.write_bytes(pdf_bytes)
    return rel_key


def create_batch_zip(pdf_entries: list[tuple[str, Path | bytes]], temp_dir: Path) -> str:
    """Bundle generated PDF files (Paths or raw bytes) into a temporary ZIP archive."""
    temp_dir.mkdir(parents=True, exist_ok=True)
    zip_name = f"certificates_batch_{uuid.uuid4().hex[:12]}.zip"
    zip_path = (temp_dir / zip_name).resolve()
    zip_path.relative_to(temp_dir.resolve())
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for arc_name, src in pdf_entries:
            if isinstance(src, (bytes, bytearray)):
                zf.writestr(arc_name, bytes(src))
            elif src.is_file():
                zf.write(src, arcname=arc_name)
    return zip_name
