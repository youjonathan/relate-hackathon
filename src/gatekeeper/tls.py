"""The certificate trust for requests to outside addresses.

The python.org build of Python ships with no trusted certificates, so an `https://` request with its
default context fails with "unable to get local issuer certificate". `truststore` gives a context that
uses the operating system's own trust, as the browser and `curl` do; without it the plain default
context is used. Certificate checking and host-name checking stay on either way.
"""
import ssl


def context() -> ssl.SSLContext:
    try:
        import truststore
    except ImportError:
        return ssl.create_default_context()
    return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
