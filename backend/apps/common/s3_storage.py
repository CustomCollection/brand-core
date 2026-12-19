"""
Reusable AWS S3 storage helper (boto3) for artwork, thumbnails, mockups, and 300 DPI print files.

Rules:
  - Never pass ACL='public-read' (modern S3 buckets use Bucket Owner Enforced / ACLs disabled).
  - Always set explicit ContentType and CacheControl="public, max-age=31536000".
  - Return direct HTTPS URLs (<= 512 chars for Qikink).
  - Raise cleanly on any failure (never fall back to localhost or empty strings).
"""

import logging
import mimetypes
import uuid
from functools import lru_cache

import boto3
from botocore.exceptions import BotoCoreError, ClientError
from django.conf import settings

from apps.common.exceptions import BadRequest

logger = logging.getLogger(__name__)

PREFIX_ARTWORK = "uploads/artwork/"
PREFIX_AI = "uploads/ai/"
PREFIX_THUMBNAILS = "designs/thumbnails/"
PREFIX_PRINT_FILES = "orders/print_files/"
PREFIX_MOCKUPS = "orders/mockups/"

CACHE_CONTROL_IMMUTABLE = "public, max-age=31536000"


class S3UploadError(BadRequest):
    """Raised when S3 configuration is incomplete or an upload fails."""


@lru_cache(maxsize=1)
def _get_s3_client(region_name, access_key, secret_key):
    return boto3.client(
        "s3",
        region_name=region_name,
        aws_access_key_id=access_key,
        aws_secret_access_key=secret_key,
    )


def _get_s3_config():
    bucket = (getattr(settings, "AWS_STORAGE_BUCKET_NAME", "") or "").strip()
    region = (getattr(settings, "AWS_S3_REGION_NAME", "") or "").strip()
    access_key = (getattr(settings, "AWS_ACCESS_KEY_ID", "") or "").strip()
    secret_key = (getattr(settings, "AWS_SECRET_ACCESS_KEY", "") or "").strip()
    if not bucket or not region or not access_key or not secret_key:
        raise S3UploadError(
            "AWS S3 credentials are incomplete. Ensure AWS_ACCESS_KEY_ID, AWS_SECRET_ACCESS_KEY, "
            "AWS_STORAGE_BUCKET_NAME, and AWS_S3_REGION_NAME are configured."
        )
    return bucket, region, access_key, secret_key


def build_s3_public_url(bucket, region, key):
    clean_key = key.lstrip("/")
    return f"https://{bucket}.s3.{region}.amazonaws.com/{clean_key}"


def _normalize_content_type(content_type, filename=""):
    ct = (content_type or "").split(";")[0].strip().lower()
    if ct in ("image/png", "image/jpeg", "image/webp", "image/svg+xml"):
        return ct
    guessed, _ = mimetypes.guess_type(filename or "")
    if guessed in ("image/png", "image/jpeg", "image/webp", "image/svg+xml"):
        return guessed
    return "image/png"


def _extension_for_content_type(content_type, fallback_name=""):
    ext_map = {
        "image/png": ".png",
        "image/jpeg": ".jpg",
        "image/webp": ".webp",
        "image/svg+xml": ".svg",
    }
    if content_type in ext_map:
        return ext_map[content_type]
    if fallback_name and "." in fallback_name:
        return "." + fallback_name.rsplit(".", 1)[-1].lower()[:8]
    return ".png"


def upload_bytes_to_s3(
    data_bytes,
    prefix,
    filename=None,
    content_type="image/png",
):
    """
    Upload raw bytes to S3 under `prefix` and return the public HTTPS S3 URL.
    """
    if not data_bytes:
        raise S3UploadError("Cannot upload empty file bytes to S3.")

    bucket, region, access_key, secret_key = _get_s3_config()
    norm_ct = _normalize_content_type(content_type, filename or "")
    ext = _extension_for_content_type(norm_ct, filename or "")

    clean_prefix = prefix.strip("/")
    safe_stem = ""
    if filename:
        base = filename.rsplit("/", 1)[-1].rsplit(".", 1)[0]
        safe_stem = "".join(c if c.isalnum() or c in ("-", "_") else "_" for c in base)[:48].strip("_")
    unique_part = uuid.uuid4().hex[:10]
    key_name = f"{safe_stem}_{unique_part}{ext}" if safe_stem else f"{unique_part}{ext}"
    key = f"{clean_prefix}/{key_name}" if clean_prefix else key_name

    client = _get_s3_client(region, access_key, secret_key)
    try:
        client.put_object(
            Bucket=bucket,
            Key=key,
            Body=data_bytes,
            ContentType=norm_ct,
            CacheControl=CACHE_CONTROL_IMMUTABLE,
        )
    except (BotoCoreError, ClientError) as exc:
        logger.error("S3 upload failed for key=%s: %s", key, exc, exc_info=True)
        raise S3UploadError(f"Failed to upload asset to S3: {exc}") from exc

    url = build_s3_public_url(bucket, region, key)
    if len(url) > 512:
        raise S3UploadError(f"Generated S3 URL exceeds Qikink 512-char limit ({len(url)} chars).")
    return url


def upload_file_to_s3(file_obj, prefix, content_type=None, filename=None):
    """
    Upload a Django UploadedFile or binary file-like object to S3 and return the public HTTPS URL.
    """
    if hasattr(file_obj, "seek"):
        file_obj.seek(0)
    data_bytes = file_obj.read()
    inferred_name = filename or getattr(file_obj, "name", "") or "asset"
    inferred_ct = content_type or getattr(file_obj, "content_type", "") or ""
    return upload_bytes_to_s3(
        data_bytes=data_bytes,
        prefix=prefix,
        filename=inferred_name,
        content_type=inferred_ct,
    )
