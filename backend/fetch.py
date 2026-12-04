"""One safe way to make outbound requests for addresses supplied by users or feeds.
Owned by the network-safety developer.

Protection against server-side request forgery:
* only public addresses may be contacted;
* the address check happens at connection time and the connection goes to the address that was
  checked, so a name cannot change its answer in between (DNS rebinding);
* every redirect is checked again;
* responses are size-capped (also after decompression) and the whole request has a deadline.
Environment proxies are deliberately not used.
"""
import codecs
import ipaddress
import socket
import time
import zlib
from dataclasses import dataclass, field

import httpcore
import httpx

USER_AGENT = "Mozilla/5.0 (compatible; CasewrightBot/1.0; +case-research)"

_BAD_ADDRESS = "That web address doesn't look complete. Please paste the full link, starting with https://"
_PRIVATE = "That address points to a private network and can't be read."
_TOO_LARGE = "That page is too large to read."
_TOO_SLOW = "That page took too long to load."
# Public-looking addresses that reach the hosting platform itself.
_PLATFORM_ADDRESSES = {ipaddress.ip_address("168.63.129.16")}
_NAT64 = ipaddress.ip_network("64:ff9b::/96")
_REDIRECTS = {301, 302, 303, 307, 308}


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


def _is_public(address: str) -> bool:
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False
    if ip.version == 6:
        embedded = ip.ipv4_mapped or ip.sixtofour
        if ip in _NAT64:
            embedded = ipaddress.ip_address(int(ip) & 0xFFFFFFFF)
        if embedded is not None:
            return _is_public(str(embedded))
    return ip.is_global and not (ip.is_multicast or ip.is_reserved or ip in _PLATFORM_ADDRESSES)


def _resolve(host: str, port: int) -> list[str]:
    """All addresses of a host, only if every one of them is public."""
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError):
        raise FetchError("We couldn't find that website. Please check the link.")
    addresses = list(dict.fromkeys(info[4][0] for info in infos))
    if not addresses:
        raise FetchError("We couldn't find that website. Please check the link.")
    if not all(_is_public(a) for a in addresses):
        raise FetchError(_PRIVATE)
    return addresses


def _parse(url: str, require_https: bool) -> httpx.URL:
    try:
        u = httpx.URL(url)
        host, port = u.raw_host.decode("ascii"), u.port
    except (httpx.InvalidURL, ValueError, TypeError, UnicodeError):
        raise FetchError(_BAD_ADDRESS)
    if require_https and u.scheme != "https":
        raise FetchError("That address must start with https://")
    if u.scheme not in ("http", "https") or not host or u.userinfo or (port is not None and not 0 < port < 65536):
        raise FetchError(_BAD_ADDRESS)
    return u


def check_url(url: str, *, require_https: bool = False) -> str:
    """Return the address if it may be contacted, otherwise raise FetchError."""
    u = _parse(url, require_https)
    _resolve(u.raw_host.decode("ascii"), u.port or (443 if u.scheme == "https" else 80))
    return url


class _Deadline:
    def __init__(self, seconds: float):
        self.end = time.monotonic() + seconds

    def limit(self, timeout: float | None) -> float:
        left = self.end - time.monotonic()
        if left <= 0:
            raise FetchError(_TOO_SLOW)
        return left if timeout is None else min(timeout, left)


class _TimedStream(httpcore.NetworkStream):
    """Applies the overall deadline to every read and write (stops slow-drip responses)."""

    def __init__(self, stream, deadline: _Deadline):
        self._stream, self._deadline = stream, deadline

    def read(self, max_bytes, timeout=None):
        return self._stream.read(max_bytes, self._deadline.limit(timeout))

    def write(self, buffer, timeout=None):
        self._stream.write(buffer, self._deadline.limit(timeout))

    def close(self):
        self._stream.close()

    def start_tls(self, ssl_context, server_hostname=None, timeout=None):
        tls = self._stream.start_tls(ssl_context, server_hostname, self._deadline.limit(timeout))
        return _TimedStream(tls, self._deadline)

    def get_extra_info(self, info):
        return self._stream.get_extra_info(info)


class _GuardedBackend(httpcore.SyncBackend):
    """Resolves, checks, then connects to the checked address. The host name is still used for
    the Host header and the TLS certificate."""

    def __init__(self, deadline: _Deadline):
        self._deadline = deadline

    def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):
        error = None
        for address in _resolve(host, port)[:4]:
            try:
                stream = super().connect_tcp(address, port, self._deadline.limit(timeout), local_address,
                                             socket_options)
            except (httpcore.ConnectError, httpcore.ConnectTimeout) as e:
                error = e
                continue
            return _TimedStream(stream, self._deadline)
        raise error

    def connect_unix_socket(self, *args, **kwargs):
        raise FetchError(_PRIVATE)


