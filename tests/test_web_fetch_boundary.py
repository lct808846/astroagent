"""Offline checks for public HTTP address validation and connection pinning."""

import socket
from unittest.mock import Mock

from astroagent.web_search import _pinned_http_connection, _resolve_public_http_target


def test_only_uses_validated_numeric_address_and_retains_tls_hostname(monkeypatch):
    host = "example.com"
    address = "8.8.8.8"  # No network request is made; the socket is mocked.
    resolver = Mock(return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, 443))])
    open_socket = Mock()
    monkeypatch.setattr(socket, "getaddrinfo", resolver)
    monkeypatch.setattr(socket, "create_connection", open_socket)
    target, error = _resolve_public_http_target(f"https://{host}/")
    assert error is None and target is not None
    connection = _pinned_http_connection(*target, 1.0)
    assert connection.host == host
    connection._create_connection((host, 443), 1.0)
    open_socket.assert_called_once_with((address, 443), 1.0)
    resolver.assert_called_once()


def test_non_public_resolution_is_rejected(monkeypatch):
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        Mock(return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.1", 443))]),
    )
    target, error = _resolve_public_http_target("https://example.com/")
    assert target is None
    assert error


def test_malformed_or_credentialed_urls_are_rejected():
    for url in ("file:///tmp/example", "https://username@example.com/", "https://example.com:no"):
        target, error = _resolve_public_http_target(url)
        assert target is None and error
