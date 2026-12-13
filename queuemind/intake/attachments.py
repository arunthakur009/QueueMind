"""Safe attachment metadata validation (no file content execution or storage)."""

import ipaddress
import re
from pathlib import PurePosixPath
from typing import Any
from urllib.parse import urlparse

from queuemind.config import Settings
from queuemind.intake.errors import IntakeValidationError

_EXTENSION_TO_MIMES: dict[str, frozenset[str]] = {
    ".pdf": frozenset({"application/pdf"}),
    ".png": frozenset({"image/png"}),
    ".jpg": frozenset({"image/jpeg"}),
    ".jpeg": frozenset({"image/jpeg"}),
    ".txt": frozenset({"text/plain"}),
}

_FORBIDDEN_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".exe",
        ".sh",
        ".bash",
        ".bat",
        ".cmd",
        ".ps1",
        ".js",
        ".mjs",
        ".cjs",
        ".html",
        ".htm",
        ".svg",
        ".php",
        ".py",
        ".rb",
        ".dll",
        ".jar",
        ".msi",
        ".vbs",
        ".zip",
        ".tar",
        ".gz",
        ".tgz",
        ".bz2",
        ".xz",
        ".rar",
        ".7z",
        ".iso",
        ".dmg",
        ".cab",
        ".apk",
    }
)

_SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")
_UNICODE_PATH_DANGER = re.compile(r"[\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069\u2215\uff0f\uff3c]")
_LOCAL_HOSTNAMES = frozenset({"localhost", "localhost.localdomain"})


def _validate_filename(raw_name: Any) -> tuple[str, str]:
    if not isinstance(raw_name, str) or not raw_name.strip():
        raise IntakeValidationError("Attachment filename must be a non-empty string.")
    name = raw_name.strip()
    if len(name) > 200:
        raise IntakeValidationError("Attachment filename exceeds maximum length (200 chars).")
    lower_name = name.lower()
    if (
        "/" in name
        or "\\" in name
        or ":" in name
        or ".." in name
        or "%2e" in lower_name
        or "%2f" in lower_name
        or "%5c" in lower_name
        or "%00" in lower_name
        or "%25" in lower_name
        or _UNICODE_PATH_DANGER.search(name)
    ):
        raise IntakeValidationError(
            "Attachment filename contains invalid path or control characters."
        )
    if name.startswith("."):
        raise IntakeValidationError("Hidden filenames starting with '.' are not allowed.")

    posix = PurePosixPath(name)
    if not posix.stem.strip():
        raise IntakeValidationError("Attachment filename must have a non-empty base name.")

    suffixes = [s.lower() for s in posix.suffixes]
    if not suffixes:
        raise IntakeValidationError("Attachment filename must include a valid file extension.")
    for ext_part in suffixes:
        if ext_part in _FORBIDDEN_EXTENSIONS:
            raise IntakeValidationError(
                f"Unsupported or unsafe attachment extension '{ext_part}'."
            )
    if len(suffixes) > 1:
        # Prevent deceptive double extensions such as doc.png.pdf or doc.unknown.pdf
        for earlier in suffixes[:-1]:
            if earlier in _EXTENSION_TO_MIMES or earlier in _FORBIDDEN_EXTENSIONS:
                raise IntakeValidationError(
                    "Double attachment extensions are not permitted."
                )

    suffix = suffixes[-1]
    if suffix not in _EXTENSION_TO_MIMES:
        raise IntakeValidationError(f"Unsupported or unsafe attachment extension '{suffix}'.")
    return posix.name, suffix


def _validate_storage_ref(raw_ref: Any) -> str | None:
    if raw_ref is None:
        return None
    if not isinstance(raw_ref, str) or not raw_ref.strip() or len(raw_ref.strip()) > 512:
        raise IntakeValidationError("Attachment storage_ref must be a non-empty short string.")
    cleaned_ref = raw_ref.strip()
    if _UNICODE_PATH_DANGER.search(cleaned_ref):
        raise IntakeValidationError("Attachment storage_ref contains unsafe control characters.")

    lowered = cleaned_ref.lower()
    if lowered.startswith(("javascript:", "data:", "file:", "ftp:", "gopher:", "smb:")):
        raise IntakeValidationError("Unsafe attachment reference scheme rejected.")

    if "://" in cleaned_ref or lowered.startswith("http:"):
        parsed = urlparse(cleaned_ref)
        scheme = (parsed.scheme or "").lower()
        if scheme not in {"https", "s3"}:
            raise IntakeValidationError(
                "Attachment URL references must use 'https://' or 's3://' "
                "(no insecure/internal schemes)."
            )
        if parsed.username or parsed.password:
            raise IntakeValidationError("Attachment URL references must not embed credentials.")
        host = (parsed.hostname or "").strip().lower()
        if not host:
            raise IntakeValidationError("Malformed attachment URL missing host.")
        if (
            host in _LOCAL_HOSTNAMES
            or host.endswith(".localhost")
            or host.endswith(".local")
            or host.endswith(".internal")
            or host.endswith(".arpa")
        ):
            raise IntakeValidationError("Private or internal attachment URL hosts are rejected.")
        try:
            ip = ipaddress.ip_address(host.strip("[]"))
        except ValueError:
            ip = None
        if ip is not None and (
            ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_multicast
            or ip.is_reserved
            or ip.is_unspecified
        ):
            raise IntakeValidationError(
                "Private, loopback, or link-local IP attachment URLs rejected."
            )

    return cleaned_ref


