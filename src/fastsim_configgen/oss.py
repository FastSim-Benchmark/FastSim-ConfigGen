"""Read-only, direct S3 verification against complete local object copies."""

from __future__ import annotations

import configparser
import hashlib
import hmac
import http.client
import os
import re
import stat
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

DEFAULT_ENDPOINT = "https://s3.cn-north-1.jdcloud-oss.com"
DEFAULT_CREDENTIALS_PATH = Path.home() / ".s3cfg"
_REGION = "cn-north-1"
_CHUNK_BYTES = 1024 * 1024
_REQUEST_TIMEOUT_SECONDS = 30


class ObjectVerificationError(ValueError):
    """An object identity, local copy, or direct bucket read was not verified."""


@dataclass(frozen=True, repr=False)
class _Credentials:
    access_key: str
    secret_key: str
    token: str = ""


class _RejectRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, new_url):
        raise ObjectVerificationError("OSS redirects are forbidden; use the authoritative endpoint")


def _credentials(path: Path) -> _Credentials:
    descriptor: int | None = None
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW)
        metadata = os.fstat(descriptor)
        if not stat.S_ISREG(metadata.st_mode) or stat.S_IMODE(metadata.st_mode) != 0o600:
            raise ObjectVerificationError("OSS credentials must be a regular file with permissions 0600")
        parser = configparser.ConfigParser(interpolation=None)
        with os.fdopen(descriptor, encoding="utf-8") as stream:
            descriptor = None
            parser.read_file(stream)
        section = parser["default"]
        access_key = section.get("access_key", "").strip()
        secret_key = section.get("secret_key", "").strip()
        token = section.get("access_token", "").strip()
        if (
            not access_key
            or not secret_key
            or any(ord(c) < 33 or ord(c) > 126 for c in access_key + secret_key + token)
        ):
            raise ObjectVerificationError("OSS credentials are missing or malformed")
        return _Credentials(access_key, secret_key, token)
    except (OSError, UnicodeError, configparser.Error, KeyError):
        raise ObjectVerificationError("OSS credentials could not be read securely") from None
    finally:
        if descriptor is not None:
            os.close(descriptor)


def _endpoint(value: str) -> str:
    try:
        parsed = urllib.parse.urlsplit(value)
        if (
            parsed.scheme != "https"
            or not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
            or parsed.path not in {"", "/"}
            or parsed.query
            or parsed.fragment
            or any(c.isspace() or ord(c) < 32 for c in value)
        ):
            raise ValueError
        parsed.netloc.encode("ascii")
        _ = parsed.port
    except (AttributeError, TypeError, UnicodeError, ValueError):
        raise ObjectVerificationError(
            "OSS endpoint must be an HTTPS origin without credentials, path, or query"
        ) from None
    return f"https://{parsed.netloc}"


def _object(value: Any, index: int) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ObjectVerificationError(f"OSS object {index} must be a mapping")
    bucket, key, digest = (value.get(name) for name in ("bucket", "key", "sha256"))
    version = value.get("version_id")
    local_path = value.get("local_path")
    if not isinstance(bucket, str) or not re.fullmatch(r"[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]", bucket):
        raise ObjectVerificationError(f"OSS object {index} needs an explicit valid bucket")
    if not isinstance(key, str) or not key or any(ord(c) < 32 or ord(c) == 127 for c in key):
        raise ObjectVerificationError(f"OSS object {index} needs an explicit nonempty key")
    if not isinstance(digest, str) or not re.fullmatch(r"[a-fA-F0-9]{64}", digest):
        raise ObjectVerificationError(f"OSS object {index} needs a SHA-256 digest")
    if version is not None and (
        not isinstance(version, str) or not version or any(ord(c) < 32 or ord(c) == 127 for c in version)
    ):
        raise ObjectVerificationError(f"OSS object {index} has an invalid version_id")
    try:
        key.encode("utf-8")
        if version is not None:
            version.encode("utf-8")
    except UnicodeError:
        raise ObjectVerificationError(f"OSS object {index} identity is not valid UTF-8") from None
    if not isinstance(local_path, (str, Path)) or not Path(local_path).is_absolute():
        raise ObjectVerificationError(f"OSS object {index} needs an absolute local_path")
    return {
        "local_path": str(Path(local_path)),
        "bucket": bucket,
        "key": key,
        "sha256": digest.lower(),
        "version_id": version,
    }


def _hash_stream(stream: Any) -> tuple[str, int]:
    digest = hashlib.sha256()
    byte_count = 0
    while block := stream.read(_CHUNK_BYTES):
        digest.update(block)
        byte_count += len(block)
    return digest.hexdigest(), byte_count


