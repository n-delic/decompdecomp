"""HTTPS helpers for stdlib urllib requests.

uv's standalone macOS Python verifies HTTPS against /private/etc/ssl/cert.pem,
which can lack issuers present in Mozilla's CA bundle (e.g. developer.arm.com).
Use certifi's CA bundle by default unless the caller explicitly configured
SSL_CERT_FILE or SSL_CERT_DIR.
"""

from __future__ import annotations

import os
import ssl


def ssl_context() -> ssl.SSLContext:
    """Return an SSLContext using certifi unless SSL_CERT_FILE or SSL_CERT_DIR is set."""
    if os.environ.get("SSL_CERT_FILE") or os.environ.get("SSL_CERT_DIR"):
        return ssl.create_default_context()
    try:
        import certifi
    except ImportError:
        return ssl.create_default_context()
    return ssl.create_default_context(cafile=certifi.where())
