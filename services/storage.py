"""Supabase Storage REST adapter (server-side only, zero extra dependencies).

Stores uploaded images, Canva certificate templates, and generated PDF certificates
permanently in a Supabase Storage bucket so files survive Render restarts/redeploys.
Database references stored in Supabase use the prefix ``sb:<object_path>`` so
legacy/local ``static/`` paths continue working seamlessly alongside Supabase.
"""

import urllib.error
import urllib.parse
import urllib.request
from typing import Tuple

from flask import current_app

SB_PREFIX = "sb:"


def is_supabase_storage_enabled() -> bool:
    """Return True when both SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY are configured."""
    return bool(
        (current_app.config.get("SUPABASE_URL") or "").strip()
        and (current_app.config.get("SUPABASE_SERVICE_ROLE_KEY") or "").strip()
    )


def is_supabase_path(stored_path: str | None) -> bool:
    return bool(stored_path and str(stored_path).strip().startswith(SB_PREFIX))


def to_object_key(stored_path: str) -> str:
    """Strip the ``sb:`` prefix and normalize leading slashes safely."""
    raw = str(stored_path).strip()
    if raw.startswith(SB_PREFIX):
        raw = raw[len(SB_PREFIX) :]
    return raw.lstrip("/").replace("\\", "/")


def _encoded_key(object_key: str) -> str:
    return "/".join(urllib.parse.quote(seg, safe="") for seg in object_key.split("/") if seg)


def _storage_base_url() -> str:
    return (current_app.config.get("SUPABASE_URL") or "").strip().rstrip("/")


def _storage_bucket() -> str:
    return (current_app.config.get("SUPABASE_STORAGE_BUCKET") or "sbg-media").strip()


def _service_headers(content_type: str | None = None, upsert: bool = False) -> dict[str, str]:
    """Build auth headers supporting both legacy service_role JWTs and new sb_secret_ keys."""
    key = (current_app.config.get("SUPABASE_SERVICE_ROLE_KEY") or "").strip()
    headers = {"apikey": key}
    # Legacy service_role JWTs (eyJ...) require Bearer auth; new sb_secret_ keys use apikey only.
    if not key.startswith("sb_secret_"):
        headers["Authorization"] = f"Bearer {key}"
    if content_type:
        headers["Content-Type"] = content_type
    if upsert:
        headers["x-upsert"] = "true"
    return headers


def public_url(stored_path: str | None) -> str:
    """Return the public Supabase Storage CDN URL for an ``sb:`` asset reference."""
    if not is_supabase_path(stored_path):
        return ""
    base = _storage_base_url()
    bucket = urllib.parse.quote(_storage_bucket(), safe="")
    key = _encoded_key(to_object_key(stored_path))
    if not base or not key:
        return ""
    return f"{base}/storage/v1/object/public/{bucket}/{key}"


def upload_bytes(object_key: str, data: bytes, content_type: str = "application/octet-stream") -> Tuple[str | None, str | None]:
    """Upload raw bytes to Supabase Storage and return (``sb:<key>``, error_message)."""
    if not is_supabase_storage_enabled():
        return None, "Supabase Storage credentials are not configured."

    clean_key = to_object_key(object_key)
    if not clean_key or ".." in clean_key.split("/"):
        return None, "Unsafe storage object key rejected."

    base = _storage_base_url()
    bucket = urllib.parse.quote(_storage_bucket(), safe="")
    url = f"{base}/storage/v1/object/{bucket}/{_encoded_key(clean_key)}"
    req = urllib.request.Request(
        url,
        data=data,
        headers=_service_headers(content_type=content_type, upsert=True),
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            if 200 <= resp.status < 300:
                return f"{SB_PREFIX}{clean_key}", None
            return None, f"Supabase Storage returned HTTP {resp.status}."
    except urllib.error.HTTPError as exc:
        body = ""
        try:
            body = exc.read().decode("utf-8", "ignore")[:240]
        except Exception:
            pass
        current_app.logger.error("Supabase Storage upload failed (%s): %s", exc.code, body)
        return None, f"Cloud upload failed (HTTP {exc.code}). Verify the Supabase bucket exists and service key is valid."
    except Exception as exc:
        current_app.logger.error("Supabase Storage upload error: %s", exc)
        return None, "Cloud upload failed due to a network error. Please try again."


def fetch_bytes(stored_path: str) -> bytes | None:
    """Download object bytes from Supabase Storage (used for ReportLab templates & PDF streaming)."""
    if not is_supabase_path(stored_path):
        return None
    if not is_supabase_storage_enabled():
        return None

    clean_key = to_object_key(stored_path)
    base = _storage_base_url()
    bucket = urllib.parse.quote(_storage_bucket(), safe="")
    url = f"{base}/storage/v1/object/authenticated/{bucket}/{_encoded_key(clean_key)}"
    req = urllib.request.Request(url, headers=_service_headers(), method="GET")
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            if 200 <= resp.status < 300:
                return resp.read()
    except urllib.error.HTTPError:
        # Fallback to public endpoint if bucket policy serves public objects directly.
        pub = public_url(stored_path)
        if pub:
            try:
                with urllib.request.urlopen(pub, timeout=30) as resp:
                    if 200 <= resp.status < 300:
                        return resp.read()
            except Exception:
                return None
    except Exception as exc:
        current_app.logger.error("Supabase Storage fetch error: %s", exc)
    return None


def delete_object(stored_path: str | None) -> bool:
    """Delete an ``sb:`` object from Supabase Storage safely."""
    if not is_supabase_path(stored_path) or not is_supabase_storage_enabled():
        return False

    clean_key = to_object_key(stored_path)
    if not clean_key or ".." in clean_key.split("/"):
        return False

    base = _storage_base_url()
    bucket = urllib.parse.quote(_storage_bucket(), safe="")
    url = f"{base}/storage/v1/object/{bucket}/{_encoded_key(clean_key)}"
    req = urllib.request.Request(url, headers=_service_headers(), method="DELETE")
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return 200 <= resp.status < 300
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return False
        current_app.logger.warning("Supabase Storage delete failed (%s) for %s", exc.code, clean_key)
        return False
    except Exception as exc:
        current_app.logger.warning("Supabase Storage delete error: %s", exc)
        return False


def storage_health_status() -> dict:
    """Lightweight health check confirming Supabase Storage bucket is reachable."""
    if not is_supabase_storage_enabled():
        return {"backend": "local", "ok": True, "bucket": None, "error": None}
    base = _storage_base_url()
    bucket = _storage_bucket()
    url = f"{base}/storage/v1/bucket/{urllib.parse.quote(bucket, safe='')}"
    req = urllib.request.Request(url, headers=_service_headers(), method="GET")
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            if 200 <= resp.status < 300:
                return {"backend": "supabase", "ok": True, "bucket": bucket, "error": None}
            return {"backend": "supabase", "ok": False, "bucket": bucket, "error": f"HTTP {resp.status}"}
    except urllib.error.HTTPError as exc:
        return {"backend": "supabase", "ok": False, "bucket": bucket, "error": f"HTTP {exc.code}"}
    except Exception:
        return {"backend": "supabase", "ok": False, "bucket": bucket, "error": "Unreachable"}
