"""Cloudinary media storage (event posters, organiser avatars, community images).

Uploads happen on the server with the official Cloudinary Python SDK, which
signs every request with the API secret. The browser never receives the secret
and no unsigned upload preset is needed.

Validation happens before the SDK is called: bytes only, an allowed image type,
a size limit and a magic-byte check so a renamed executable cannot be stored.
"""

from __future__ import annotations

import logging

from app.core.config import get_settings
from app.core.exceptions import AppError, BadRequestError


logger = logging.getLogger(__name__)

ALLOWED_IMAGE_TYPES = {
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
}

MEDIA_FOLDERS = {
    "events": "events",
    "organisers": "organisers",
    "community": "community",
}


class MediaNotConfiguredError(AppError):
    """Cloudinary credentials are missing for this environment."""

    status_code = 503
    default_message = "Image storage is not configured for this environment."


class MediaStorageError(AppError):
    """Cloudinary could not store or remove the image."""

    status_code = 502
    default_message = "The image could not be stored. Please try again."


def is_configured() -> bool:
    settings = get_settings()

    return bool(
        settings.cloudinary_cloud_name
        and settings.cloudinary_api_key
        and settings.cloudinary_api_secret
    )


def folder_for(kind: str) -> str:
    """Return the Cloudinary folder for one kind of media."""
    root = get_settings().cloudinary_folder.strip("/") or "gatetix"
    sub = MEDIA_FOLDERS.get(kind, kind.strip("/"))

    return f"{root}/{sub}"


def detect_image_type(data: bytes) -> str | None:
    """Return the image MIME type detected from the file's magic bytes."""
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"

    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"

    if len(data) > 12 and data[0:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"

    return None


def validate_image(data: bytes, content_type: str | None) -> str:
    """Validate an upload and return its detected MIME type."""
    settings = get_settings()

    if not data:
        raise BadRequestError("The uploaded image is empty")

    if len(data) > settings.media_max_upload_bytes:
        limit_mb = settings.media_max_upload_bytes / (1024 * 1024)
        raise BadRequestError(
            f"Images must be smaller than {limit_mb:.0f} MB"
        )

    detected = detect_image_type(data)

    if detected is None:
        raise BadRequestError("Upload a JPEG, PNG or WebP image")

    declared = (content_type or "").split(";")[0].strip().lower()

    if declared and declared not in ALLOWED_IMAGE_TYPES:
        raise BadRequestError("Upload a JPEG, PNG or WebP image")

    if declared and declared != detected:
        raise BadRequestError(
            "The file contents do not match the declared image type"
        )

    return detected


def _configure() -> None:
    settings = get_settings()

    if not is_configured():
        raise MediaNotConfiguredError()

    try:
        import cloudinary
    except ImportError:  # pragma: no cover - dependency is in requirements
        logger.exception("The Cloudinary SDK is not installed")
        raise MediaNotConfiguredError() from None

    cloudinary.config(
        cloud_name=settings.cloudinary_cloud_name,
        api_key=settings.cloudinary_api_key,
        api_secret=settings.cloudinary_api_secret,
        secure=True,
    )


def upload_image(
    data: bytes,
    *,
    content_type: str | None,
    kind: str,
    public_id: str,
) -> dict[str, str]:
    """Upload a validated image and return its secure URL and public ID."""
    validate_image(data, content_type)
    _configure()

    import cloudinary.uploader

    try:
        result = cloudinary.uploader.upload(
            data,
            folder=folder_for(kind),
            public_id=public_id,
            resource_type="image",
            overwrite=True,
            invalidate=True,
        )
    except Exception:
        logger.exception("Cloudinary upload failed for %s", kind)
        raise MediaStorageError() from None

    url = result.get("secure_url") or result.get("url")
    stored_id = result.get("public_id")

    if not url or not stored_id:
        raise MediaStorageError()

    return {"url": str(url), "public_id": str(stored_id)}


def delete_image(public_id: str | None) -> None:
    """Delete an image, ignoring images that no longer exist."""
    if not public_id:
        return

    _configure()

    import cloudinary.uploader

    try:
        cloudinary.uploader.destroy(
            public_id,
            resource_type="image",
            invalidate=True,
        )
    except Exception:
        # A leftover file must never block the database change that removed
        # its reference, but it is logged for follow-up.
        logger.exception("Cloudinary delete failed for %s", public_id)
