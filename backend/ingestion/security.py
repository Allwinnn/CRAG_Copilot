import ipaddress
import socket
from urllib.parse import urlparse

from fastapi import Header, HTTPException

from config import settings

SUPPORTED_EXTENSIONS = frozenset({".pdf", ".docx", ".pptx", ".xlsx", ".csv", ".md", ".txt", ".json"})


def _is_disallowed_ip(ip_str: str) -> bool:
    addr = ipaddress.ip_address(ip_str)
    return (
        addr.is_private
        or addr.is_loopback
        or addr.is_link_local
        or addr.is_multicast
        or addr.is_reserved
        or addr.is_unspecified
    )


def validate_external_url(url: str) -> str:
    """Validate URL scheme and block private/loopback/metadata IPs (SSRF protection)."""
    parsed = urlparse(url.strip())
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("URL must use http or https and include a valid hostname.")

    if settings.allow_private_urls:
        return url.strip()

    hostname = parsed.hostname
    try:
        # Check literal IP first
        if _is_disallowed_ip(hostname):
            raise ValueError(f"Blocked private or internal IP address: {hostname}")
        return url.strip()
    except ValueError as exc:
        if "Blocked private" in str(exc):
            raise

    try:
        addr_info = socket.getaddrinfo(hostname, parsed.port or (443 if parsed.scheme == "https" else 80))
    except socket.gaierror as exc:
        raise ValueError(f"Could not resolve hostname '{hostname}': {exc}") from exc

    for entry in addr_info:
        ip_str = entry[4][0]
        # Strip IPv6 scope ID if present
        ip_clean = ip_str.split("%")[0]
        if _is_disallowed_ip(ip_clean):
            raise ValueError(f"Blocked private or internal IP resolved for '{hostname}': {ip_clean}")

    return url.strip()


def validate_connector_host(host: str) -> str:
    """Reject empty or cloud metadata hosts for remote Chroma connectors."""
    cleaned = host.strip()
    if not cleaned:
        raise ValueError("Connector host cannot be empty.")
    try:
        addr = ipaddress.ip_address(cleaned)
        if addr.is_link_local or addr.is_unspecified:
            raise ValueError(f"Blocked disallowed connector host IP: {cleaned}")
    except ValueError as exc:
        if "Blocked disallowed" in str(exc):
            raise
    return cleaned


async def require_api_key(
    x_api_key: str | None = Header(default=None),
    authorization: str | None = Header(default=None),
):
    """Enforce APP_API_KEY on protected endpoints only when configured."""
    expected = settings.app_api_key.strip()
    if not expected:
        return

    token = x_api_key
    if not token and authorization and authorization.lower().startswith("bearer "):
        token = authorization[7:].strip()

    if token != expected:
        raise HTTPException(status_code=401, detail="Invalid or missing API key")
