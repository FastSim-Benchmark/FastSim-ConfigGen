"""Synthetic-only tests: no project assets, configured secrets, or network reads."""

from __future__ import annotations

import hashlib
import http.client
import io
import json
import urllib.error
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

import pytest

from fastsim_configgen import oss


class Response(io.BytesIO):
    def __init__(self, data=b"synthetic object", *, version="revision-1", status=200, headers=None):
        super().__init__(data)
        self.status = status
        self.headers = {"Content-Length": str(len(data))}
        if version is not None:
            self.headers["x-amz-version-id"] = version
        self.headers.update(headers or {})
        self.read_sizes = []

    def read(self, size=-1):
        self.read_sizes.append(size)
        return super().read(size)


@pytest.fixture
def inputs(tmp_path):
    credentials = tmp_path / "s3cfg"
    credentials.write_text("[default]\naccess_key = SYNTHETIC_ACCESS\nsecret_key = SYNTHETIC_SECRET\n")
    credentials.chmod(0o600)
    local = tmp_path / "local.bin"
    local.write_bytes(b"synthetic object")
    item = {
        "local_path": str(local),
        "bucket": "synthetic-bucket",
        "key": "folder/a b+中文.bin",
        "sha256": hashlib.sha256(local.read_bytes()).hexdigest(),
        "version_id": "revision-1",
    }
    return credentials, item


