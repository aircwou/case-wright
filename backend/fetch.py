"""One safe way to make outbound requests for addresses supplied by users or feeds.
Owned by the network-safety developer.

STUB: the signatures are the contract; the protection is NOT complete yet (it keeps the old
behaviour: only the first address is checked and redirects are not re-checked).
"""
import ipaddress
import socket
from dataclasses import dataclass, field
from urllib.parse import urlparse

import httpx

USER_AGENT = "Mozilla/5.0 (compatible; CasewrightBot/1.0; +case-research)"


class FetchError(Exception):
    """The address was refused or could not be read. The message is safe to show to users."""


@dataclass
class FetchResult:
    url: str                    # final address, after redirects
    status: int
    content: bytes
    headers: dict = field(default_factory=dict)   # lower-case names
    encoding: str = "utf-8"

    @property
    def content_type(self) -> str:
        return self.headers.get("content-type", "")

    @property
    def text(self) -> str:
        return self.content.decode(self.encoding or "utf-8", errors="replace")


def check_url(url: str, *, require_https: bool = False) -> str:
    """Return the address if it may be contacted, otherwise raise FetchError."""
    p = urlparse(url)
    if p.scheme not in (("https",) if require_https else ("http", "https")) or not p.hostname:
        raise FetchError("That web address doesn't look complete. Please paste the full link, starting with https://")
    try:
        infos = socket.getaddrinfo(p.hostname, None)
    except (socket.gaierror, UnicodeError):
        raise FetchError("We couldn't find that website. Please check the link.")
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
            raise FetchError("That address points to a private network and can't be read.")
    return url


def safe_fetch(url: str, *, headers: dict | None = None, timeout: float = 20.0, max_bytes: int = 10_000_000,
               max_redirects: int = 5, require_https: bool = False) -> FetchResult:
    """GET an address. HTTP error statuses are returned, not raised; FetchError covers refused
    addresses, network failures, too many redirects and responses larger than max_bytes."""
    check_url(url, require_https=require_https)
    try:
        r = httpx.get(url, headers={"User-Agent": USER_AGENT, **(headers or {})}, follow_redirects=True,
                      timeout=timeout)
    except httpx.HTTPError as e:
        raise FetchError(f"We couldn't open that page ({e.__class__.__name__}).")
    if len(r.content) > max_bytes:
        raise FetchError("That page is too large to read.")
    return FetchResult(url=str(r.url), status=r.status_code, content=r.content,
                       headers={k.lower(): v for k, v in r.headers.items()}, encoding=r.encoding or "utf-8")
