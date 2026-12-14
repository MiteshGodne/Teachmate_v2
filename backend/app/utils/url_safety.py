"""SSRF protection: only let the server fetch genuinely public web addresses."""
import ipaddress
import socket
from urllib.parse import urlparse

from ..errors import PipelineError


def assert_public_url(url: str) -> str:
    url = (url or "").strip()
    if not url or len(url) > 2000:
        raise PipelineError("Enter a valid web address.")
    p = urlparse(url)
    if p.scheme not in ("http", "https") or not p.hostname:
        raise PipelineError("Enter a valid http:// or https:// address.")
    if p.username or p.password:
        raise PipelineError("Addresses with a username or password aren't allowed.")
    try:
        port = p.port
    except ValueError:
        raise PipelineError("Enter a valid web address.")
    if port not in (None, 80, 443):
        raise PipelineError("Only standard web ports (80 and 443) are allowed.")

    try:
        infos = socket.getaddrinfo(p.hostname, port or (443 if p.scheme == "https" else 80),
                                   type=socket.SOCK_STREAM)
    except socket.gaierror:
        raise PipelineError("Could not find that website.")
    for info in infos:
        ip = ipaddress.ip_address(info[4][0].split("%")[0])
        if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
            ip = ip.ipv4_mapped
        if not ip.is_global:                          # loopback, private, link-local, reserved...
            raise PipelineError("That address points to a private or internal network, which isn't allowed.")
    return url