def _signed_request(endpoint: str, item: dict[str, Any], credentials: _Credentials) -> urllib.request.Request:
    timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    date = timestamp[:8]
    uri = "/" + item["bucket"] + "/" + urllib.parse.quote(item["key"], safe="/-_.~")
    query = ""
    if item["version_id"] is not None:
        query = "versionId=" + urllib.parse.quote(item["version_id"], safe="-_.~")
    empty_payload = hashlib.sha256(b"").hexdigest()
    headers = {
        "host": urllib.parse.urlsplit(endpoint).netloc,
        "x-amz-content-sha256": empty_payload,
        "x-amz-date": timestamp,
    }
    if credentials.token:
        headers["x-amz-security-token"] = credentials.token
    signed_headers = ";".join(sorted(headers))
    canonical_headers = "".join(f"{name}:{headers[name]}\n" for name in sorted(headers))
    canonical_request = f"GET\n{uri}\n{query}\n{canonical_headers}\n{signed_headers}\n{empty_payload}"
    scope = f"{date}/{_REGION}/s3/aws4_request"
    string_to_sign = "\n".join(
        ("AWS4-HMAC-SHA256", timestamp, scope, hashlib.sha256(canonical_request.encode()).hexdigest())
    )
    signing_key = ("AWS4" + credentials.secret_key).encode()
    for value in (date, _REGION, "s3", "aws4_request"):
        signing_key = hmac.new(signing_key, value.encode(), hashlib.sha256).digest()
    signature = hmac.new(signing_key, string_to_sign.encode(), hashlib.sha256).hexdigest()
    headers["authorization"] = (
        f"AWS4-HMAC-SHA256 Credential={credentials.access_key}/{scope}, "
        f"SignedHeaders={signed_headers}, Signature={signature}"
    )
    url = endpoint + uri + ("?" + query if query else "")
    return urllib.request.Request(url, headers=headers, method="GET")


def verify_objects(
    objects: list[dict],
    *,
    credentials_path: Path = DEFAULT_CREDENTIALS_PATH,
    endpoint: str = DEFAULT_ENDPOINT,
) -> dict:
    """Verify every local file and signed, direct bucket GET against its digest.

    This client ignores all environment proxy settings and rejects every redirect.
    It starts no subprocesses and does not change the caller's environment. Object
    data is streamed without persisting a second copy. Errors contain no response
    body, credentials, authentication headers, or underlying network exception.
    """
    if not isinstance(objects, list) or not objects:
        raise ObjectVerificationError("At least one explicit OSS object is required")
    items = [_object(value, index) for index, value in enumerate(objects)]
    origin = _endpoint(endpoint)
    credentials = _credentials(Path(credentials_path))
    # ProxyHandler({}) also ignores lowercase proxies, ALL_PROXY, and SDK config;
    # urllib uses no SDK and does not spawn a process with inherited proxy state.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _RejectRedirects())
    verified: list[dict[str, Any]] = []
    total_bytes = 0
    for item in items:
        identity = f"{item['bucket']}/{item['key']}"
        try:
            descriptor = os.open(item["local_path"], os.O_RDONLY | os.O_CLOEXEC | os.O_NONBLOCK)
            with os.fdopen(descriptor, "rb") as local:
                if not stat.S_ISREG(os.fstat(local.fileno()).st_mode):
                    raise ObjectVerificationError(f"Local OSS copy is not a regular file: {identity}")
                local_digest, local_bytes = _hash_stream(local)
        except ObjectVerificationError:
            raise
        except (OSError, ValueError):
            raise ObjectVerificationError(f"Local OSS copy is unavailable: {identity}") from None
        if local_digest != item["sha256"]:
            raise ObjectVerificationError(f"Local OSS SHA-256 mismatch: {identity}")
        request = _signed_request(origin, item, credentials)
        try:
            with opener.open(request, timeout=_REQUEST_TIMEOUT_SECONDS) as response:
                if response.status != 200:
                    raise ObjectVerificationError(f"OSS GET returned HTTP {response.status}: {identity}")
                actual_version = response.headers.get("x-amz-version-id")
                if item["version_id"] is not None and actual_version != item["version_id"]:
                    raise ObjectVerificationError(f"OSS version_id mismatch: {identity}")
                remote_digest, remote_bytes = _hash_stream(response)
                content_length = response.headers.get("Content-Length")
                if content_length is not None and (not content_length.isdigit() or int(content_length) != remote_bytes):
                    raise ObjectVerificationError(f"OSS response length mismatch: {identity}")
        except urllib.error.HTTPError as exc:
            status_code = exc.code
            exc.close()
            raise ObjectVerificationError(f"OSS GET returned HTTP {status_code}: {identity}") from None
        except ObjectVerificationError:
            raise
        except (OSError, ValueError, urllib.error.URLError, http.client.HTTPException):
            raise ObjectVerificationError(f"Direct OSS GET failed: {identity}") from None
        if remote_digest != item["sha256"] or remote_bytes != local_bytes:
            raise ObjectVerificationError(f"OSS SHA-256 mismatch: {identity}")
        verified.append({**item, "version_id": actual_version, "bytes": remote_bytes})
        total_bytes += remote_bytes
    return {"verified": True, "objects": verified, "total_bytes": total_bytes}
