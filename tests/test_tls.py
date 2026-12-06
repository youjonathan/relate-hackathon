"""tls.context(): the system's own certificate trust, checking kept on; assistant._post uses it."""
import ssl

import truststore

from gatekeeper import assistant, tls


def test_context_checks_certificates_and_names():
    ctx = tls.context()
    assert ctx.verify_mode == ssl.CERT_REQUIRED
    assert ctx.check_hostname is True


def test_context_is_truststore_when_importable():
    assert isinstance(tls.context(), truststore.SSLContext)


def test_context_falls_back_to_plain_context(monkeypatch):
    monkeypatch.setitem(__import__("sys").modules, "truststore", None)
    ctx = tls.context()
    assert not isinstance(ctx, truststore.SSLContext)
    assert isinstance(ctx, ssl.SSLContext)
    assert ctx.verify_mode == ssl.CERT_REQUIRED
    assert ctx.check_hostname is True


def test_post_hands_urlopen_the_context(monkeypatch):
    seen = {}

    class Resp:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return b"{}"

    def fake(req, **kw):
        seen.update(kw)
        return Resp()

    monkeypatch.setattr(assistant.urllib.request, "urlopen", fake)
    assert assistant._post("https://example.invalid/x", {}, {"a": 1}) == (200, b"{}")
    assert isinstance(seen["context"], truststore.SSLContext)
    assert seen["context"].check_hostname is True
