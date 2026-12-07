"""Tests for decompnet.https SSL context selection."""

from __future__ import annotations

import io
import ssl

import certifi

from decompnet import https, toolchains


def test_ssl_context_uses_certifi_by_default(monkeypatch):
    monkeypatch.delenv("SSL_CERT_FILE", raising=False)
    monkeypatch.delenv("SSL_CERT_DIR", raising=False)
    seen = {}

    def fake_context(*, cafile=None):
        seen["cafile"] = cafile
        return ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)

    monkeypatch.setattr(ssl, "create_default_context", fake_context)
    ctx = https.ssl_context()
    assert isinstance(ctx, ssl.SSLContext)
    assert seen["cafile"] == certifi.where()


def test_ssl_context_respects_ssl_cert_file_env(monkeypatch):
    monkeypatch.setenv("SSL_CERT_FILE", "/custom/ca.pem")
    monkeypatch.delenv("SSL_CERT_DIR", raising=False)
    seen = {}

    def fake_context(*, cafile=None):
        seen["cafile"] = cafile
        return ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)

    monkeypatch.setattr(ssl, "create_default_context", fake_context)
    https.ssl_context()
    assert seen["cafile"] is None


def test_toolchains_download_passes_ssl_context(tmp_path, monkeypatch):
    seen = {}

    def fake_urlopen(req, timeout=None, context=None):
        seen["url"] = req.full_url
        seen["context"] = context
        return io.BytesIO(b"payload")

    monkeypatch.setattr(toolchains.urllib.request, "urlopen", fake_urlopen)
    dest = tmp_path / "archive.tar.xz"
    toolchains._download("https://developer.arm.com/example.tar.xz", dest, lambda _msg: None)
    assert dest.read_bytes() == b"payload"
    assert isinstance(seen["context"], ssl.SSLContext)