@pytest.fixture(autouse=True)
def forbid_real_network(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("This test must replace the opener; network access is forbidden")

    monkeypatch.setattr(urllib.request.OpenerDirector, "open", forbidden)


def fake_opener(monkeypatch, response=None, failure=None):
    captured = {"requests": []}

    class Opener:
        def open(self, request, *, timeout):
            captured["requests"].append((request, timeout))
            if failure is not None:
                raise failure
            return response if response is not None else Response()

    def build(*handlers):
        captured["handlers"] = handlers
        return Opener()

    monkeypatch.setattr(urllib.request, "build_opener", build)
    return captured


def test_verified_object_streams_directly_and_summary_has_no_credentials(monkeypatch, inputs):
    credentials, item = inputs
    response = Response()
    captured = fake_opener(monkeypatch, response)
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        monkeypatch.setenv(name, "http://unreachable-proxy.invalid:1")
    result = oss.verify_objects([item], credentials_path=credentials)

    assert result == {"verified": True, "objects": [{**item, "bytes": 16}], "total_bytes": 16}
    request, timeout = captured["requests"][0]
    assert request.get_method() == "GET"
    assert request.full_url == (
        oss.DEFAULT_ENDPOINT + "/synthetic-bucket/folder/a%20b%2B%E4%B8%AD%E6%96%87.bin?versionId=revision-1"
    )
    assert timeout == 30
    assert any(
        isinstance(handler, urllib.request.ProxyHandler) and handler.proxies == {} for handler in captured["handlers"]
    )
    assert any(isinstance(handler, oss._RejectRedirects) for handler in captured["handlers"])
    assert response.read_sizes and all(size == 1024 * 1024 for size in response.read_sizes)
    assert "SYNTHETIC" not in json.dumps(result)
    assert "authorization" not in json.dumps(result).lower()
    import os

    assert os.environ["HTTPS_PROXY"] == "http://unreachable-proxy.invalid:1"


def test_sigv4_matches_independent_s3_signer_vector(monkeypatch):
    class FrozenDateTime:
        @staticmethod
        def now(tz):
            assert tz is UTC
            return datetime(2013, 5, 24, tzinfo=UTC)

    monkeypatch.setattr(oss, "datetime", FrozenDateTime)
    monkeypatch.setattr(oss, "_REGION", "us-east-1")
    item = {"bucket": "examplebucket", "key": "test.txt", "version_id": None}
    credentials = oss._Credentials("AKIAIOSFODNN7EXAMPLE", "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY")
    request = oss._signed_request("https://s3.amazonaws.com", item, credentials)
    # Cross-checked with botocore.auth.S3SigV4Auth; botocore is not a test dependency.
    assert request.get_header("Authorization") == (
        "AWS4-HMAC-SHA256 Credential=AKIAIOSFODNN7EXAMPLE/20130524/us-east-1/s3/aws4_request, "
        "SignedHeaders=host;x-amz-content-sha256;x-amz-date, "
        "Signature=0fcb291c4b47980ad34dd9a29532ceae67b48e45de3d6054873b430740567ec2"
    )


@pytest.mark.parametrize("mode", [0o644, 0o400, 0o666])
def test_insecure_credentials_are_rejected(inputs, mode):
    credentials, item = inputs
    credentials.chmod(mode)
    with pytest.raises(oss.ObjectVerificationError, match="0600"):
        oss.verify_objects([item], credentials_path=credentials)


def test_credentials_symlink_and_malformed_content_are_rejected(inputs, tmp_path):
    credentials, item = inputs
    link = tmp_path / "link"
    link.symlink_to(credentials)
    with pytest.raises(oss.ObjectVerificationError, match="securely"):
        oss.verify_objects([item], credentials_path=link)
    credentials.write_text("SYNTHETIC_SECRET without a section")
    with pytest.raises(oss.ObjectVerificationError, match="securely") as failure:
        oss.verify_objects([item], credentials_path=credentials)
    assert "SYNTHETIC" not in str(failure.value)


@pytest.mark.parametrize(
    "field,value",
    [
        ("bucket", ""),
        ("key", ""),
        ("key", "bad\nkey"),
        ("sha256", "abc"),
        ("version_id", ""),
        ("version_id", 1),
        ("local_path", "relative.bin"),
    ],
)
def test_invalid_object_identity_is_rejected(inputs, field, value):
    credentials, item = inputs
    with pytest.raises(oss.ObjectVerificationError):
        oss.verify_objects([{**item, field: value}], credentials_path=credentials)


@pytest.mark.parametrize(
    "endpoint",
    [
        "http://example.com",
        "https://user:secret@example.com",
        "https://example.com/path",
        "https://example.com?x=1",
        "https://example.com#x",
    ],
)
def test_endpoint_cannot_redirect_or_expose_credentials(inputs, endpoint):
    credentials, item = inputs
    with pytest.raises(oss.ObjectVerificationError, match="HTTPS origin"):
        oss.verify_objects([item], credentials_path=credentials, endpoint=endpoint)


def test_missing_and_mismatched_local_copy_stop_before_network(monkeypatch, inputs):
    credentials, item = inputs
    captured = fake_opener(monkeypatch)
    local = Path(item["local_path"])
    local.write_bytes(b"different")
    with pytest.raises(oss.ObjectVerificationError, match="Local OSS SHA-256 mismatch"):
        oss.verify_objects([item], credentials_path=credentials)
    local.unlink()
    with pytest.raises(oss.ObjectVerificationError, match="unavailable"):
        oss.verify_objects([item], credentials_path=credentials)
    assert captured["requests"] == []


@pytest.mark.parametrize(
    "response,reason",
    [
        (Response(b"different"), "SHA-256 mismatch"),
        (Response(version="other"), "version_id mismatch"),
        (Response(version=None), "version_id mismatch"),
        (Response(status=206), "HTTP 206"),
        (Response(headers={"Content-Length": "1000"}), "length mismatch"),
        (Response(headers={"Content-Length": "not-a-number"}), "length mismatch"),
    ],
)
def test_bucket_response_failures_are_rejected(monkeypatch, inputs, response, reason):
    credentials, item = inputs
    fake_opener(monkeypatch, response)
    with pytest.raises(oss.ObjectVerificationError, match=reason):
        oss.verify_objects([item], credentials_path=credentials)


@pytest.mark.parametrize(
    "failure",
    [
        urllib.error.URLError("SYNTHETIC_SECRET"),
        urllib.error.HTTPError(
            "https://SYNTHETIC_SECRET", 403, "SYNTHETIC_SECRET", {}, io.BytesIO(b"SYNTHETIC_SECRET")
        ),
        http.client.IncompleteRead(b"SYNTHETIC_SECRET", 20),
    ],
)
def test_network_errors_do_not_leak_secrets(monkeypatch, inputs, failure):
    credentials, item = inputs
    fake_opener(monkeypatch, failure=failure)
    with pytest.raises(oss.ObjectVerificationError) as error:
        oss.verify_objects([item], credentials_path=credentials)
    assert "SYNTHETIC" not in str(error.value)
    assert error.value.__suppress_context__


@pytest.mark.parametrize("destination", ["https://foreign.invalid/key", oss.DEFAULT_ENDPOINT + "/other"])
def test_redirects_are_rejected_even_on_same_origin(destination):
    handler = oss._RejectRedirects()
    with pytest.raises(oss.ObjectVerificationError, match="redirects are forbidden"):
        handler.redirect_request(None, None, 302, "redirect", {}, destination)


def test_unversioned_and_empty_objects_are_verified(monkeypatch, inputs):
    credentials, item = inputs
    Path(item["local_path"]).write_bytes(b"")
    item.pop("version_id")
    item["sha256"] = hashlib.sha256(b"").hexdigest()
    captured = fake_opener(monkeypatch, Response(b"", version=None))
    result = oss.verify_objects([item], credentials_path=credentials)
    assert result["total_bytes"] == 0
    assert result["objects"][0]["version_id"] is None
    assert "?" not in captured["requests"][0][0].full_url


def test_empty_inventory_is_not_success(inputs):
    credentials, _ = inputs
    with pytest.raises(oss.ObjectVerificationError, match="At least one"):
        oss.verify_objects([], credentials_path=credentials)


def test_fifo_local_copy_is_rejected_without_waiting_for_a_writer(monkeypatch, inputs):
    import os

    credentials, item = inputs
    local = Path(item["local_path"])
    local.unlink()
    os.mkfifo(local)
    captured = fake_opener(monkeypatch)
    with pytest.raises(oss.ObjectVerificationError, match="not a regular file"):
        oss.verify_objects([item], credentials_path=credentials)
    assert captured["requests"] == []


def test_large_object_uses_bounded_chunks(monkeypatch, inputs):
    credentials, item = inputs
    data = b"x" * (2 * 1024 * 1024 + 5)
    Path(item["local_path"]).write_bytes(data)
    item["sha256"] = hashlib.sha256(data).hexdigest()
    response = Response(data)
    fake_opener(monkeypatch, response)
    result = oss.verify_objects([item], credentials_path=credentials)
    assert result["total_bytes"] == len(data)
    assert len(response.read_sizes) == 4
    assert set(response.read_sizes) == {1024 * 1024}


def test_all_inventory_entries_are_read(monkeypatch, inputs):
    credentials, item = inputs
    captured = fake_opener(monkeypatch)
    result = oss.verify_objects([item, {**item, "key": "another.bin"}], credentials_path=credentials)
    assert len(captured["requests"]) == 2
    assert result["total_bytes"] == 32
    assert [entry["key"] for entry in result["objects"]] == [item["key"], "another.bin"]


def test_optional_session_token_is_signed(monkeypatch, inputs):
    credentials, item = inputs
    credentials.write_text(credentials.read_text() + "access_token = SYNTHETIC_TOKEN\n")
    captured = fake_opener(monkeypatch)
    oss.verify_objects([item], credentials_path=credentials)
    request = captured["requests"][0][0]
    assert request.get_header("X-amz-security-token") == "SYNTHETIC_TOKEN"
    assert "x-amz-security-token" in request.get_header("Authorization")
