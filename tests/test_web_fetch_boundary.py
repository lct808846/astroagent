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


def _dns_answers(*addresses):
    return [
        (socket.AF_INET6 if ":" in ip else socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 443))
        for ip in addresses
    ]


def test_fake_proxy_dns_uses_independent_public_resolution_and_pins_real_ip(monkeypatch):
    import ipaddress

    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        Mock(
            return_value=_dns_answers(
                "198.18.4.176",
                "2001:2::32c",
            )
        ),
    )
    fallback = Mock(return_value=[ipaddress.ip_address("94.130.142.35")])
    monkeypatch.setattr("astroagent.web_search._public_doh_addresses", fallback)
    target, error = _resolve_public_http_target("https://api.open-meteo.com/v1/forecast")
    assert not error and target[-1] == "94.130.142.35"
    fallback.assert_called_once_with("api.open-meteo.com")
    opener = Mock()
    monkeypatch.setattr(socket, "create_connection", opener)
    conn = _pinned_http_connection(*target, 1)
    conn._create_connection(("api.open-meteo.com", 443), 1)
    opener.assert_called_once_with(("94.130.142.35", 443), 1)


def test_no_public_resolution_fallback_for_internal_mixed_or_literal_addresses(monkeypatch):
    public = Mock(side_effect=AssertionError("must not contact external DNS"))
    monkeypatch.setattr("astroagent.web_search._public_doh_addresses", public)
    for addresses in [
        ("198.18.4.176", "192.168.1.1"),
        ("198.18.4.176", "8.8.8.8"),
        ("10.0.0.1",),
        ("169.254.169.254",),
        ("::1",),
    ]:
        monkeypatch.setattr(socket, "getaddrinfo", Mock(return_value=_dns_answers(*addresses)))
        assert _resolve_public_http_target("https://example.com/")[0] is None
    for host in ("198.18.4.176", "127.0.0.1", "192.168.1.67", "169.254.169.254", "a.internal"):
        assert _resolve_public_http_target("https://" + host + "/")[0] is None
    public.assert_not_called()


def test_trusted_fallback_cannot_allow_private_mixed_or_multicast_target(monkeypatch):
    import ipaddress

    monkeypatch.setattr(socket, "getaddrinfo", Mock(return_value=_dns_answers("198.18.4.176")))
    for response in [[], ["192.168.1.1"], ["8.8.8.8", "127.0.0.1"], ["224.0.0.3"], ["198.18.0.1"]]:
        monkeypatch.setattr(
            "astroagent.web_search._public_doh_addresses",
            Mock(return_value=[ipaddress.ip_address(it) for it in response]),
        )
        assert _resolve_public_http_target("https://example.com/")[0] is None
