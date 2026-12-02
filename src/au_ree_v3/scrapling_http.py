"""Optional byte-bounded anonymous HTTP transport for public source intake."""

from datetime import datetime, timezone
from importlib.metadata import version
from ssl import get_default_verify_paths
from urllib.parse import urldefrag, urljoin, urlsplit

from .sources import HttpResult, is_public_https_url, public_access_restriction


def runtime():
    """Identify the exact transport and native HTTP dependency in a receipt."""
    try:
        from scrapling.fetchers import Fetcher
        from curl_cffi import CurlError
        from curl_cffi.curl import CURL_WRITEFUNC_ERROR
    except ImportError as error:
        raise ValueError("Install the scrapling-http extra for this intake transport") from error
    return Fetcher, CurlError, CURL_WRITEFUNC_ERROR, {"name": "scrapling-http", "scrapling": version("scrapling"),
                                                    "curl_cffi": version("curl_cffi")}


def _received_headers(headers, url):
    metadata = {key: str(headers[key])[:128] for key in ("retry-after", "content-encoding", "content-length")
                if key in headers}
    if target := headers.get("location"):
        try:
            location = urlsplit(urljoin(url, target))
            if is_public_https_url(location.geturl()):
                metadata["location"] = location._replace(query="", fragment="").geturl()
        except ValueError:
            pass
    return metadata


def _classify(response, body, url, at, max_bytes):
    headers = dict(response.headers)
    status_code = response.status
    mime = headers.get("content-type", "").partition(";")[0].strip().lower() or None
    metadata = _received_headers(headers, url)
    args = (url, at, status_code, mime)
    if urldefrag(response.url)[0] != url or 300 <= status_code < 400:
        return HttpResult("SOURCE_POLICY_RESTRICTED", *args, headers=metadata)
    if status_code != 200:
        return HttpResult(f"HTTP_{status_code}", *args, headers=metadata)
    if headers.get("content-encoding", "identity").lower() != "identity":
        return HttpResult("UNSUPPORTED_CONTENT_ENCODING", *args, headers=metadata)
    if length := headers.get("content-length"):
        if not length.isascii() or not length.isdecimal() or int(length) > max_bytes:
            return HttpResult("RESPONSE_TOO_LARGE", *args, headers=metadata)
        if len(body) != int(length):
            return HttpResult("INCOMPLETE_RESPONSE", *args, headers=metadata)
    if "content-range" in headers:
        return HttpResult("INCOMPLETE_RESPONSE", *args, headers=metadata)
    if restriction := public_access_restriction(body):
        return HttpResult(restriction, *args, headers=metadata)
    return HttpResult("FETCHED", *args, body, headers=metadata)


class _BoundedGet:
    def __init__(self, url, method, timeout, max_bytes, allow_redirects):
        if method != "GET" or allow_redirects or not 0 < max_bytes or not 0 < timeout:
            raise ValueError("Scrapling intake requires a bounded GET with explicit redirect review")
        self.url = url
        self.limit = max_bytes
        self.timeout = timeout
        self.data = bytearray()
        self.oversized = False

    def options(self, abort_write):
        def bounded(chunk):
            if len(self.data) + len(chunk) > self.limit:
                self.oversized = True
                return abort_write
            self.data.extend(chunk)
            return len(chunk)

        return dict(
            timeout=self.timeout, follow_redirects=False, retries=1,
            verify=get_default_verify_paths().cafile or True, impersonate=None, stealthy_headers=False,
            discard_cookies=True, accept_encoding="identity", content_callback=bounded,
            headers={"User-Agent": "AU_REE_V3/1.0 (public research source verification)"},
        )

    def result(self, response=None, error=None):
        at = datetime.now(timezone.utc).isoformat()
        if not is_public_https_url(self.url):
            return HttpResult("SOURCE_POLICY_RESTRICTED", self.url, at)
        if self.oversized:
            code = response.status if response is not None else None
            return HttpResult("RESPONSE_TOO_LARGE", self.url, at, code)
        if error is not None:
            status = "TIMEOUT" if error.code == 28 else "NETWORK_ERROR"
            return HttpResult(status, self.url, at, detail=f"curl error {int(error.code)}")
        return _classify(response, bytes(self.data), self.url, at, self.limit)


def fetch_scrapling(url, method, timeout, max_bytes, *, allow_redirects=False):
    """Fetch exact bytes with a strict ceiling and no internal retries or redirects."""
    request = _BoundedGet(url, method, timeout, max_bytes, allow_redirects)
    if not is_public_https_url(url):
        return request.result()
    fetcher, curl_error, abort_write, _metadata = runtime()
    try:
        response = fetcher.get(url, **request.options(abort_write))
    except curl_error as error:
        return request.result(error=error)
    return request.result(response)


async def fetch_scrapling_async(url, method, timeout, max_bytes, *, allow_redirects=False):
    """Use Scrapling AsyncFetcher with the same exact-byte and access checks."""
    request = _BoundedGet(url, method, timeout, max_bytes, allow_redirects)
    if not is_public_https_url(url):
        return request.result()
    _, curl_error, abort_write, _metadata = runtime()
    from scrapling.fetchers import AsyncFetcher

    try:
        response = await AsyncFetcher.get(url, **request.options(abort_write))
    except curl_error as error:
        return request.result(error=error)
    return request.result(response)