def validate_and_normalize_attachments(
    raw_attachments: Any,
    *,
    settings: Settings,
) -> list[dict[str, Any]]:
    """Validate inbound attachment metadata without accepting raw binaries or SSRF URLs."""
    if raw_attachments is None:
        return []
    if not isinstance(raw_attachments, list):
        raise IntakeValidationError("Attachments field must be a list of metadata objects.")
    if len(raw_attachments) > settings.intake_max_attachments:
        raise IntakeValidationError(
            f"Attachment count exceeds maximum allowed ({settings.intake_max_attachments})."
        )

    allowed_mimes = {
        m.strip().lower() for m in settings.intake_allowed_attachment_mimes if m.strip()
    }
    normalized: list[dict[str, Any]] = []

    for item in raw_attachments:
        if not isinstance(item, dict):
            raise IntakeValidationError("Each attachment entry must be an object.")

        filename, ext = _validate_filename(item.get("filename") or item.get("name"))
        expected_mimes = _EXTENSION_TO_MIMES[ext]

        # Reject binary blobs / unvalidated inline content from external webhooks
        if any(k in item for k in ("content", "content_bytes", "data_base64", "raw_bytes")):
            raise IntakeValidationError(
                "Inline binary attachment payloads are rejected; "
                "pass validated storage metadata only."
            )

        raw_mime = item.get("content_type") or item.get("mime_type")
        declared_mime: str | None = None
        if raw_mime is not None:
            if not isinstance(raw_mime, str) or not raw_mime.strip():
                raise IntakeValidationError("Attachment MIME type must be a non-empty string.")
            declared_mime = raw_mime.split(";")[0].strip().lower()
            if declared_mime not in expected_mimes:
                raise IntakeValidationError(
                    f"Declared MIME type '{declared_mime}' does not match extension '{ext}'."
                )

        canonical_mime = declared_mime or next(iter(expected_mimes))
        if canonical_mime not in allowed_mimes:
            raise IntakeValidationError(
                f"Attachment MIME type '{canonical_mime}' is not permitted by configuration."
            )

        raw_size = item.get("size_bytes")
        if raw_size is not None:
            if (
                isinstance(raw_size, bool)
                or not isinstance(raw_size, int)
                or raw_size < 0
                or raw_size > settings.intake_max_attachment_bytes
            ):
                raise IntakeValidationError(
                    "Attachment size_bytes must be between 0 and "
                    f"{settings.intake_max_attachment_bytes}."
                )
        size_bytes = raw_size if isinstance(raw_size, int) else 0

        raw_sha = item.get("sha256")
        sha256_val: str | None = None
        if raw_sha is not None:
            if not isinstance(raw_sha, str) or not _SHA256_RE.fullmatch(raw_sha.strip()):
                raise IntakeValidationError("Attachment sha256 must be a 64-character hex digest.")
            sha256_val = raw_sha.strip().lower()

        storage_ref = _validate_storage_ref(item.get("storage_ref") or item.get("external_url"))

        doc_type = "document"
        if item.get("type") == "legal_notice" and ext == ".pdf":
            doc_type = "legal_notice"

        entry: dict[str, Any] = {
            "filename": filename,
            "safe_extension": ext,
            "content_type": canonical_mime,
            "declared_mime_type": declared_mime,
            "size_bytes": size_bytes,
            "type": doc_type,
            "content_supplied": False,
            "intake_validated": True,
            "outbound_fetch_disabled": True,
        }
        if sha256_val is not None:
            entry["sha256"] = sha256_val
        if storage_ref is not None:
            entry["storage_ref"] = storage_ref
        normalized.append(entry)

    return normalized
