"""
Supabase Storage integration service.
Handles signed upload URLs, signed streaming/download URLs,
object deletion, and range-based metadata extraction for private buckets.
"""
import logging
import urllib.parse
from typing import Any, Dict, Optional
import requests
from config import Config

logger = logging.getLogger(__name__)


def is_supabase_configured() -> bool:
    """Return True if both SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY are configured."""
    return bool(Config.SUPABASE_URL and Config.SUPABASE_SERVICE_ROLE_KEY)


def _get_headers() -> Dict[str, str]:
    """
    Return administrative service role headers for Supabase Storage REST API.
    Supports both:
      1. Modern opaque secret keys (sb_secret_...): passed in 'apikey' header only.
      2. Legacy JWT keys (eyJ...): passed in both 'apikey' and 'Authorization: Bearer'.
    Passing an opaque sb_secret_ key inside Authorization: Bearer causes JWT validation
    errors on Supabase API gateways because sb_secret_ keys are not JSON Web Tokens.
    """
    key = Config.SUPABASE_SERVICE_ROLE_KEY
    headers = {
        "apikey": key,
    }
    if key.startswith("ey"):
        headers["Authorization"] = f"Bearer {key}"
    return headers


def _get_base_url() -> str:
    """Return normalized Supabase base URL without trailing slash."""
    return Config.SUPABASE_URL.rstrip("/")


def create_signed_upload_url(object_path: str, upsert: bool = False) -> Dict[str, Any]:
    """
    Request a short-lived signed upload URL from Supabase Storage.
    The client browser uploads directly to this URL using HTTP PUT.
    """
    if not is_supabase_configured():
        raise RuntimeError("Supabase credentials are not configured.")

    bucket = Config.SUPABASE_STORAGE_BUCKET
    clean_path = object_path.lstrip("/")
    endpoint = f"{_get_base_url()}/storage/v1/object/upload/sign/{bucket}/{clean_path}"

    headers = _get_headers()
    headers["Content-Type"] = "application/json"

    res = requests.post(endpoint, headers=headers, json={"upsert": upsert}, timeout=10)
    if not res.ok:
        logger.error("Failed to create signed upload URL: %s %s", res.status_code, res.text)
        raise RuntimeError(f"Supabase Storage error ({res.status_code}): {res.text}")

    data = res.json()
    rel_url = data.get("url") or data.get("signedUrl") or ""
    token = data.get("token") or ""

    if rel_url.startswith("http://") or rel_url.startswith("https://"):
        full_url = rel_url
    else:
        # Relative path like /object/upload/sign/...
        if not rel_url.startswith("/"):
            rel_url = f"/{rel_url}"
        full_url = f"{_get_base_url()}/storage/v1{rel_url}"

    return {
        "signed_url": full_url,
        "token": token,
        "object_path": clean_path,
        "bucket": bucket,
    }


def create_signed_playback_url(object_path: str, expires_in: int = 7200) -> Optional[str]:
    """
    Generate a time-limited signed URL for streaming or downloading an audio file
    from a private Supabase Storage bucket. Default expiration is 2 hours (7200s).
    """
    if not is_supabase_configured() or not object_path:
        return None

    bucket = Config.SUPABASE_STORAGE_BUCKET
    clean_path = object_path.lstrip("/")
    endpoint = f"{_get_base_url()}/storage/v1/object/sign/{bucket}/{clean_path}"

    headers = _get_headers()
    headers["Content-Type"] = "application/json"

    try:
        res = requests.post(endpoint, headers=headers, json={"expiresIn": expires_in}, timeout=10)
        if not res.ok:
            logger.error("Failed to generate signed playback URL: %s %s", res.status_code, res.text)
            return None

        data = res.json()
        rel_url = data.get("signedURL") or data.get("url") or ""
        if rel_url.startswith("http://") or rel_url.startswith("https://"):
            return rel_url
        if not rel_url.startswith("/"):
            rel_url = f"/{rel_url}"
        return f"{_get_base_url()}/storage/v1{rel_url}"
    except Exception as exc:
        logger.warning("Error connecting to Supabase for signed playback URL: %s", exc)
        return None


def delete_storage_object(object_path: str) -> bool:
    """Delete an object from the Supabase Storage bucket."""
    if not is_supabase_configured() or not object_path:
        return False

    bucket = Config.SUPABASE_STORAGE_BUCKET
    clean_path = object_path.lstrip("/")
    endpoint = f"{_get_base_url()}/storage/v1/object/{bucket}"

    headers = _get_headers()
    headers["Content-Type"] = "application/json"

    try:
        res = requests.delete(endpoint, headers=headers, json={"prefixes": [clean_path]}, timeout=10)
        if res.ok:
            return True
        logger.warning("Supabase delete failed (%s): %s", res.status_code, res.text)
        return False
    except Exception as exc:
        logger.exception("Failed to delete Supabase storage object %s: %s", object_path, exc)
        return False


def upload_bytes_direct(object_path: str, data: bytes, mime_type: str = "application/octet-stream") -> bool:
    """Directly upload raw bytes to Supabase Storage using service role key (for covers/seeding)."""
    if not is_supabase_configured():
        return False

    bucket = Config.SUPABASE_STORAGE_BUCKET
    clean_path = object_path.lstrip("/")
    endpoint = f"{_get_base_url()}/storage/v1/object/{bucket}/{clean_path}"

    headers = _get_headers()
    headers["Content-Type"] = mime_type
    headers["x-upsert"] = "true"

    try:
        res = requests.post(endpoint, headers=headers, data=data, timeout=30)
        return res.ok
    except Exception as exc:
        logger.warning("Failed direct upload to Supabase: %s", exc)
        return False


def download_bytes_slice(object_path: str, max_bytes: int = 524288) -> Optional[bytes]:
    """
    Download a byte slice (default first 512 KB) of an object from Supabase Storage
    to inspect audio metadata / ID3 headers without downloading full audio files.
    """
    if not is_supabase_configured() or not object_path:
        return None

    bucket = Config.SUPABASE_STORAGE_BUCKET
    clean_path = object_path.lstrip("/")
    endpoint = f"{_get_base_url()}/storage/v1/object/authenticated/{bucket}/{clean_path}"

    headers = _get_headers()
    headers["Range"] = f"bytes=0-{max_bytes - 1}"

    try:
        res = requests.get(endpoint, headers=headers, timeout=15)
        if res.status_code in (200, 206):
            return res.content
        logger.warning("Byte slice fetch returned status %s", res.status_code)
        return None
    except Exception as exc:
        logger.warning("Error downloading byte slice from Supabase: %s", exc)
        return None