class GuardedTransport(httpx.HTTPTransport):
    """For httpx requests to an address someone typed in (a custom AI service): the address check is
    made when connecting, and the connection goes to the address that was checked, so the name cannot
    resolve differently in between. Environment proxies are not used. Raises FetchError when refused."""

    def __init__(self, seconds: float):
        super().__init__(trust_env=False)
        self._pool = httpcore.ConnectionPool(ssl_context=httpx.create_ssl_context(trust_env=False),
                                             network_backend=_GuardedBackend(_Deadline(seconds)),
                                             max_keepalive_connections=0)


def _read_body(chunks, content_encoding: str, max_bytes: int) -> bytes:
    """Collect the body, decompressing gzip/deflate without ever expanding past max_bytes."""
    enc = content_encoding.strip().lower()
    if enc not in ("", "identity", "gzip", "x-gzip", "deflate"):
        raise FetchError("That page uses a format we can't read.")
    inflater = zlib.decompressobj(zlib.MAX_WBITS | 32) if enc not in ("", "identity") else None
    out, received, first = bytearray(), 0, True
    for chunk in chunks:
        received += len(chunk)
        if received > max_bytes:
            raise FetchError(_TOO_LARGE)
        if inflater is None:
            out += chunk
            continue
        try:
            try:
                out += inflater.decompress(chunk, max_bytes - len(out) + 1)
            except zlib.error:
                if not (first and enc == "deflate"):
                    raise
                inflater = zlib.decompressobj(-zlib.MAX_WBITS)  # deflate without a header
                out += inflater.decompress(chunk, max_bytes - len(out) + 1)
        except zlib.error:
            raise FetchError("That page was sent in a damaged format.")
        first = False
        if len(out) > max_bytes or inflater.unconsumed_tail:
            raise FetchError(_TOO_LARGE)
    return bytes(out)


def _charset(content_type: str) -> str:
    for part in content_type.split(";")[1:]:
        key, _, value = part.partition("=")
        if key.strip().lower() == "charset":
            try:
                name = codecs.lookup(value.strip().strip("\"'")).name
                b"a".decode(name, "replace")  # rejects codecs that are not text encodings
            except Exception:
                break
            if name not in ("idna", "punycode"):  # very slow on large input
                return name
    return "utf-8"


def safe_fetch(url: str, *, headers: dict | None = None, timeout: float = 20.0, max_bytes: int = 10_000_000,
               max_redirects: int = 5, require_https: bool = False) -> FetchResult:
    """GET an address. HTTP error statuses are returned, not raised; FetchError covers refused
    addresses, network failures, too many redirects and responses larger than max_bytes."""
    target = _parse(url, require_https)
    deadline = _Deadline(timeout * 3)
    send = {"user-agent": USER_AGENT, "accept": "*/*"}
    send.update({k.lower(): v for k, v in (headers or {}).items()})
    send["accept-encoding"] = "gzip, deflate"
    timeouts = {"connect": timeout, "read": timeout, "write": timeout, "pool": timeout}
    try:
        with httpcore.ConnectionPool(network_backend=_GuardedBackend(deadline), max_keepalive_connections=0) as pool:
            for _ in range(max_redirects + 1):
                core_url = httpcore.URL(scheme=target.raw_scheme, host=target.raw_host, port=target.port,
                                        target=target.raw_path)
                request_headers = [(b"Host", target.netloc)]
                request_headers += [(k.encode("ascii"), v.encode("latin-1")) for k, v in send.items() if k != "host"]
                with pool.stream("GET", core_url, headers=request_headers,
                                 extensions={"timeout": timeouts}) as r:
                    got = {}
                    for k, v in r.headers:
                        got[k.decode("latin-1").lower()] = v.decode("latin-1")
                    if r.status in _REDIRECTS and got.get("location"):
                        try:
                            # header values are bytes; non-ASCII locations are normally UTF-8
                            location = got["location"].encode("latin-1").decode("utf-8", errors="replace")
                            following = target.join(location)
                        except (httpx.InvalidURL, ValueError, UnicodeError):
                            raise FetchError("That page redirected to an address we can't read.")
                        following = _parse(str(following), require_https)
                        if following.host != target.host:
                            for secret in ("authorization", "cookie"):
                                send.pop(secret, None)
                        target = following
                        continue
                    content = _read_body(r.iter_stream(), got.get("content-encoding", ""), max_bytes)
                    return FetchResult(url=str(target), status=r.status, content=content, headers=got,
                                       encoding=_charset(got.get("content-type", "")))
    except FetchError:
        raise
    except Exception as e:
        if time.monotonic() >= deadline.end:
            raise FetchError(_TOO_SLOW)
        raise FetchError(f"We couldn't open that page ({e.__class__.__name__}).")
    raise FetchError("That page redirected too many times.")
